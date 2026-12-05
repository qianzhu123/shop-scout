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


def get_page_url(port: int) -> str | None:
    tabs = [t for t in list_tabs(port) if t.get("type") == "page"]
    return tabs[0]["url"] if tabs else None
