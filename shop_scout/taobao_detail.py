"""Taobao item reviews + detail images via page-context mtop.

APIs used (fired inside a logged-in tab, page's own lib.mtop signs):
- mtop.taobao.rate.detaillist.get v6.0  -> reviews w/ buyer-show photos
- mtop.taobao.third.pcdetail.data.get   -> item detail (gallery, shop)
Detail page must be open (navigate to item URL first) because the API
checks referer/session context.
"""

from __future__ import annotations

import json
import time
from typing import Any

from .cdp import CdpSession


def _open_detail(s: CdpSession, item_id: str, wait: float = 8.0) -> str:
    url = f"https://item.taobao.com/item.htm?id={item_id}"
    s.navigate(url)
    time.sleep(wait)
    return s.evaluate("location.href")


def reviews(port: int, item_id: str, pages: int = 1,
            tab_ws_url: str | None = None, page_size: int = 20) -> dict:
    """Fetch item reviews. Returns {total, fuzzy, list: [...]}.

    Each review: {user, content, date, sku, pics: [https urls]}
    """
    js = """(async () => {
      const res = await window.lib.mtop.request({
        api: 'mtop.taobao.rate.detaillist.get', v: '6.0', type: 'GET',
        data: {auctionNumId: %s, currentPage: %d, pageSize: %d}, timeout: 10000
      });
      const d = res.data || {};
      const arr = d.rateList || [];
      const pick = (rv) => ({
        user: rv.userNick || rv.reduceUserNick || '',
        content: rv.feedback || '',
        date: rv.feedbackDate || rv.createTime || '',
        sku: rv.skuValueStr || '',
        pics: (rv.feedPicList || []).map(p => {
          if (typeof p === 'string') return p.startsWith('//') ? 'https:' + p : p;
          const t = p.thumbnail || p.picUrl || '';
          return t ? (t.startsWith('//') ? 'https:' + t : t) : '';
        }).filter(Boolean)
      });
      return JSON.stringify({
        total: d.feedAllCount || 0, fuzzy: d.fuzzyRateCount || '',
        hasNext: d.hasNext === 'true', list: arr.map(pick)
      });
    })()""" % (json.dumps(item_id), 1, page_size)
    with CdpSession(port, tab_ws_url) as s:
        href = _open_detail(s, item_id)
        raw = s.evaluate(js, timeout=25)
        d = json.loads(raw)
        # fetch extra pages if requested (loop page counter)
        out = []
        for p in range(2, pages + 1):
            js2 = js.replace(f"currentPage: 1", f"currentPage: {p}", 1)
            try:
                d2 = json.loads(s.evaluate(js2, timeout=25))
                d["list"].extend(d2.get("list", []))
                if not d2.get("hasNext"):
                    break
            except Exception:
                break
        return {"total": d.get("total"), "fuzzy": d.get("fuzzy"),
                "list": d.get("list", [])}


def gallery(port: int, item_id: str, tab_ws_url: str | None = None) -> dict:
    """Item detail gallery (main images) + shop info from the detail page DOM."""
    with CdpSession(port, tab_ws_url) as s:
        href = _open_detail(s, item_id)
        raw = s.evaluate("""(() => {
          // main gallery thumbs (both taobao & tmall layouts)
          const imgs = new Set();
          for (const sel of ['#J_UlThumb img', '[class*="PicGallery"] img',
                             '[class*="picGallery"] img', '[class*="thumbnails"] img']) {
            for (const im of document.querySelectorAll(sel)) {
              let src = im.getAttribute('data-src') || im.src || '';
              if (src) { src = src.replace(/_\\d+x\\d+(q\\d+)?\\.jpg(_\\.webp)?$/, ''); imgs.add(src.startsWith('//') ? 'https:' + src : src); }
            }
            if (imgs.size) break;
          }
          const shopEl = document.querySelector('[class*="shopName"], [class*="shop-name"], .shop-name a, #shopNm');
          const priceEl = document.querySelector('[class*="Price--current"], [class*="tm-price"], #J_PromoPriceNum, .tb-rmb-num');
          return JSON.stringify({
            title: (document.title || '').split('-')[0].trim(),
            shop: shopEl ? shopEl.textContent.trim() : '',
            price: priceEl ? priceEl.textContent.trim() : '',
            gallery: [...imgs].slice(0, 12)
          });
        })()""", timeout=25)
        d = json.loads(raw)
        d["item_id"] = item_id
        return d


if __name__ == "__main__":
    import sys
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9406
    item_id = sys.argv[2] if len(sys.argv) > 2 else "764380714057"
    mode = sys.argv[3] if len(sys.argv) > 3 else "reviews"
    if mode == "reviews":
        r = reviews(port, item_id, pages=1)
        print(f"total reviews: {r['fuzzy'] or r['total']}")
        for rv in r["list"][:8]:
            print(f"  [{rv['sku'][:18]}] {rv['user']}: {rv['content'][:40]} pics={len(rv['pics'])}")
    else:
        g = gallery(port, item_id)
        print(json.dumps(g, ensure_ascii=False, indent=1)[:800])
