"""Multi-account Chrome profile + CDP port manager.

Each platform account gets an isolated Chrome user-data-dir and a fixed
debugging port. Profiles live under chrome_profiles/ (gitignored: they
contain live cookies).

Design notes:
- Chromium is located once and cached.
- A profile is "running" if its port answers http://127.0.0.1:<port>/json/version.
- We never spawn more than one Chrome per profile (re-launching with the
  same user-data-dir while running corrupts the profile).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PROFILES_DIR = PROJECT_ROOT / "chrome_profiles"

# Base port block chosen to avoid known local services
# (4533/45332/5433/15433/8000/8092/8765 etc).
PORT_BASE = 9300

CHROME_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def find_chromium() -> str | None:
    for p in CHROME_CANDIDATES:
        if Path(p).is_file():
            return p
    which = shutil.which("chrome") or shutil.which("msedge")
    return which


@dataclass
class Account:
    name: str          # short alias, e.g. "tb1", "jd-main"
    platform: str      # "taobao" | "jd" | "douyin"
    port: int
    profile_dir: Path

    @property
    def running(self) -> bool:
        return cdp_alive(self.port)


def account_port(name: str) -> int:
    """Deterministic port per account name so restarts reuse the same port.

    Note: builtin hash() is salted per process for str (PYTHONHASHSEED),
    so we must use a stable hash like md5.
    """
    import hashlib
    digest = hashlib.md5(name.encode("utf-8")).digest()
    return PORT_BASE + (int.from_bytes(digest[:2], "big") % 500)


def cdp_alive(port: int) -> bool:
    try:
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/json/version", timeout=1.5
        ) as r:
            return r.status == 200
    except Exception:
        return False


def get_account(name: str, platform: str) -> Account:
    profile_dir = PROFILES_DIR / f"{platform}_{name}"
    return Account(name=name, platform=platform, port=account_port(f"{platform}_{name}"),
                   profile_dir=profile_dir)


def launch(account: Account, start_url: str = "about:blank", headless: bool = False) -> bool:
    """Launch Chrome for this account. Returns True if alive after launch."""
    if account.running:
        return True
    exe = find_chromium()
    if not exe:
        raise RuntimeError("No Chrome/Edge found in standard locations")
    account.profile_dir.mkdir(parents=True, exist_ok=True)
    args = [
        exe,
        f"--user-data-dir={account.profile_dir}",
        f"--remote-debugging-port={account.port}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=Translate",
        "--window-size=1280,900",
    ]
    if headless:
        args.append("--headless=new")
    args.append(start_url)
    subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.time() + 15
    while time.time() < deadline:
        if cdp_alive(account.port):
            return True
        time.sleep(0.4)
    return False


def list_accounts() -> list[Account]:
    """List profiles found on disk plus any in the local registry file."""
    registry_path = PROJECT_ROOT / "config.json"
    out: list[Account] = []
    seen: set[str] = set()
    if registry_path.is_file():
        try:
            data = json.loads(registry_path.read_text(encoding="utf-8"))
            for item in data.get("accounts", []):
                acc = get_account(item["name"], item["platform"])
                out.append(acc)
                seen.add(acc.profile_dir.name)
        except Exception as e:  # corrupted config: keep disk-scan results
            print(f"[warn] config.json unreadable: {e}")
    if PROFILES_DIR.is_dir():
        for d in sorted(PROFILES_DIR.iterdir()):
            if d.is_dir() and "_" in d.name and d.name not in seen:
                platform, name = d.name.split("_", 1)
                out.append(get_account(name, platform))
    return out
