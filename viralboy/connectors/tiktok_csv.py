"""Import TikTok analytics CSV exports into the same posts/stats tables the API
connectors write to.

TikTok's CSV format varies (personal / creator / business / Studio export, plus
language localisation), so we do tolerant header matching: lower-case, strip
non-alphanumeric, then look up against a synonyms map.
"""
from __future__ import annotations

import csv
import hashlib
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .instagram import FetchedPost  # shared dataclass

log = logging.getLogger(__name__)

VIDEO_ID_RE = re.compile(r"/video/(\d+)")

# Map of normalized-header  ->  internal field name we want to populate.
# All keys are lowercased + alnum-only.
COLUMN_SYNONYMS: dict[str, str] = {
    # Identity
    "videoid": "video_id",
    "id": "video_id",
    "videolink": "video_url",
    "videourl": "video_url",
    "link": "video_url",
    "url": "video_url",
    "permalink": "video_url",
    # Caption / description
    "description": "caption",
    "caption": "caption",
    "title": "caption",
    "videodescription": "caption",
    "post": "caption",
    # Posted date
    "dateposted": "posted_at",
    "publishtime": "posted_at",
    "publishedat": "posted_at",
    "date": "posted_at",
    "createtime": "posted_at",
    "datetime": "posted_at",
    # Duration
    "videoduration": "duration_seconds",
    "duration": "duration_seconds",
    "durationseconds": "duration_seconds",
    "videolength": "duration_seconds",
    # Engagement
    "videoviews": "views",
    "totalviews": "views",
    "views": "views",
    "playcount": "views",
    "likes": "likes",
    "totallikes": "likes",
    "diggcount": "likes",
    "comments": "comments",
    "totalcomments": "comments",
    "shares": "shares",
    "totalshares": "shares",
    "saves": "saves",
    "totalsaves": "saves",
    "bookmarks": "saves",
    "favorites": "saves",
    "reach": "reach",
    "totalreach": "reach",
    "uniqueviewers": "reach",
    "impressions": "impressions",
    "totalimpressions": "impressions",
    # Watch time
    "totalplaytime": "watch_time_seconds",
    "totalwatchtime": "watch_time_seconds",
    "watchtimeseconds": "watch_time_seconds",
    "averagewatchtime": "avg_watch_time_seconds",
    "avgwatchtime": "avg_watch_time_seconds",
    "averagetimewatched": "avg_watch_time_seconds",
    "completionrate": "completion_rate",
    "fullvideowatchedrate": "completion_rate",
    "fullvideowatchrate": "completion_rate",
}


def _normalize(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").strip().lower())


def _to_int(v: Any) -> int | None:
    if v is None:
        return None
    s = str(v).strip().replace(",", "").replace(" ", "")
    if not s or s == "-":
        return None
    m = re.fullmatch(r"([\d.]+)\s*([KkMmBb])?", s)
    if m:
        num = float(m.group(1))
        suf = (m.group(2) or "").lower()
        mult = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000}.get(suf, 1)
        return int(num * mult)
    try:
        return int(float(s))
    except ValueError:
        return None


def _to_float(v: Any) -> float | None:
    if v is None:
        return None
    s = str(v).strip().replace(",", "")
    if not s or s == "-":
        return None
    if re.fullmatch(r"\d+:\d{2}(:\d{2})?", s):
        parts = [int(p) for p in s.split(":")]
        if len(parts) == 2:
            return parts[0] * 60 + parts[1]
        if len(parts) == 3:
            return parts[0] * 3600 + parts[1] * 60 + parts[2]
    if s.endswith("%"):
        try:
            return float(s[:-1]) / 100.0
        except ValueError:
            return None
    try:
        return float(s)
    except ValueError:
        return None


_DATE_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M:%SZ",
    "%Y-%m-%d",
    "%m/%d/%Y %H:%M:%S",
    "%m/%d/%Y %H:%M",
    "%m/%d/%Y",
    "%d/%m/%Y",
    "%b %d, %Y",
    "%b %d %Y",
)


def _to_iso(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    if not s:
        return None
    for fmt in _DATE_FORMATS:
        try:
            dt = datetime.strptime(s, fmt)
            return dt.replace(tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            continue
    return s


def _video_id_from_url(url: str | None) -> str | None:
    if not url:
        return None
    m = VIDEO_ID_RE.search(url)
    return m.group(1) if m else None


def _open_csv_with_skip(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    """TikTok analytics CSVs sometimes have 1-3 preamble lines before the real
    column row. Auto-detect the header row by scanning for a synonym we know."""
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    lines = text.splitlines()
    header_idx = 0
    for i, line in enumerate(lines[:10]):
        norm_tokens = {_normalize(c) for c in line.split(",")}
        if norm_tokens & set(COLUMN_SYNONYMS.keys()):
            header_idx = i
            break
    body = "\n".join(lines[header_idx:])
    reader = csv.DictReader(body.splitlines())
    return list(reader.fieldnames or []), list(reader)


def _row_to_post(row: dict[str, str], header_map: dict[str, str], username: str) -> FetchedPost | None:
    fields: dict[str, Any] = {}
    for csv_header, raw_val in row.items():
        if csv_header is None:
            continue
        norm = _normalize(csv_header)
        target = header_map.get(norm) or COLUMN_SYNONYMS.get(norm)
        if not target:
            continue
        fields[target] = raw_val

    video_id = (fields.get("video_id") or "").strip() or _video_id_from_url(fields.get("video_url"))
    if not video_id:
        seed = f"{fields.get('caption','')}|{fields.get('posted_at','')}"
        if not seed.strip("|"):
            return None
        video_id = "csv-" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:16]

    permalink = fields.get("video_url") or f"https://www.tiktok.com/@{username}/video/{video_id}"

    return FetchedPost(
        platform="tiktok",
        platform_post_id=str(video_id),
        permalink=permalink,
        caption=fields.get("caption") or "",
        media_type="VIDEO",
        posted_at=_to_iso(fields.get("posted_at")),
        thumbnail_url=None,
        duration_seconds=_to_float(fields.get("duration_seconds")),
        stats={
            "views": _to_int(fields.get("views")),
            "likes": _to_int(fields.get("likes")),
            "comments": _to_int(fields.get("comments")),
            "shares": _to_int(fields.get("shares")),
            "saves": _to_int(fields.get("saves")),
            "reach": _to_int(fields.get("reach")),
            "impressions": _to_int(fields.get("impressions")),
            "watch_time_seconds": _to_float(fields.get("watch_time_seconds")),
            "avg_watch_time_seconds": _to_float(fields.get("avg_watch_time_seconds")),
            "completion_rate": _to_float(fields.get("completion_rate")),
        },
        raw={"csv_row": row},
    )


def import_csv(path: Path, *, username: str | None) -> list[FetchedPost]:
    if not path.exists():
        raise RuntimeError(f"CSV not found: {path}")
    handle = (username or "you").lstrip("@")
    headers, rows = _open_csv_with_skip(path)
    if not rows:
        return []
    log.info("CSV %s: %d rows, headers: %s", path.name, len(rows), headers)

    header_map: dict[str, str] = {}
    for h in headers:
        norm = _normalize(h or "")
        if norm in COLUMN_SYNONYMS:
            header_map[norm] = COLUMN_SYNONYMS[norm]

    out: list[FetchedPost] = []
    for r in rows:
        try:
            fp = _row_to_post(r, header_map, handle)
            if fp:
                out.append(fp)
        except Exception as e:
            log.warning("Skipping CSV row: %s", e)
    return out
