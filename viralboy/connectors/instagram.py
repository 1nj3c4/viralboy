from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import requests

from ..config import Config

log = logging.getLogger(__name__)

GRAPH_BASE = "https://graph.facebook.com/v21.0"

DEFAULT_METRICS = ["views", "reach", "likes", "comments", "shares", "saved", "total_interactions"]
MEDIA_FIELDS = "id,caption,media_type,media_product_type,permalink,thumbnail_url,media_url,timestamp"


@dataclass
class FetchedPost:
    platform: str
    platform_post_id: str
    permalink: str | None
    caption: str | None
    media_type: str | None
    posted_at: str | None
    thumbnail_url: str | None
    duration_seconds: float | None
    stats: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)


def _normalize_ts(ts: str | None) -> str | None:
    if not ts:
        return None
    try:
        dt = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S%z")
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return ts


def _request(url: str, params: dict[str, Any]) -> dict[str, Any]:
    r = requests.get(url, params=params, timeout=30)
    log.debug("IG GET %s -> %s", url, r.status_code)
    if r.status_code >= 400:
        try:
            payload = r.json()
        except ValueError:
            payload = {"text": r.text[:500]}
        raise RuntimeError(f"Instagram API error {r.status_code}: {payload}")
    return r.json()


def _list_media(account_id: str, token: str, page_limit: int = 5) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    url = f"{GRAPH_BASE}/{account_id}/media"
    params: dict[str, Any] = {"fields": MEDIA_FIELDS, "access_token": token, "limit": 50}
    pages = 0
    while url and pages < page_limit:
        data = _request(url, params)
        items.extend(data.get("data", []))
        next_url = (data.get("paging") or {}).get("next")
        if not next_url:
            break
        url = next_url
        params = {}
        pages += 1
    return items


def _fetch_insights(media_id: str, token: str, media_type: str | None) -> dict[str, Any]:
    metrics = list(DEFAULT_METRICS)
    if media_type == "IMAGE":
        metrics = ["reach", "likes", "comments", "saved", "total_interactions"]
    try:
        data = _request(
            f"{GRAPH_BASE}/{media_id}/insights",
            {"metric": ",".join(metrics), "access_token": token},
        )
    except RuntimeError as e:
        log.warning("Skipping insights for %s: %s", media_id, e)
        return {}

    out: dict[str, Any] = {}
    for entry in data.get("data", []):
        name = entry.get("name")
        values = entry.get("values") or []
        out[name] = values[0].get("value") if values else None
    return out


def _to_stats(insights: dict[str, Any]) -> dict[str, Any]:
    return {
        "views": insights.get("views"),
        "likes": insights.get("likes"),
        "comments": insights.get("comments"),
        "shares": insights.get("shares"),
        "saves": insights.get("saved"),
        "reach": insights.get("reach"),
        "impressions": insights.get("impressions"),
        "watch_time_seconds": None,
        "avg_watch_time_seconds": None,
        "completion_rate": None,
    }


def fetch_all(cfg: Config, *, page_limit: int = 5) -> list[FetchedPost]:
    if not cfg.has_instagram():
        return []
    media = _list_media(cfg.ig_business_account_id, cfg.ig_access_token, page_limit=page_limit)
    out: list[FetchedPost] = []
    for m in media:
        media_id = m.get("id")
        if not media_id:
            continue
        insights = _fetch_insights(media_id, cfg.ig_access_token, m.get("media_type"))
        out.append(FetchedPost(
            platform="instagram",
            platform_post_id=str(media_id),
            permalink=m.get("permalink"),
            caption=m.get("caption"),
            media_type=m.get("media_product_type") or m.get("media_type"),
            posted_at=_normalize_ts(m.get("timestamp")),
            thumbnail_url=m.get("thumbnail_url") or m.get("media_url"),
            duration_seconds=None,
            stats=_to_stats(insights),
            raw={"media": m, "insights": insights},
        ))
    return out
