from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".webm"}


@dataclass
class LocalBrief:
    path: Path
    slug: str
    title: str | None
    hook: str | None
    language: str | None
    parsed: dict
    mtime_iso: str
    video_path: Path | None


def _iso_mtime(p: Path) -> str:
    return datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _extract_brief_fields(parsed: dict) -> tuple[str | None, str | None, str | None]:
    """Best-effort across the user's brief schemas."""
    title = parsed.get("title") or parsed.get("name")
    if not title and isinstance(parsed.get("video"), dict):
        title = parsed["video"].get("title")

    hook = parsed.get("hook") or parsed.get("opening") or parsed.get("intro")
    if not hook and isinstance(parsed.get("scenes"), list) and parsed["scenes"]:
        first = parsed["scenes"][0]
        if isinstance(first, dict):
            hook = first.get("text") or first.get("script") or first.get("caption")

    language = parsed.get("language") or parsed.get("lang")
    return title, hook, language


def _find_video_for_brief(brief_path: Path, out_dir: Path) -> Path | None:
    slug = brief_path.stem
    for ext in VIDEO_EXTS:
        candidate = out_dir / f"{slug}{ext}"
        if candidate.exists():
            return candidate
    if out_dir.exists():
        for child in out_dir.iterdir():
            if child.suffix.lower() in VIDEO_EXTS and child.stem.startswith(slug):
                return child
    return None


def scan_marketing_dir(marketing_dir: Path) -> list[LocalBrief]:
    """Walk marketing_dir/plans/*.json and pair with marketing_dir/out/<slug>.mp4."""
    plans_dir = marketing_dir / "plans"
    out_dir = marketing_dir / "out"
    if not plans_dir.exists():
        return []

    results: list[LocalBrief] = []
    for plan in sorted(plans_dir.glob("*.json")):
        try:
            parsed = json.loads(plan.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if not isinstance(parsed, dict):
            continue
        title, hook, language = _extract_brief_fields(parsed)
        if not language and plan.stem.endswith("-ro"):
            language = "ro"
        results.append(LocalBrief(
            path=plan,
            slug=plan.stem,
            title=title,
            hook=hook,
            language=language,
            parsed=parsed,
            mtime_iso=_iso_mtime(plan),
            video_path=_find_video_for_brief(plan, out_dir),
        ))
    return results


def _normalize_for_match(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def match_post_to_brief(*, caption: str | None, permalink: str | None,
                        briefs: Iterable[LocalBrief]) -> LocalBrief | None:
    """Match a posted IG/TikTok post to a local brief by slug appearing in the caption
    or permalink. Falls back to title token overlap."""
    haystack = " ".join(filter(None, [caption or "", permalink or ""]))
    haystack_n = _normalize_for_match(haystack)
    if not haystack_n:
        return None

    best: tuple[int, LocalBrief] | None = None
    for b in briefs:
        slug_n = _normalize_for_match(b.slug.replace("-ro", ""))
        if slug_n and slug_n in haystack_n:
            score = len(slug_n)
            if best is None or score > best[0]:
                best = (score, b)
    if best:
        return best[1]

    for b in briefs:
        title_n = _normalize_for_match(b.title or "")
        if len(title_n) >= 8 and title_n in haystack_n:
            return b
    return None
