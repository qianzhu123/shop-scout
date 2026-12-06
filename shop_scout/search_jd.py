"""JD search via CDP-attached tab. No login required for search."""

from __future__ import annotations

import json
import urllib.parse

from .cdp import CdpSession

SEARCH_URL = "https://search.jd.com/Search?keyword={q}&enc=utf-8&psort=3"


def search(port: int, keyword: str, max_items: int = 20,
           tab_ws_url: str | None = None, nav_wait: float = 6.0) -> list[dict]:
    """Search JD. Returns list of item dicts (title/price/sales/shop/url/img)."""
    url = SEARCH_URL.format(q=urllib.parse.quote(keyword))
    with CdpSession(port, tab_ws_url) as s:
        s.navigate(url)
        import time
        time.sleep(nav_wait)
        # JD lazy-loads lower rows on scroll
        s.evaluate("window.scrollTo(0, 2500)")
        time.sleep(3)
        raw = s.evaluate("""(() => {
          const nodes = [...document.querySelectorAll('li.gl-item, [data-sku], .J_gl_item')];
          const items = [];
          const seen = new Set();
          for (const n of nodes) {
            const a = n.querySelector('a[href*="item.jd.com"]') || n.querySelector('a');
            if (!a) continue;
            const sku = (a.href.match(/item\\.jd\\.com\\/(\\d+)/) || [])[1];
            if (!sku || seen.has(sku)) continue;
            seen.add(sku);
            const title = n.querySelector('.p-name em, .p-name, [class*="title"] em');
            const price = n.querySelector('.p-price i, .J_price i, [class*="price"] i');
            const commit = n.querySelector('.p-commit strong, .p-commit a');
            const shop = n.querySelector('.p-shop a, .p-shop, .curr-shop');
            const img = n.querySelector('img[data-lazy-img], img[data-source], img');
            items.push({
              title: ((title && title.textContent) || '').trim().slice(0, 100),
              price: price ? price.textContent.trim() : '',
              sales: commit ? commit.textContent.trim() : '',
              shop: shop ? shop.textContent.trim() : '',
              url: 'https://item.jd.com/' + sku + '.html',
              img: img ? (img.getAttribute('data-source') || img.getAttribute('data-lazy-img') || img.src || '') : ''
            });
            if (items.length >= %d) break;
          }
          return JSON.stringify(items);
        })()""" % max_items, timeout=30)
        items = json.loads(raw)
        for it in items:
            it["platform"] = "jd"
        return [it for it in items if it.get("title")]


if __name__ == "__main__":
    import sys
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 9529
    kw = sys.argv[2] if len(sys.argv) > 2 else "机械键盘"
    res = search(port, kw, max_items=10)
    print(f"got {len(res)} items")
    for it in res[:10]:
        print(f"{it['price']:>8s}  {it['sales'][:12]:12s}  {it['title'][:40]}")
