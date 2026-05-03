from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates

from ..config import load_config
from ..storage import db

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"

app = FastAPI(title="viralboy")
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def _cfg():
    return load_config()


@app.get("/", response_class=HTMLResponse)
def index(request: Request, platform: str | None = None):
    cfg = _cfg()
    with db.connect(cfg.db_path) as conn:
        rows = [dict(r) for r in db.latest_stats_per_post(conn)]
        insights = [dict(r) for r in db.list_insights(conn, limit=3)]
        suggestions = [dict(r) for r in db.list_suggestions(conn, limit=3)]
    if platform:
        rows = [r for r in rows if r["platform"] == platform]
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "rows": rows,
            "platform": platform,
            "insights": insights,
            "suggestions": suggestions,
            "marketing_dir": str(cfg.marketing_dir),
        },
    )


@app.get("/post/{post_id}", response_class=HTMLResponse)
def post_detail(request: Request, post_id: int):
    cfg = _cfg()
    with db.connect(cfg.db_path) as conn:
        post_row = conn.execute("SELECT * FROM posts WHERE id=?", (post_id,)).fetchone()
        if not post_row:
            raise HTTPException(status_code=404, detail="post not found")
        history = [dict(r) for r in db.stats_history_for_post(conn, post_id)]
        brief_row = None
        if post_row["brief_path"]:
            brief_row = conn.execute(
                "SELECT * FROM briefs WHERE brief_path=?", (post_row["brief_path"],)
            ).fetchone()
    brief_data = None
    if brief_row and brief_row["parsed_json"]:
        try:
            brief_data = json.loads(brief_row["parsed_json"])
        except json.JSONDecodeError:
            brief_data = None
    return templates.TemplateResponse(
        request,
        "video.html",
        {
            "post": dict(post_row),
            "history": history,
            "brief": dict(brief_row) if brief_row else None,
            "brief_data": brief_data,
        },
    )


@app.get("/api/posts")
def api_posts():
    cfg = _cfg()
    with db.connect(cfg.db_path) as conn:
        rows = [dict(r) for r in db.latest_stats_per_post(conn)]
    return JSONResponse(rows)


@app.get("/api/post/{post_id}/history")
def api_history(post_id: int):
    cfg = _cfg()
    with db.connect(cfg.db_path) as conn:
        rows = [dict(r) for r in db.stats_history_for_post(conn, post_id)]
    return JSONResponse(rows)
