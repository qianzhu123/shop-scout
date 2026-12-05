"""Taobao wallet benefit query via page-context lib.mtop.

Runs mtop.wallet.benefit.statistic inside the logged-in tab so the page's
own lib-mtop handles token/sign; we never sign anything ourselves.

CdpSession note: each method opens ONE websocket session and runs all
commands on it, because CDP Emulation overrides are session-scoped.
"""

from __future__ import annotations

import json
from typing import Any

from . import cdp
from .cdp import CdpSession


def _fire_and_get(s: CdpSession, api: str, data: dict[str, Any],
                  ecode: bool = True, wait: float = 7.0,
                  timeout: float = 8.0) -> Any:
    """Call window.lib.mtop.request in the page and return parsed .data."""
    js = """(() => {
      window.__scout_r = 'pending';
      window.lib.mtop.request({
        api: %s, v: '1.0', %s data: %s,
        type: 'GET', dataType: 'json', timeout: %d
      }).then(res => { window.__scout_r = JSON.stringify(res); })
        .catch(e => { window.__scout_r = 'ERR ' + JSON.stringify(e); });
      return 1;
    })()""" % (json.dumps(api), "ecode:1, needLogin:true," if ecode else "",
               json.dumps(data), int(timeout * 1000))
    s.evaluate(js, timeout=timeout + 5)
    s._ws.sock.settimeout(wait + 5)
    import time
    time.sleep(wait)
    out = s.evaluate("String(window.__scout_r)")
    if out.startswith("ERR "):
        raise RuntimeError(f"mtop {api} failed: {out[:200]}")
    if out == "pending":
        raise RuntimeError(f"mtop {api} timed out in page")
    return json.loads(out).get("data")


def query_benefits(port: int, tab_ws_url: str | None = None) -> dict:
    """Return wallet benefit summary for the logged-in Taobao account.

    Response shape:
    {
      "redEnvelope": {"total": "￥155", "expiring": "￥125",
                      "categories": [{"name": "购物红包", "total": "￥125",
                                       "expiring": "￥125"}, ...]},
      "coupon": {"total": "2张", "categories": [...]}
    }
    """
    with CdpSession(port, tab_ws_url) as s:
        result: dict[str, Any] = {}
        for target in ("redEnvelope", "coupon"):
            data = _fire_and_get(s, "mtop.wallet.benefit.statistic", {
                "scene": "shoutao",
                "targetList": json.dumps([target]),
                "extraData": "{}",
            })
            stat_list = (((data or {}).get("model") or {}).get("statList")) or []
            cats = []
            total = expiring = ""
            for st in stat_list:
                total = st.get("statisticDesc", total) or total
                expiring = st.get("aboutToExpireDesc", expiring) or expiring
                for biz in st.get("bizCategoryList", []):
                    cats.append({
                        "name": biz.get("subDisplayName"),
                        "total": biz.get("statisticDesc"),
                        "expiring": biz.get("aboutToExpireDesc"),
                    })
            result[target] = {"total": total, "expiring": expiring,
                              "categories": cats}
        return result


def whoami(port: int, tab_ws_url: str | None = None) -> dict:
    """Login identity via mtop.user.getusersimple (no ecode needed)."""
    with CdpSession(port, tab_ws_url) as s:
        data = _fire_and_get(s, "mtop.user.getusersimple", {}, ecode=False)
        d = data or {}
        return {"nick": d.get("nick"), "userId": d.get("userNumId")}


if __name__ == "__main__":
    import sys
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9406
    print(json.dumps(whoami(port), ensure_ascii=False))
    b = query_benefits(port)
    for target, info in b.items():
        print(f"\n== {target}: total {info['total']} | expiring {info['expiring']}")
        for c in info["categories"]:
            if (c["total"] or "0") not in ("0", "0张", "￥0"):
                print(f"   {c['name']}: {c['total']} (expiring {c['expiring']})")
