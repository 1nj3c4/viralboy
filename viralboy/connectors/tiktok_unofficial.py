"""Unofficial TikTok connector via TikTok Studio (the creator dashboard).

The public profile page (tiktok.com/@user) is anti-bot protected and returns
empty bodies for the item_list XHR. The *Studio* pages
(tiktok.com/tiktokstudio/content) sit behind the login wall and serve the
authenticated creator their own data without anti-bot interference.

Endpoint we tap (verified in this account):
  https://www.tiktok.com/tiktok/creator/manage/item_list/v1/

Each item has: item_id, desc, create_time, duration, cover_url, play_count,
like_count, comment_count, favorite_count.

Shares / watch_time / completion_rate are NOT in the list endpoint - they
live on /tiktokstudio/analytics/<item_id>. Future enhancement: drill in.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from .. import cookies as cookies_mod
from ..config import Config
from .instagram import FetchedPost  # shared dataclass

log = logging.getLogger(__name__)

STUDIO_CONTENT_URL = "https://www.tiktok.com/tiktokstudio/content"
ITEM_LIST_PATH = "/tiktok/creator/manage/item_list"
DEFAULT_TIMEOUT_MS = 30000
SCROLL_PASSES = 6
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0.0.0 Safari/537.36"
)


def _epoch_to_iso(ts: int | None) -> str | None:
    if ts is None:
        return None
    try:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError, OSError):
        return None


def _as_int(v: Any) -> int | None:
    if v is None:
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _ensure_playwright():
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except ImportError as e:
        raise RuntimeError(
            "Playwright is not installed. Run `pipx install -e .` from "
            "~/projects/eboy to refresh deps."
        ) from e


def _cookies_for_playwright(cfg: Config) -> list[dict[str, Any]]:
    cookie_path = cookies_mod.cookie_file(cfg, "tiktok")
    if not cookie_path.exists():
        raise RuntimeError(
            "No TikTok cookies. Log into tiktok.com in your browser, then run "
            "`viralboy login --browser chrome`."
        )
    jar = cookies_mod.load(cookie_path)
    out: list[dict[str, Any]] = []
    for c in jar:
        if not c.value:
            continue
        cookie: dict[str, Any] = {
            "name": c.name,
            "value": c.value,
            "domain": c.domain,
            "path": c.path or "/",
            "secure": bool(c.secure),
            "httpOnly": bool(getattr(c, "_rest", {}).get("HttpOnly", False)),
        }
        if c.expires:
            cookie["expires"] = int(c.expires)
        out.append(cookie)
    return out


def _resolve_username(cfg: Config) -> str:
    return getattr(cfg, "tiktok_username", "") or "you"


def _first_str(v: Any) -> str | None:
    """TikTok Studio sometimes returns CDN URLs as lists [primary, fallback]. Pick first."""
    if v is None:
        return None
    if isinstance(v, str):
        return v or None
    if isinstance(v, list):
        for item in v:
            if isinstance(item, str) and item:
                return item
    return None


def _item_to_fetched(item: dict[str, Any], username: str) -> FetchedPost | None:
    item_id = item.get("item_id") or item.get("aweme_id") or item.get("id")
    if not item_id:
        return None
    item_id = str(item_id)
    return FetchedPost(
        platform="tiktok",
        platform_post_id=item_id,
        permalink=f"https://www.tiktok.com/@{username}/video/{item_id}",
        caption=item.get("desc") or item.get("title") or "",
        media_type="VIDEO",
        posted_at=_epoch_to_iso(item.get("create_time") or item.get("post_time")),
        thumbnail_url=_first_str(item.get("cover_url")),
        duration_seconds=float(item["duration"]) if item.get("duration") is not None else None,
        stats={
            "views": _as_int(item.get("play_count")),
            "likes": _as_int(item.get("like_count")),
            "comments": _as_int(item.get("comment_count")),
            "shares": _as_int(item.get("share_count")),
            "saves": _as_int(item.get("favorite_count") or item.get("collect_count")),
            "reach": None,
            "impressions": None,
            "watch_time_seconds": None,
            "avg_watch_time_seconds": None,
            "completion_rate": None,
        },
        raw={"item": item},
    )


def _scrape_studio(cfg: Config, *, max_posts: int, headless: bool = True
                  ) -> tuple[str, list[FetchedPost]]:
    _ensure_playwright()
    from playwright.sync_api import sync_playwright

    cookies_list = _cookies_for_playwright(cfg)
    captured: list[dict[str, Any]] = []
    seen: set[str] = set()
    resolved_handle = _resolve_username(cfg)

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=headless, channel="chrome")
        except Exception:
            browser = p.chromium.launch(headless=headless)
        ctx = browser.new_context(
            user_agent=USER_AGENT,
            viewport={"width": 1440, "height": 900},
            locale="en-US",
        )
        try:
            ctx.add_cookies(cookies_list)
        except Exception as e:
            log.warning("Some cookies could not be added: %s", e)

        page = ctx.new_page()

        def on_response(resp):
            if ITEM_LIST_PATH not in resp.url:
                return
            try:
                data = resp.json()
            except Exception:
                return
            items = data.get("item_list") or data.get("itemList") or []
            for it in items:
                if not isinstance(it, dict):
                    continue
                vid = str(it.get("item_id") or it.get("aweme_id") or it.get("id") or "")
                if not vid or vid in seen:
                    continue
                seen.add(vid)
                captured.append(it)

        page.on("response", on_response)

        log.info("Opening TikTok Studio: %s", STUDIO_CONTENT_URL)
        page.goto(STUDIO_CONTENT_URL, wait_until="domcontentloaded", timeout=DEFAULT_TIMEOUT_MS)
        page.wait_for_timeout(4000)

        # Try to resolve the real uniqueId from /tiktokstudio/api/web/user.
        try:
            user_blob = page.evaluate("""
                async () => {
                    try {
                        const r = await fetch('/tiktokstudio/api/web/user', { credentials: 'include' });
                        return r.ok ? await r.text() : null;
                    } catch(e) { return null; }
                }
            """)
            if user_blob:
                u = json.loads(user_blob)
                cand = (u.get("user") or (u.get("data") or {}).get("user") or {})
                if cand.get("uniqueId"):
                    resolved_handle = cand["uniqueId"]
        except Exception as e:
            log.debug("user blob fetch skipped: %s", e)

        for _ in range(SCROLL_PASSES):
            if len(captured) >= max_posts:
                break
            try:
                page.mouse.wheel(0, 4000)
                page.wait_for_timeout(1500)
            except Exception:
                break

        page.wait_for_timeout(1500)
        browser.close()

    posts: list[FetchedPost] = []
    for it in captured[:max_posts]:
        fp = _item_to_fetched(it, resolved_handle)
        if fp:
            posts.append(fp)
    log.info("TikTok Studio: captured %d items, kept %d", len(captured), len(posts))
    return resolved_handle, posts


def whoami(cfg: Config) -> str | None:
    try:
        handle, _ = _scrape_studio(cfg, max_posts=1)
        return handle
    except Exception as e:
        log.warning("TikTok whoami failed: %s", e)
        return None


def fetch_all(cfg: Config, *, max_posts: int = 60) -> list[FetchedPost]:
    handle, posts = _scrape_studio(cfg, max_posts=max_posts)
    log.info("Pulled %d TikTok posts via Studio (handle=@%s)", len(posts), handle)
    return posts
