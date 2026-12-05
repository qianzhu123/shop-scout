# shop-scout

Personal shopping assistant that automates price comparison, coupon discovery,
and product search across Chinese e-commerce platforms (Taobao, JD, Douyin).

## Features (planned)

- **Multi-account coupon check**: run one isolated Chrome profile per Taobao
  account, read today's coupon amounts from each without manual switching.
- **Cross-platform price comparison**: search the same product across
  Taobao / JD / Douyin and aggregate into one list.
- **Requirement-driven product finder**: given a natural-language requirement
  plus a target budget, return a ranked candidate list with after-coupon prices.

## Architecture

Browser-automation-first (CDP attached Chrome, one profile per account),
protocol reverse engineering only as fallback. Rationale: read-only queries
under a real logged-in browser face far less risk control than pure-protocol
signing, which is expensive to maintain when platforms rotate their signature
algorithms.

## Layout

```
shop_scout/
  profiles.py      # multi-account Chrome profile + CDP port manager
  __main__.py      # CLI entry
chrome_profiles/   # per-account browser data (gitignored - contains cookies)
```

## Usage

```bash
# use the tools venv python (bare `python` is a Store stub on this machine)
D:/tools/Dev/Runtime/uvenvs/tools/Scripts/python.exe -m shop_scout open tb1
D:/tools/Dev/Runtime/uvenvs/tools/Scripts/python.exe -m shop_scout list
```

## Security notes

- `chrome_profiles/` holds live login cookies and is gitignored by default.
- Read-only automation only: no auto-purchase, no seckill, no high-frequency
  request loops.
