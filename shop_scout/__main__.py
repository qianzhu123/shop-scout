"""CLI entry: python -m shop_scout <command> ..."""

from __future__ import annotations

import argparse
import sys

from . import profiles, cdp

START_URLS = {
    "taobao": "https://www.taobao.com",
    "jd": "https://www.jd.com",
    "douyin": "https://www.douyin.com",
}


def cmd_open(args):
    acc = profiles.get_account(args.name, args.platform)
    url = args.url or START_URLS.get(acc.platform, "about:blank")
    ok = profiles.launch(acc, start_url=url)
    print(f"{'RUNNING' if ok else 'LAUNCH FAILED'}: {acc.platform}/{acc.name} port={acc.port}")
    return 0 if ok else 1


def cmd_list(_args):
    accs = profiles.list_accounts()
    if not accs:
        print("no accounts yet - add with: python -m shop_scout add <platform> <name>")
        return 0
    for a in accs:
        state = "running" if a.running else "stopped"
        url = cdp.get_page_url(a.port) if a.running else ""
        print(f"{a.platform:8s} {a.name:12s} port={a.port} {state} {url}")
    return 0


def cmd_add(args):
    import json
    from .profiles import PROJECT_ROOT
    cfg_path = PROJECT_ROOT / "config.json"
    data = {"accounts": []}
    if cfg_path.is_file():
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
    if not any(x["name"] == args.name and x["platform"] == args.platform
               for x in data["accounts"]):
        data["accounts"].append({"name": args.name, "platform": args.platform})
        cfg_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"registered {args.platform}/{args.name}")
    return 0


def cmd_eval(args):
    accs = {a.name: a for a in profiles.list_accounts()}
    acc = accs.get(args.name)
    if not acc or not acc.running:
        print(f"account {args.name} not running", file=sys.stderr)
        return 1
    result = cdp.evaluate(acc.port, args.js)
    print(result if result is not None else "null")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="shop_scout")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("add", help="register an account")
    p.add_argument("platform", choices=["taobao", "jd", "douyin"])
    p.add_argument("name")
    p.set_defaults(fn=cmd_add)

    p = sub.add_parser("open", help="launch chrome profile for an account")
    p.add_argument("name")
    p.add_argument("--platform", required=True)
    p.add_argument("--url", default=None)
    p.set_defaults(fn=cmd_open)

    p = sub.add_parser("list", help="list accounts and state")
    p.set_defaults(fn=cmd_list)

    p = sub.add_parser("eval", help="evaluate JS in the account's active tab")
    p.add_argument("name")
    p.add_argument("js")
    p.set_defaults(fn=cmd_eval)

    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
