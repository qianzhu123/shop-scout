"""Taobao search via page-context lib.mtop (mtop.taobao.wsearch.appsearch).

The web search page (s.taobao.com) renders results client-side and gets
soft-throttled ("加载中" forever) after a few queries. The appsearch mtop
API called from a logged-in page context is stable and returns full item
data (title/price/sales/image). Zero signing on our side: the page's own
lib.mtop handles token/sign.
"""

from __future__ import annotations

import json
from typing import Any

from .cdp import CdpSession


def search(port: int, keyword: str, page: int = 1,
           tab_ws_url: str | None = None, wait: float = 6.0) -> list[dict]:
    """Search Taobao items. Returns list of item dicts."""
    js = """(async () => {
      const res = await window.lib.mtop.request({
        api: 'mtop.taobao.wsearch.appsearch', v: '1.0', type: 'GET',
        data: {q: %s, page: %d}, timeout: 10000
      });
      const arr = (res.data || {}).itemsArray || [];
      const pick = (it) => ({
        id: String(it.uniqpid || it.item_id || ''),
        title: (it.title || '').replace(/<[^>]+>/g, ''),
        price: it.priceShowWithIcon ? it.priceShowWithIcon.price : (it.priceWithRate || ''),
        origin_price: it.priceShowWithIcon ? (it.priceShowWithIcon.originPrice || '') : '',
        sales: it.realSales || '',
        shop: (it.shopInfo || {}).title || it.shopName || '',
        img: (it.imageInfo && it.imageInfo[0] || {}).imageUrl || '',
        url: it.auctionURL || ('https://item.taobao.com/item.htm?id=' + (it.uniqpid || it.item_id || ''))
      });
      return JSON.stringify({n: arr.length, items: arr.map(pick)});
    })()""" % (json.dumps(keyword), page)
    with CdpSession(port, tab_ws_url) as s:
        raw = s.evaluate(js, timeout=25)
        time_sleep = wait
        import time
        # evaluate already awaited the promise (awaitPromise=True), no extra wait needed
        d = json.loads(raw)
        items = d.get("items", [])
        for it in items:
            it["platform"] = "taobao"
        return items


if __name__ == "__main__":
    import sys
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9406
    kw = sys.argv[2] if len(sys.argv) > 2 else "机械键盘"
    res = search(port, kw)
    print(f"got {len(res)} items")
    for it in res[:10]:
        print(f"{it['price']:>9s}  {it['sales'][:12]:12s}  {it['title'][:40]}")
