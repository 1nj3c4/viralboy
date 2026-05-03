from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform TEXT NOT NULL CHECK(platform IN ('instagram','tiktok')),
    platform_post_id TEXT NOT NULL,
    permalink TEXT,
    caption TEXT,
    media_type TEXT,
    posted_at TEXT,
    thumbnail_url TEXT,
    duration_seconds REAL,
    brief_path TEXT,
    local_video_path TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(platform, platform_post_id)
);

CREATE TABLE IF NOT EXISTS stats_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    captured_at TEXT NOT NULL,
    views INTEGER,
    likes INTEGER,
    comments INTEGER,
    shares INTEGER,
    saves INTEGER,
    reach INTEGER,
    impressions INTEGER,
    watch_time_seconds REAL,
    avg_watch_time_seconds REAL,
    completion_rate REAL,
    raw_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_stats_post ON stats_snapshots(post_id, captured_at);

CREATE TABLE IF NOT EXISTS briefs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    brief_path TEXT NOT NULL UNIQUE,
    slug TEXT,
    title TEXT,
    hook TEXT,
    language TEXT,
    parsed_json TEXT,
    mtime TEXT
);

CREATE TABLE IF NOT EXISTS insights (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    generated_at TEXT NOT NULL,
    scope TEXT,
    summary_md TEXT,
    raw_json TEXT
);

CREATE TABLE IF NOT EXISTS suggestions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    generated_at TEXT NOT NULL,
    brief_md TEXT,
    source_insight_id INTEGER REFERENCES insights(id) ON DELETE SET NULL
);
"""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@contextmanager
def connect(db_path: Path) -> Iterator[sqlite3.Connection]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db(db_path: Path) -> None:
    with connect(db_path) as conn:
        conn.executescript(SCHEMA)


def upsert_post(conn: sqlite3.Connection, *, platform: str, platform_post_id: str,
                permalink: str | None, caption: str | None, media_type: str | None,
                posted_at: str | None, thumbnail_url: str | None,
                duration_seconds: float | None) -> int:
    conn.execute(
        """
        INSERT INTO posts (platform, platform_post_id, permalink, caption, media_type,
                           posted_at, thumbnail_url, duration_seconds, created_at)
        VALUES (?,?,?,?,?,?,?,?,?)
        ON CONFLICT(platform, platform_post_id) DO UPDATE SET
            permalink=excluded.permalink,
            caption=excluded.caption,
            media_type=excluded.media_type,
            posted_at=excluded.posted_at,
            thumbnail_url=excluded.thumbnail_url,
            duration_seconds=excluded.duration_seconds
        """,
        (platform, platform_post_id, permalink, caption, media_type, posted_at,
         thumbnail_url, duration_seconds, utc_now_iso()),
    )
    row = conn.execute(
        "SELECT id FROM posts WHERE platform=? AND platform_post_id=?",
        (platform, platform_post_id),
    ).fetchone()
    return int(row["id"])


def insert_snapshot(conn: sqlite3.Connection, *, post_id: int, stats: dict[str, Any],
                    raw: dict[str, Any] | None = None) -> None:
    conn.execute(
        """
        INSERT INTO stats_snapshots (post_id, captured_at, views, likes, comments, shares,
                                     saves, reach, impressions, watch_time_seconds,
                                     avg_watch_time_seconds, completion_rate, raw_json)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            post_id,
            utc_now_iso(),
            stats.get("views"),
            stats.get("likes"),
            stats.get("comments"),
            stats.get("shares"),
            stats.get("saves"),
            stats.get("reach"),
            stats.get("impressions"),
            stats.get("watch_time_seconds"),
            stats.get("avg_watch_time_seconds"),
            stats.get("completion_rate"),
            json.dumps(raw) if raw is not None else None,
        ),
    )


def attach_brief_to_post(conn: sqlite3.Connection, *, post_id: int,
                         brief_path: str | None, local_video_path: str | None) -> None:
    conn.execute(
        "UPDATE posts SET brief_path=?, local_video_path=? WHERE id=?",
        (brief_path, local_video_path, post_id),
    )


def upsert_brief(conn: sqlite3.Connection, *, brief_path: str, slug: str,
                 title: str | None, hook: str | None, language: str | None,
                 parsed: dict[str, Any], mtime: str) -> None:
    conn.execute(
        """
        INSERT INTO briefs (brief_path, slug, title, hook, language, parsed_json, mtime)
        VALUES (?,?,?,?,?,?,?)
        ON CONFLICT(brief_path) DO UPDATE SET
            slug=excluded.slug,
            title=excluded.title,
            hook=excluded.hook,
            language=excluded.language,
            parsed_json=excluded.parsed_json,
            mtime=excluded.mtime
        """,
        (brief_path, slug, title, hook, language, json.dumps(parsed), mtime),
    )


def insert_insight(conn: sqlite3.Connection, *, scope: str, summary_md: str,
                   raw: dict[str, Any] | None = None) -> int:
    cur = conn.execute(
        "INSERT INTO insights (generated_at, scope, summary_md, raw_json) VALUES (?,?,?,?)",
        (utc_now_iso(), scope, summary_md, json.dumps(raw) if raw is not None else None),
    )
    return int(cur.lastrowid)


def insert_suggestion(conn: sqlite3.Connection, *, brief_md: str,
                      source_insight_id: int | None) -> None:
    conn.execute(
        "INSERT INTO suggestions (generated_at, brief_md, source_insight_id) VALUES (?,?,?)",
        (utc_now_iso(), brief_md, source_insight_id),
    )


def list_posts(conn: sqlite3.Connection, platform: str | None = None) -> list[sqlite3.Row]:
    if platform:
        return list(conn.execute(
            "SELECT * FROM posts WHERE platform=? ORDER BY COALESCE(posted_at, '') DESC",
            (platform,),
        ))
    return list(conn.execute("SELECT * FROM posts ORDER BY COALESCE(posted_at, '') DESC"))


def latest_stats_per_post(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return list(conn.execute(
        """
        SELECT p.*, s.views, s.likes, s.comments, s.shares, s.saves, s.reach,
               s.impressions, s.watch_time_seconds, s.avg_watch_time_seconds,
               s.completion_rate, s.captured_at AS stats_captured_at
        FROM posts p
        LEFT JOIN stats_snapshots s ON s.id = (
            SELECT id FROM stats_snapshots WHERE post_id = p.id
            ORDER BY captured_at DESC LIMIT 1
        )
        ORDER BY COALESCE(s.views, 0) DESC
        """
    ))


def stats_history_for_post(conn: sqlite3.Connection, post_id: int) -> list[sqlite3.Row]:
    return list(conn.execute(
        "SELECT * FROM stats_snapshots WHERE post_id=? ORDER BY captured_at",
        (post_id,),
    ))


def list_insights(conn: sqlite3.Connection, limit: int = 10) -> list[sqlite3.Row]:
    return list(conn.execute(
        "SELECT * FROM insights ORDER BY generated_at DESC LIMIT ?", (limit,)
    ))


def list_suggestions(conn: sqlite3.Connection, limit: int = 10) -> list[sqlite3.Row]:
    return list(conn.execute(
        "SELECT * FROM suggestions ORDER BY generated_at DESC LIMIT ?", (limit,)
    ))


def list_briefs(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return list(conn.execute("SELECT * FROM briefs ORDER BY mtime DESC"))
