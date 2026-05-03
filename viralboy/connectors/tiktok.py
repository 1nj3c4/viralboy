from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import requests

from ..config import Config
from .instagram import FetchedPost  # shared dataclass shape

log = logging.getLogger(__name__)

TIKTOK_BASE = "https://open.tiktokapis.com/v2"

VIDEO_FIELDS = (
    "id,title,video_description,duration,cover_image_url,share_url,embed_link,"
    "view_count,like_count,comment_count,share_count,create_time"
)


def _epoch_to_iso(ts: int | None) -> str | None:
    if ts is None:
        return None
    try:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError, OSError):
        return None


def _post(path: str, token: str, body: dict[str, Any], params: dict[str, Any] | None = None) -> dict[str, Any]:
    url = f"{TIKTOK_BASE}{path}"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    r = requests.post(url, json=body, params=params, headers=headers, timeout=30)
    log.debug("TikTok POST %s -> %s", path, r.status_code)
    if r.status_code >= 400:
        try:
            payload = r.json()
        except ValueError:
            payload = {"text": r.text[:500]}
        raise RuntimeError(f"TikTok API error {r.status_code}: {payload}")
    return r.json()


def _list_videos(token: str, *, page_limit: int = 5, page_size: int = 20) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    cursor: int | None = 0
    pages = 0
    while pages < page_limit:
        body: dict[str, Any] = {"max_count": page_size}
        if cursor:
            body["cursor"] = cursor
        data = _post("/video/list/", token, body=body, params={"fields": VIDEO_FIELDS})
        block = data.get("data") or {}
        items.extend(block.get("videos") or [])
        if not block.get("has_more"):
            break
        cursor = block.get("cursor")
        if cursor is None:
            break
        pages += 1
    return items


def _to_stats(v: dict[str, Any]) -> dict[str, Any]:
    return {
        "views": v.get("view_count"),
        "likes": v.get("like_count"),
        "comments": v.get("comment_count"),
        "shares": v.get("share_count"),
        "saves": None,
        "reach": None,
        "impressions": None,
        "watch_time_seconds": None,
        "avg_watch_time_seconds": None,
        "completion_rate": None,
    }


def fetch_all(cfg: Config, *, page_limit: int = 5) -> list[FetchedPost]:
    if not cfg.has_tiktok():
        return []
    videos = _list_videos(cfg.tiktok_access_token, page_limit=page_limit)
    out: list[FetchedPost] = []
    for v in videos:
        vid = v.get("id")
        if not vid:
            continue
        duration = v.get("duration")
        out.append(FetchedPost(
            platform="tiktok",
            platform_post_id=str(vid),
            permalink=v.get("share_url") or v.get("embed_link"),
            caption=v.get("title") or v.get("video_description"),
            media_type="VIDEO",
            posted_at=_epoch_to_iso(v.get("create_time")),
            thumbnail_url=v.get("cover_image_url"),
            duration_seconds=float(duration) if duration is not None else None,
            stats=_to_stats(v),
            raw={"video": v},
        ))
    return out
