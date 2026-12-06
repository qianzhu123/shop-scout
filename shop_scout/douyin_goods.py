"""Douyin product share-link parser.

A douyin share link (v.douyin.com/xxx) 302-redirects to a haohuo.jinritemai.com
detail URL whose query string embeds goods_detail JSON: title, sales, images,
min/max price (fen = cents), product_id. Parsing the redirect alone yields the
product card without any browser/login/captcha.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request

MOBILE_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) "
             "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 "
             "Mobile/15E148 Safari/604.1")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def resolve_share(share_url: str) -> dict:
    """Resolve a v.douyin.com share link to product info.

    Returns {product_id, title, sales, images, min_price, max_price,
             original_price (if present), raw_redirect}.
    Prices are fen (cents); *_yuan fields included for convenience.
    """
    opener = urllib.request.build_opener(_NoRedirect)
    req = urllib.request.Request(share_url, headers={"User-Agent": MOBILE_UA})
    try:
        opener.open(req, timeout=15)
        raise RuntimeError("expected a 302 redirect, got none")
    except urllib.error.HTTPError as e:
        loc = e.headers.get("Location", "")
        if not loc:
            raise RuntimeError(f"no Location header (status {e.code})")

    q = urllib.parse.urlparse(loc).query
    params = urllib.parse.parse_qs(q)
    product_id = (params.get("id") or params.get("product_id") or [None])[0]
    out = {"product_id": product_id, "raw_redirect": loc}

    if "goods_detail" in params:
        gd = json.loads(params["goods_detail"][0])
        out["title"] = gd.get("title")
        out["sales"] = gd.get("sales")
        imgs = gd.get("img") or {}
        out["images"] = imgs.get("url_list", [])
        out["min_price_fen"] = gd.get("min_price")
        out["max_price_fen"] = gd.get("max_price")
        out["min_price"] = (gd.get("min_price") or 0) / 100 if gd.get("min_price") else None
        out["max_price"] = (gd.get("max_price") or 0) / 100 if gd.get("max_price") else None

    # price_info in detail_schema carries original_price when present
    # original_price sits deep inside multi-encoded detail_schema (price_info).
    # Fully unquote until stable, then regex it out.
    schema = (params.get("detail_schema") or [""])[0]
    if schema:
        decoded = schema
        prev = None
        while decoded != prev:
            prev = decoded
            decoded = urllib.parse.unquote(decoded)
        m = re.search(r'original_price[\\"]*:\s*(\d+)', decoded)
        if m:
            out["original_price_fen"] = int(m.group(1))
            out["original_price"] = int(m.group(1)) / 100
    return out


if __name__ == "__main__":
    import sys
    link = sys.argv[1] if len(sys.argv) > 1 else "https://v.douyin.com/b0sbVx5x7oo/"
    info = resolve_share(link)
    print(json.dumps(info, ensure_ascii=False, indent=1))
