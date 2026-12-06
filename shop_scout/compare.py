"""Cross-platform price comparison aggregator.

Given a keyword or a douyin share link, queries taobao (search API) and
any known douyin product, normalizes into one table sorted by price.
JD joins automatically once its risk-control cooldown lifts (search_jd).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class Offer:
    platform: str
    title: str
    price: float | None
    origin_price: float | None
    sales: str
    shop: str
    url: str
    img: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def price_str(self) -> str:
        if self.price is None:
            return "-"
        s = f"¥{self.price:g}"
        if self.origin_price and self.origin_price > self.price:
            s += f" (原¥{self.origin_price:g})"
        return s


def _taobao_price(item: dict) -> tuple[float | None, float | None]:
    try:
        return float(item["price"]), float(item["origin_price"]) if item.get("origin_price") else None
    except (KeyError, ValueError, TypeError):
        return None, None


def _parse_sales_num(sales: str) -> int:
    """'4万+人付款' -> 40000; '7089' -> 7089"""
    if not sales:
        return 0
    sales = str(sales)
    m = re.search(r"([\d.]+)\s*万", sales)
    if m:
        return int(float(m.group(1)) * 10000)
    m = re.search(r"([\d,]+)", sales.replace(",", ""))
    return int(m.group(1)) if m else 0


def compare_keyword(keyword: str, tb_port: int = 9406, jd_port: int = 9529,
                    max_items: int = 8, include_jd: bool = True) -> list[Offer]:
    """Search taobao (and JD if enabled) for a keyword, return merged offers."""
    offers: list[Offer] = []

    from .search_taobao import search as tb_search
    tb_items = tb_search(tb_port, keyword, page=1)[:max_items]
    for it in tb_items:
        price, origin = _taobao_price(it)
        offers.append(Offer("淘宝", it["title"], price, origin,
                            it.get("sales", ""), it.get("shop", ""),
                            it.get("url", ""), it.get("img", "")))

    if include_jd:
        try:
            from .search_jd import search as jd_search
            jd_items = jd_search(jd_port, keyword, max_items=max_items)
            for it in jd_items:
                try:
                    price = float(it["price"]) if it.get("price") else None
                except ValueError:
                    price = None
                offers.append(Offer("京东", it["title"], price, None,
                                    it.get("sales", ""), it.get("shop", ""),
                                    it.get("url", ""), it.get("img", "")))
        except Exception as e:
            print(f"[jd skipped: {str(e)[:60]}]")

    return offers


def compare_douyin_share(share_url: str, tb_port: int = 9406,
                         max_items: int = 8) -> tuple[Offer | None, list[Offer]]:
    """Parse a douyin share link, then search taobao for the same product."""
    from .douyin_goods import resolve_share
    info = resolve_share(share_url)
    dy = Offer(
        platform="抖音商城",
        title=info.get("title") or "",
        price=info.get("min_price"),
        origin_price=info.get("original_price"),
        sales=str(info.get("sales") or ""),
        shop="",
        url=share_url,
        img=(info.get("images") or [""])[0],
        extra=info,
    )
    # derive taobao keyword from title (strip model numbers noise, keep core)
    kw = _keyword_from_title(dy.title)
    tb_offers = compare_keyword(kw, tb_port=tb_port, max_items=max_items, include_jd=False)
    return dy, tb_offers


def _keyword_from_title(title: str) -> str:
    """Crude keyword extraction: keep brand+category tokens, drop spec noise."""
    if not title:
        return ""
    # strip common suffix/spec patterns
    kw = re.sub(r"\d+\s*(ml|g|kg|L|mm|cm|W|mAh|寸|支|片|瓶|盒|包|件)", " ", title)
    kw = re.sub(r"[（(【\[].*?[)）】\]]", " ", kw)
    kw = re.sub(r"[^一-龥A-Za-z0-9]+", " ", kw)
    tokens = [t for t in kw.split() if len(t) >= 2]
    return " ".join(tokens[:4]) if tokens else title[:12]


def render_table(offers: list[Offer]) -> str:
    """Plain-text comparison table sorted by price."""
    rows = sorted([o for o in offers if o.price is not None], key=lambda o: o.price)
    no_price = [o for o in offers if o.price is None]
    lines = [f"{'平台':<6}{'价格':<22}{'销量':<14}{'店铺':<14}标题"]
    for o in rows + no_price:
        lines.append(f"{o.platform:<6}{o.price_str:<22}{_trim(o.sales, 12):<14}{_trim(o.shop, 12):<14}{_trim(o.title, 34)}")
    return "\n".join(lines)


def _trim(s: str, n: int) -> str:
    return (s or "")[:n]


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 2 and sys.argv[1] == "--douyin":
        dy, tb = compare_douyin_share(sys.argv[2])
        print(f"抖音商品: {dy.title}  {dy.price_str}  销量{dy.sales}")
        print(f"淘宝关键词: {_keyword_from_title(dy.title)}")
        print()
        print(render_table([dy] + tb))
    else:
        kw = sys.argv[1] if len(sys.argv) > 1 else "机械键盘"
        offers = compare_keyword(kw)
        print(render_table(offers))
