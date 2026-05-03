"""Browser cookie extraction for the unofficial connectors.

Pulls IG / TikTok session cookies straight out of Chrome / Firefox / Safari /
Edge / Brave on this Mac via browser_cookie3 (which knows how to talk to the
macOS Keychain to decrypt Chrome's encrypted cookie blob).

Cookies are persisted as Netscape-format cookies.txt files inside the user's
config dir, mode 0600. Nothing leaves the machine.
"""
from __future__ import annotations

import http.cookiejar
import logging
import os
from pathlib import Path
from typing import Callable

import browser_cookie3 as bc3

from .config import Config

log = logging.getLogger(__name__)

DOMAINS = {
    "instagram": ".instagram.com",
    "tiktok": ".tiktok.com",
}

REQUIRED_COOKIES = {
    "instagram": {"sessionid"},
    "tiktok": {"sessionid"},
}

BROWSERS: dict[str, Callable[..., http.cookiejar.CookieJar]] = {
    "chrome": bc3.chrome,
    "brave": bc3.brave,
    "edge": bc3.edge,
    "firefox": bc3.firefox,
    "safari": bc3.safari,
    "arc": getattr(bc3, "arc", bc3.chrome),
}


def cookies_dir(cfg: Config) -> Path:
    d = cfg.config_dir / "cookies"
    d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    return d


def cookie_file(cfg: Config, platform: str) -> Path:
    return cookies_dir(cfg) / f"{platform}.txt"


def list_supported_browsers() -> list[str]:
    return sorted(BROWSERS.keys())


def _filter_jar(jar: http.cookiejar.CookieJar, domain: str) -> http.cookiejar.MozillaCookieJar:
    out = http.cookiejar.MozillaCookieJar()
    suffix = domain.lstrip(".")
    for c in jar:
        if c.domain.endswith(suffix):
            out.set_cookie(c)
    return out


def extract(browser: str, platform: str) -> http.cookiejar.MozillaCookieJar:
    """Pull cookies for the given platform out of the named browser."""
    if browser not in BROWSERS:
        raise ValueError(
            f"Unknown browser '{browser}'. Try one of: {', '.join(list_supported_browsers())}"
        )
    if platform not in DOMAINS:
        raise ValueError(f"Unknown platform '{platform}'. Try: instagram, tiktok")
    domain = DOMAINS[platform]
    log.info("Extracting cookies for %s from %s", platform, browser)
    full_jar = BROWSERS[browser](domain_name=domain.lstrip("."))
    return _filter_jar(full_jar, domain)


def save(jar: http.cookiejar.MozillaCookieJar, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    jar.save(filename=str(path), ignore_discard=True, ignore_expires=True)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def load(path: Path) -> http.cookiejar.MozillaCookieJar:
    jar = http.cookiejar.MozillaCookieJar()
    jar.load(filename=str(path), ignore_discard=True, ignore_expires=True)
    return jar


def cookies_as_dict(jar: http.cookiejar.CookieJar) -> dict[str, str]:
    return {c.name: c.value for c in jar if c.value}


def health(jar: http.cookiejar.CookieJar, platform: str) -> tuple[bool, list[str]]:
    """Return (ok, missing_required_cookie_names)."""
    have = {c.name for c in jar}
    need = REQUIRED_COOKIES.get(platform, set())
    missing = sorted(need - have)
    return (not missing, missing)
