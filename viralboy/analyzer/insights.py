from __future__ import annotations

import json
import logging
import sqlite3
from typing import Any

from anthropic import Anthropic

from ..config import Config
from ..storage import db

log = logging.getLogger(__name__)

ANTHROPIC_MODEL = "claude-sonnet-4-6"
GEMINI_MODEL = "gemini-2.5-flash"
MAX_TOKENS = 2048

AI_TELL_LIST = [
    "delve", "tapestry", "underscore", "pivotal", "testament",
    "vibrant", "stunning", "landscape", "interplay",
    "let me know", "here's the thing", "let's dive in", "here's the wild part",
    "game-changer", "revolutionary", "exciting",
    "serves as", "stands as", "boasts",
    "highlighting", "symbolizing",
]


def _call_llm(cfg: Config, prompt: str) -> str:
    """Dispatch to the configured LLM provider. Returns the text response."""
    provider = cfg.effective_llm_provider()
    if provider is None:
        raise RuntimeError(
            "No LLM key set. Add either GEMINI_API_KEY (free tier at "
            "https://aistudio.google.com/apikey) or ANTHROPIC_API_KEY to "
            "~/Library/Application Support/viralboy/.env"
        )
    if provider == "gemini":
        from google import genai
        client = genai.Client(api_key=cfg.gemini_api_key)
        log.info("Using Gemini (%s)", GEMINI_MODEL)
        resp = client.models.generate_content(model=GEMINI_MODEL, contents=prompt)
        return (resp.text or "").strip()
    # anthropic
    client = Anthropic(api_key=cfg.anthropic_api_key)
    log.info("Using Anthropic (%s)", ANTHROPIC_MODEL)
    resp = client.messages.create(
        model=ANTHROPIC_MODEL,
        max_tokens=MAX_TOKENS,
        messages=[{"role": "user", "content": prompt}],
    )
    return "".join(b.text for b in resp.content if getattr(b, "type", None) == "text")


def _post_summary_for_prompt(row: sqlite3.Row, brief_lookup: dict[str, dict[str, Any]]) -> dict[str, Any]:
    brief = brief_lookup.get(row["brief_path"]) if row["brief_path"] else None
    return {
        "platform": row["platform"],
        "permalink": row["permalink"],
        "posted_at": row["posted_at"],
        "duration_seconds": row["duration_seconds"],
        "caption": (row["caption"] or "")[:400],
        "stats": {
            "views": row["views"],
            "likes": row["likes"],
            "comments": row["comments"],
            "shares": row["shares"],
            "saves": row["saves"],
        },
        "brief": {
            "title": brief.get("title") if brief else None,
            "hook": brief.get("hook") if brief else None,
            "language": brief.get("language") if brief else None,
        } if brief else None,
    }


def _build_corpus(cfg: Config, top_n: int = 10, bottom_n: int = 5) -> dict[str, Any]:
    with db.connect(cfg.db_path) as conn:
        rows = db.latest_stats_per_post(conn)
        briefs = {b["brief_path"]: dict(b) for b in db.list_briefs(conn) if b["brief_path"]}
    ranked = [r for r in rows if r["views"] is not None]
    ranked.sort(key=lambda r: r["views"] or 0, reverse=True)
    top = ranked[:top_n]
    bottom = ranked[-bottom_n:] if len(ranked) > top_n else []
    return {
        "total_posts": len(rows),
        "ranked_count": len(ranked),
        "top": [_post_summary_for_prompt(r, briefs) for r in top],
        "bottom": [_post_summary_for_prompt(r, briefs) for r in bottom],
    }


INSIGHT_PROMPT = """You are a short-form video performance analyst. Compare the top
performers to the bottom performers below and write a concise, actionable report.

Output must be markdown with these sections:
1. **TL;DR** - 2-3 bullets. Lead with a number or a direct claim, no hedging.
2. **Patterns in winners** - hook style and first-3-word pattern, video length, caption
   structure, language, format, and whether completion_rate or saves correlate.
3. **Patterns in losers** - what the bottom posts share. Be direct.
4. **Engagement signals** - which hook type (prediction/stakes, tribal split, or
   before/after compression) appears in top posts; whether save rate or share rate
   outpaces like rate (distribution vs resonance); posting-time or format patterns.
5. **Concrete recommendations** - 3-5 specific, testable changes for the next batch.
   Each must include a measurable target (e.g. "aim for >40% completion rate").

Be specific. Reference actual numbers and hook phrases from the data.
Do not use these words or phrases: "delve", "tapestry", "underscore", "pivotal",
"testament", "vibrant", "stunning", "landscape", "interplay", "game-changer",
"revolutionary", "highlighting", "symbolizing", "serves as", "stands as".
Return "INSUFFICIENT_DATA" instead of a report if fewer than 3 posts have stats."""


SUGGEST_PROMPT = """Based on the recent performance data and recommendations below,
generate {n} concrete next-video briefs.

=== HOOK ARCHITECTURE (mandatory) ===
Every hook MUST follow exactly one of these three patterns:

PATTERN A - Prediction + Stakes
  "I think [CONCEPT] is the [YEAR] [CATEGORY] that [OUTCOME]"
  Use when: the account has a contrarian angle performing well.

PATTERN B - Tribal Identity Split
  "[TECHNIQUE] separates [WINNERS] from [EVERYONE ELSE]"
  Use when: top posts address a specific audience identity.

PATTERN C - Before/After Compression
  "What used to require [OLD COMPLEXITY] now [NEW SIMPLICITY]"
  Use when: tutorial or results-based posts are the top performers.

=== PLATFORM RULES ===
TikTok: First 3 words of the hook must contain the primary keyword. Hook works spoken
in 1-3 seconds. Caption under 150 chars, end with a command (not a question).
Instagram Reels: Hook rules identical to TikTok. Caption can be longer but first
sentence is the hook verbatim. End with a direct command ("Save this." "Do this today.").

=== TITLE FORMULA ===
~11 words / 65 characters. Use an odd or specific non-round number (7, 3, 11 not 10).
Title must be the payoff compressed, no clickbait vagueness.

=== ADVERSARIAL CHECK (do internally before outputting) ===
For each brief, ask:
  Skeptic: "Why would I stop scrolling?" - if no clear answer, rewrite hook.
  Scroller: "Can I get the value in 3 seconds?" - if no, sharpen the hook.
  Competitor: "Could any other account post this?" - if yes, add a specific angle.
  Editor: "Would I cut any word?" - cut it.

=== BANNED WORDS & PHRASES ===
Never use in hooks, titles, or captions:
"delve", "tapestry", "underscore", "pivotal", "testament", "vibrant", "stunning",
"landscape", "interplay", "let me know", "here's the thing", "let's dive in",
"game-changer", "revolutionary", "serves as", "stands as", "boasts",
"highlighting", "symbolizing", "reflecting" (when tacked on at sentence end).
Also avoid: em dashes used more than once per brief, passive constructions,
"First... Second... Finally..." numbered body structure, ending captions with questions.

=== OUTPUT FORMAT ===
Return ONLY a JSON array of {n} objects. No prose. No code fences.
Each object must have exactly these keys:

{{
  "slug": "kebab-case-slug",
  "title": "~11-word title with a specific number",
  "hook": "first-3-seconds spoken line matching one of the 3 patterns above",
  "hook_pattern": "A|B|C",
  "language": "en|ro|...",
  "format": "talking-head|results-screenshot|stitch|text-on-screen|voiceover-broll|...",
  "target_duration_seconds": 15,
  "caption": "ready-to-post caption ending with a command, not a question",
  "rationale": "2-3 sentences: which data signal drove this + WHAT/HOW/WHY NOW/PAYOFF arc"
}}

target_duration_seconds must be an integer between 15 and 90.
Write hooks and captions in the same language as the recent winners in the data."""


def generate_insight(cfg: Config, *, scope: str = "all") -> tuple[int, str]:
    corpus = _build_corpus(cfg)
    if corpus["ranked_count"] < 3:
        raise RuntimeError(
            f"Only {corpus['ranked_count']} posts have stats. Run `viralboy sync` first, "
            "or wait until you have at least 3 posts with view counts."
        )
    prompt = INSIGHT_PROMPT + "\n\nDATA:\n```json\n" + json.dumps(corpus, indent=2) + "\n```"
    log.info("Sending %d posts for analysis", corpus["ranked_count"])
    summary = _call_llm(cfg, prompt)
    with db.connect(cfg.db_path) as conn:
        insight_id = db.insert_insight(conn, scope=scope, summary_md=summary, raw=corpus)
    return insight_id, summary


def generate_suggestions(cfg: Config, *, n: int = 3, source_insight_id: int | None = None) -> str:
    corpus = _build_corpus(cfg)
    if corpus["ranked_count"] < 3:
        raise RuntimeError("Need at least 3 posts with stats before suggestions are useful.")

    insight_md = ""
    if source_insight_id is not None:
        with db.connect(cfg.db_path) as conn:
            row = conn.execute(
                "SELECT summary_md FROM insights WHERE id=?", (source_insight_id,)
            ).fetchone()
            if row:
                insight_md = row["summary_md"] or ""

    prompt = (
        SUGGEST_PROMPT.format(n=n)
        + "\n\nDATA:\n```json\n" + json.dumps(corpus, indent=2) + "\n```"
        + (f"\n\nRECENT INSIGHT REPORT:\n{insight_md}" if insight_md else "")
    )
    raw = _call_llm(cfg, prompt).strip()
    brief_md = f"# Suggested next videos\n\n```json\n{raw}\n```\n"
    with db.connect(cfg.db_path) as conn:
        db.insert_suggestion(conn, brief_md=brief_md, source_insight_id=source_insight_id)
    return brief_md
