"""Unofficial Instagram connector using instaloader + browser session cookies.

Only enumerates *your own* posts. Engagement metrics that require the official
Insights API (saves, reach, watch time) stay None. View / like / comment counts
come from the data instaloader sees while authenticated as you.
"""
from __future__ import annotations

import logging
from datetime import timezone
from typing import Any

import instaloader

from .. import cookies as cookies_mod
from ..config import Config
from .instagram import FetchedPost  # shared dataclass

log = logging.getLogger(__name__)


def _build_loader(cfg: Config) -> tuple[instaloader.Instaloader, str]:
    """Return (loader, ig_username)."""
    cookie_path = cookies_mod.cookie_file(cfg, "instagram")
    if not cookie_path.exists():
        raise RuntimeError(
            "No Instagram cookies. Log into instagram.com in your browser, "
            "then run `viralboy login --browser chrome`."
        )
    jar = cookies_mod.load(cookie_path)
    ok, missing = cookies_mod.health(jar, "instagram")
    if not ok:
        raise RuntimeError(
            f"Instagram cookie jar missing required cookies: {missing}. "
            "Log into instagram.com in your browser first, then re-run `viralboy login`."
        )

    loader = instaloader.Instaloader(
        download_pictures=False,
        download_videos=False,
        download_video_thumbnails=False,
        download_geotags=False,
        download_comments=False,
        save_metadata=False,
        compress_json=False,
        quiet=True,
    )
    loader.context._session.cookies.update(
        {c.name: c.value for c in jar if c.value}
    )

    try:
        username = loader.test_login()
    except Exception as e:
        raise RuntimeError(f"Instagram session check failed: {e}") from e
    if not username:
        raise RuntimeError(
            "Instagram session is not logged in. Open instagram.com in your browser, "
            "log in, then re-run `viralboy login`."
        )
    loader.context.username = username
    return loader, username


def _media_type(post: instaloader.Post) -> str:
    if post.is_video:
        dur = post.video_duration or 0
        if post.typename == "GraphVideo" and 0 < dur <= 90:
            return "REEL"
        return "VIDEO"
    if post.typename == "GraphSidecar":
        return "CAROUSEL_ALBUM"
    return "IMAGE"


def _to_fetched(post: instaloader.Post) -> FetchedPost:
    posted_at = post.date_utc.replace(tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    permalink = f"https://www.instagram.com/p/{post.shortcode}/"
    stats: dict[str, Any] = {
        "views": getattr(post, "video_view_count", None) if post.is_video else None,
        "likes": post.likes,
        "comments": post.comments,
        "shares": None,
        "saves": None,
        "reach": None,
        "impressions": None,
        "watch_time_seconds": None,
        "avg_watch_time_seconds": None,
        "completion_rate": None,
    }
    raw = {
        "shortcode": post.shortcode,
        "mediaid": post.mediaid,
        "typename": post.typename,
        "is_video": post.is_video,
        "owner": post.owner_username,
    }
    return FetchedPost(
        platform="instagram",
        platform_post_id=str(post.mediaid),
        permalink=permalink,
        caption=post.caption,
        media_type=_media_type(post),
        posted_at=posted_at,
        thumbnail_url=post.url,
        duration_seconds=float(post.video_duration) if (post.is_video and post.video_duration) else None,
        stats=stats,
        raw=raw,
    )


def fetch_all(cfg: Config, *, max_posts: int = 100) -> list[FetchedPost]:
    loader, username = _build_loader(cfg)
    log.info("Fetching IG posts for @%s (cookie session)", username)
    profile = instaloader.Profile.from_username(loader.context, username)
    out: list[FetchedPost] = []
    for i, post in enumerate(profile.get_posts()):
        if i >= max_posts:
            break
        try:
            out.append(_to_fetched(post))
        except Exception as e:
            log.warning("Skipping IG post %s: %s", getattr(post, "shortcode", "?"), e)
    log.info("Pulled %d IG posts via cookies", len(out))
    return out


def whoami(cfg: Config) -> str | None:
    """Verify the cookie jar can log in and return the username."""
    try:
        _, username = _build_loader(cfg)
        return username
    except Exception as e:
        log.warning("IG whoami failed: %s", e)
        return None
