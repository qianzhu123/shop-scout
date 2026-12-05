"""Minimal CDP (Chrome DevTools Protocol) client over stdlib only.

No external websocket dependency: tab control uses the /json/new HTTP
endpoint and page evaluation uses websocket. To keep stdlib-only, we use
the HTTP evaluate alternative: none exists in CDP, so we implement a tiny
RFC6455 client (send masked text frames, read one frame) - enough for
Runtime.evaluate on localhost.
"""

from __future__ import annotations

import base64
import json
import os
import socket
import struct
import urllib.parse
import urllib.request


class CdpError(RuntimeError):
    pass


def list_tabs(port: int) -> list[dict]:
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=3) as r:
        return json.loads(r.read().decode("utf-8"))


def new_tab(port: int, url: str) -> dict:
    # PUT required on newer Chrome versions
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/json/new?{urllib.parse.quote(url, safe='')}",
        method="PUT",
    )
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode("utf-8"))


class _Ws:
    """Tiny blocking websocket client sufficient for CDP evaluate calls."""

    def __init__(self, host: str, port: int, path: str):
        self.sock = socket.create_connection((host, port), timeout=15)
        key = base64.b64encode(os.urandom(16)).decode()
        handshake = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(handshake.encode())
        self._buf = b""
        # read until \r\n\r\n
        while b"\r\n\r\n" not in self._buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise CdpError("handshake EOF")
            self._buf += chunk
        head, _, rest = self._buf.partition(b"\r\n\r\n")
        if b"101" not in head.split(b"\r\n")[0]:
            raise CdpError(f"handshake failed: {head[:120]!r}")
        self._buf = rest

    def send(self, text: str) -> None:
        payload = text.encode("utf-8")
        header = bytearray([0x81])  # FIN + text
        n = len(payload)
        mask = os.urandom(4)
        if n < 126:
            header.append(0x80 | n)
        elif n < 1 << 16:
            header.append(0x80 | 126)
            header += struct.pack(">H", n)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", n)
        header += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def _read_exact(self, n: int) -> bytes:
        while len(self._buf) < n:
            chunk = self.sock.recv(max(4096, n - len(self._buf)))
            if not chunk:
                raise CdpError("socket EOF")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def recv(self) -> str:
        while True:
            b1, b2 = self._read_exact(2)[0:2]
            opcode = b1 & 0x0F
            ln = b2 & 0x7F
            if ln == 126:
                ln = struct.unpack(">H", self._read_exact(2))[0]
            elif ln == 127:
                ln = struct.unpack(">Q", self._read_exact(8))[0]
            payload = self._read_exact(ln)
            if opcode == 0x8:  # close
                raise CdpError("ws closed by peer")
            if opcode in (0x1, 0x2):
                return payload.decode("utf-8", errors="replace")
            # ping/pong/continuation: ignore and keep reading

    def close(self) -> None:
        try:
            self.sock.close()
        except Exception:
            pass


def evaluate(port: int, expression: str, tab_ws_url: str | None = None,
             timeout: float = 30.0) -> object:
    """Evaluate JS in a tab and return the JSON result value."""
    if tab_ws_url is None:
        tabs = list_tabs(port)
        pages = [t for t in tabs if t.get("type") == "page"]
        if not pages:
            raise CdpError("no page tab open")
        tab_ws_url = pages[0]["webSocketDebuggerUrl"]
    # webSocketDebuggerUrl uses localhost; keep host/port but use given path
    path = tab_ws_url.split("://", 1)[1].split("/", 1)[1]
    ws = _Ws("127.0.0.1", port, "/" + path)
    ws.sock.settimeout(timeout)
    try:
        ws.send(json.dumps({
            "id": 1,
            "method": "Runtime.evaluate",
            "params": {"expression": expression, "returnByValue": True,
                       "awaitPromise": True},
        }))
        while True:
            msg = json.loads(ws.recv())
            if msg.get("id") == 1:
                if "error" in msg:
                    raise CdpError(str(msg["error"]))
                res = msg["result"]
                if res.get("exceptionDetails"):
                    raise CdpError(str(res["exceptionDetails"].get("exception", {}) or res))
                return res.get("result", {}).get("value")
    finally:
        ws.close()


def send_command(port: int, method: str, params: dict | None = None,
                 tab_ws_url: str | None = None, timeout: float = 30.0,
                 _id: int = 99) -> dict:
    """Send an arbitrary CDP command to a tab and return its result."""
    if tab_ws_url is None:
        tabs = [t for t in list_tabs(port) if t.get("type") == "page"]
        if not tabs:
            raise CdpError("no page tab open")
        tab_ws_url = tabs[0]["webSocketDebuggerUrl"]
    path = tab_ws_url.split("://", 1)[1].split("/", 1)[1]
    ws = _Ws("127.0.0.1", port, "/" + path)
    ws.sock.settimeout(timeout)
    try:
        ws.send(json.dumps({"id": _id, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(ws.recv())
            if msg.get("id") == _id:
                return msg
    finally:
        ws.close()


MOBILE_IPHONE_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) "
                    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 "
                    "Mobile/15E148 Safari/604.1")


class CdpSession:
    """Persistent CDP session over one websocket.

    Emulation overrides (UA, viewport) are scoped to the session, so they
    only persist when all commands run on the SAME connection - this class
    exists for that. Use as a context manager.
    """

    def __init__(self, port: int, tab_ws_url: str | None = None):
        self.port = port
        if tab_ws_url is None:
            tabs = [t for t in list_tabs(port) if t.get("type") == "page"]
            if not tabs:
                raise CdpError("no page tab open")
            tab_ws_url = tabs[0]["webSocketDebuggerUrl"]
        self.path = "/" + tab_ws_url.split("://", 1)[1].split("/", 1)[1]
        self._ws: _Ws | None = None
        self._id = 0

    def __enter__(self) -> "CdpSession":
        self._ws = _Ws("127.0.0.1", self.port, self.path)
        return self

    def __exit__(self, *exc) -> None:
        if self._ws:
            self._ws.close()
            self._ws = None

    def _call(self, method: str, params: dict | None = None,
              timeout: float = 60.0) -> dict:
        assert self._ws is not None
        self._id += 1
        self._ws.sock.settimeout(timeout)
        self._ws.send(json.dumps({"id": self._id, "method": method,
                                  "params": params or {}}))
        while True:
            msg = json.loads(self._ws.recv())
            if msg.get("id") == self._id:
                return msg

    def command(self, method: str, params: dict | None = None,
                wait_reply: bool = True) -> dict | None:
        """Send a command. Some (e.g. Input.dispatchTouchEvent touchEnd)
        never reply; pass wait_reply=False for those."""
        self._id += 1
        self._ws.send(json.dumps({"id": self._id, "method": method,
                                  "params": params or {}}))
        if not wait_reply:
            return None
        return self._wait_id(self._id)

    # internal: original _call kept for evaluate()
    def _call(self, method: str, params: dict | None = None,
              timeout: float = 60.0) -> dict:
        self._id += 1
        return self._wait_id(self._id, timeout,
                             lambda: self._ws_send(method, params))

    def _ws_send(self, method: str, params: dict | None) -> None:
        self._ws.send(json.dumps({"id": self._id, "method": method,
                                  "params": params or {}}))

    def _wait_id(self, want_id: int, timeout: float = 60.0,
                 send_fn=None) -> dict:
        assert self._ws is not None
        if send_fn:
            self._ws.sock.settimeout(timeout)
            send_fn()
        while True:
            msg = json.loads(self._ws.recv())
            if msg.get("id") == want_id:
                return msg

    def evaluate(self, expression: str, timeout: float = 60.0) -> object:
        res = self._call("Runtime.evaluate",
                         {"expression": expression, "returnByValue": True,
                          "awaitPromise": True}, timeout)
        if "error" in res:
            raise CdpError(str(res["error"]))
        r = res.get("result", {})
        if r.get("exceptionDetails"):
            raise CdpError(str(r["exceptionDetails"].get("exception", {}) or r))
        return r.get("result", {}).get("value")

    def navigate(self, url: str) -> None:
        self._call("Page.navigate", {"url": url})

    def emulate_mobile(self, ua: str = MOBILE_IPHONE_UA, width: int = 414,
                       height: int = 896, dpr: float = 2.0) -> None:
        """UA + viewport + touch. Must stay on this session to persist."""
        self._call("Emulation.setUserAgentOverride", {"userAgent": ua})
        self._call("Emulation.setDeviceMetricsOverride",
                   {"width": width, "height": height, "deviceScaleFactor": dpr,
                    "mobile": True})
        self._call("Emulation.setTouchEmulationEnabled",
                   {"enabled": True, "maxTouchPoints": 5})


def emulate_mobile(port: int, tab_ws_url: str | None = None,
                   ua: str = "", width: int = 414, height: int = 896,
                   dpr: float = 2.0) -> None:
    """One-shot mobile emulation.

    NOTE: overrides are session-scoped and die when this returns; prefer
    CdpSession.emulate_mobile() inside a `with CdpSession(...)` block.
    Kept only for quick pre-navigation use (apply, then navigate in the
    same session via CdpSession.navigate).
    """
    if not ua:
        ua = MOBILE_IPHONE_UA
    send_command(port, "Emulation.setUserAgentOverride",
                 {"userAgent": ua}, tab_ws_url)
    send_command(port, "Emulation.setDeviceMetricsOverride",
                 {"width": width, "height": height, "deviceScaleFactor": dpr,
                  "mobile": True}, tab_ws_url)
    send_command(port, "Emulation.setTouchEmulationEnabled",
                 {"enabled": True, "maxTouchPoints": 5}, tab_ws_url)


def get_page_url(port: int) -> str | None:
    tabs = [t for t in list_tabs(port) if t.get("type") == "page"]
    return tabs[0]["url"] if tabs else None
