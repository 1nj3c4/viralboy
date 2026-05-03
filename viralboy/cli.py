from __future__ import annotations

import logging
import shutil
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from . import __version__
from . import cookies as cookies_mod
from .analyzer import insights as analyzer
from .config import load_config
from .connectors import instagram as ig
from .connectors import instagram_unofficial as ig_un
from .connectors import tiktok as tt
from .connectors import tiktok_csv as tt_csv
from .connectors import tiktok_unofficial as tt_un
from .scanner.local import match_post_to_brief, scan_marketing_dir
from .storage import db

app = typer.Typer(
    name="viralboy",
    help="Pull, store, and analyze Instagram + TikTok stats for your marketing videos.",
    no_args_is_help=True,
    add_completion=False,
)
console = Console()


def _setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


@app.callback()
def _root(verbose: bool = typer.Option(False, "--verbose", "-v", help="Verbose logging")) -> None:
    _setup_logging(verbose)


@app.command()
def version() -> None:
    """Print viralboy version."""
    console.print(f"viralboy {__version__}")


def _has_cookies(cfg, platform: str) -> bool:
    return cookies_mod.cookie_file(cfg, platform).exists()


def _print_status(cfg) -> None:
    t = Table(title="viralboy status", show_header=False)
    ig_state = "[green]API token[/]" if cfg.has_instagram() else (
        "[cyan]cookies[/]" if _has_cookies(cfg, "instagram") else "[red]none[/]"
    )
    tt_state = "[green]API token[/]" if cfg.has_tiktok() else (
        "[cyan]cookies[/]" if _has_cookies(cfg, "tiktok") else "[red]none[/]"
    )
    t.add_row("Instagram", ig_state)
    t.add_row("TikTok", tt_state + (
        f"  (handle: @{cfg.tiktok_username})" if cfg.tiktok_username else "  [yellow](set TIKTOK_USERNAME)[/]"
    ))
    provider = cfg.effective_llm_provider()
    if provider == "gemini":
        llm_label = "[green]gemini[/]"
    elif provider == "anthropic":
        llm_label = "[green]anthropic[/]"
    else:
        llm_label = "[yellow]optional, missing (set GEMINI_API_KEY or ANTHROPIC_API_KEY)[/]"
    t.add_row("LLM", llm_label)
    md_label = str(cfg.marketing_dir) + ("" if cfg.marketing_dir.exists() else "  [red](missing)[/]")
    t.add_row("Marketing dir", md_label)
    t.add_row("DB", str(cfg.db_path))
    console.print(t)


@app.command()
def setup() -> None:
    """First-run setup: create ~/.config/viralboy/.env and init the SQLite DB."""
    cfg = load_config()
    target = cfg.config_dir / ".env"
    if target.exists():
        console.print(f"[yellow]Already exists:[/] {target}")
    else:
        candidates = [
            Path(__file__).resolve().parent.parent / ".env.example",
            Path.cwd() / ".env.example",
        ]
        src = next((c for c in candidates if c.exists()), None)
        if src:
            shutil.copy(src, target)
            console.print(f"[green]Created[/] {target} (edit it with your API tokens)")
        else:
            target.write_text(
                "IG_ACCESS_TOKEN=\nIG_BUSINESS_ACCOUNT_ID=\nTIKTOK_ACCESS_TOKEN=\n"
                "ANTHROPIC_API_KEY=\nVIRALBOY_MARKETING_DIR=\n",
                encoding="utf-8",
            )
            console.print(f"[green]Created stub[/] {target}")
    db.init_db(cfg.db_path)
    console.print(f"[green]DB ready:[/] {cfg.db_path}")
    console.print(f"[cyan]Marketing dir:[/] {cfg.marketing_dir}")
    _print_status(cfg)


@app.command()
def status() -> None:
    """Show config status (which tokens are loaded, paths)."""
    cfg = load_config()
    _print_status(cfg)


@app.command("install-browser")
def install_browser() -> None:
    """One-time download of Chromium for the Playwright-based TikTok scraper (~150MB)."""
    import subprocess
    import sys
    console.print("[cyan]Downloading Chromium for Playwright (one-time, ~150MB)...[/]")
    proc = subprocess.run(
        [sys.executable, "-m", "playwright", "install", "chromium"],
        check=False,
    )
    if proc.returncode == 0:
        console.print("[green]Chromium installed.[/]")
    else:
        console.print(f"[red]playwright install failed (exit {proc.returncode})[/]")
        raise typer.Exit(code=proc.returncode)


@app.command()
def login(
    browser: str = typer.Option("chrome", help=f"Browser to read cookies from: {', '.join(cookies_mod.list_supported_browsers())}"),
    platform: str = typer.Option("both", help="instagram | tiktok | both"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Extract & verify but don't save"),
) -> None:
    """Import IG/TikTok session cookies from your browser (no API approval needed)."""
    cfg = load_config()
    targets = ["instagram", "tiktok"] if platform == "both" else [platform]
    for plat in targets:
        try:
            jar = cookies_mod.extract(browser, plat)
        except Exception as e:
            console.print(f"[red]Could not read {plat} cookies from {browser}: {e}[/]")
            continue
        ok, missing = cookies_mod.health(jar, plat)
        if not ok:
            console.print(f"[yellow]{plat}: cookies found but missing {missing}. Log into {plat}.com in {browser} first.[/]")
            continue
        if dry_run:
            console.print(f"[green]{plat}: {sum(1 for _ in jar)} cookies (dry-run, not saved).[/]")
            continue
        path = cookies_mod.cookie_file(cfg, plat)
        cookies_mod.save(jar, path)
        console.print(f"[green]{plat}: saved {sum(1 for _ in jar)} cookies -> {path}[/]")
        if plat == "instagram":
            who = ig_un.whoami(cfg)
            console.print(f"  IG session: [green]@{who}[/]" if who else "  IG session: [red]not logged in[/]")
        elif plat == "tiktok":
            who = tt_un.whoami(cfg)
            if who:
                console.print(f"  TikTok session: [green]@{who}[/]")
            elif not cfg.tiktok_username:
                console.print("  [yellow]TikTok session not verified - set TIKTOK_USERNAME in .env first.[/]")
            else:
                console.print("  TikTok session: [red]could not verify[/]")


@app.command()
def sync(
    pages: int = typer.Option(5, help="Max pages of media to fetch per platform"),
    instagram_only: bool = typer.Option(False, "--instagram-only"),
    tiktok_only: bool = typer.Option(False, "--tiktok-only"),
) -> None:
    """Pull latest posts and stats snapshots from Instagram and TikTok."""
    cfg = load_config()
    db.init_db(cfg.db_path)

    fetched = []
    if not tiktok_only:
        if cfg.has_instagram():
            console.print("[cyan]Syncing Instagram (official API)...[/]")
            fetched += ig.fetch_all(cfg, page_limit=pages)
        elif _has_cookies(cfg, "instagram"):
            console.print("[cyan]Syncing Instagram (cookie session)...[/]")
            try:
                fetched += ig_un.fetch_all(cfg)
            except Exception as e:
                console.print(f"[red]IG cookie sync failed: {e}[/]")
        else:
            console.print("[yellow]Skipping Instagram (no token, no cookies). Run `viralboy login`.[/]")

    if not instagram_only:
        if cfg.has_tiktok():
            console.print("[cyan]Syncing TikTok (official API)...[/]")
            fetched += tt.fetch_all(cfg, page_limit=pages)
        elif _has_cookies(cfg, "tiktok"):
            console.print("[cyan]Syncing TikTok (cookie session)...[/]")
            try:
                fetched += tt_un.fetch_all(cfg)
            except Exception as e:
                console.print(f"[red]TikTok cookie sync failed: {e}[/]")
        else:
            console.print("[yellow]Skipping TikTok (no token, no cookies). Run `viralboy login`.[/]")

    if not fetched:
        console.print("[red]Nothing fetched.[/] Run `viralboy login --browser chrome` after logging into IG/TikTok in your browser.")
        raise typer.Exit(code=1)

    briefs = scan_marketing_dir(cfg.marketing_dir)
    with db.connect(cfg.db_path) as conn:
        for b in briefs:
            db.upsert_brief(
                conn,
                brief_path=str(b.path),
                slug=b.slug,
                title=b.title,
                hook=b.hook,
                language=b.language,
                parsed=b.parsed,
                mtime=b.mtime_iso,
            )
        for fp in fetched:
            post_id = db.upsert_post(
                conn,
                platform=fp.platform,
                platform_post_id=fp.platform_post_id,
                permalink=fp.permalink,
                caption=fp.caption,
                media_type=fp.media_type,
                posted_at=fp.posted_at,
                thumbnail_url=fp.thumbnail_url,
                duration_seconds=fp.duration_seconds,
            )
            db.insert_snapshot(conn, post_id=post_id, stats=fp.stats, raw=fp.raw)
            match = match_post_to_brief(caption=fp.caption, permalink=fp.permalink, briefs=briefs)
            if match:
                db.attach_brief_to_post(
                    conn,
                    post_id=post_id,
                    brief_path=str(match.path),
                    local_video_path=str(match.video_path) if match.video_path else None,
                )

    console.print(f"[green]Synced {len(fetched)} posts, scanned {len(briefs)} briefs.[/]")


@app.command("import-tiktok-csv")
def import_tiktok_csv(
    file: Path = typer.Argument(..., exists=True, readable=True, help="CSV exported from tiktok.com/tiktokstudio/analytics"),
) -> None:
    """Import a TikTok analytics CSV (the auto-scraper is blocked by TikTok's anti-bot)."""
    cfg = load_config()
    db.init_db(cfg.db_path)
    fetched = tt_csv.import_csv(file, username=cfg.tiktok_username or None)
    if not fetched:
        console.print("[red]No rows parsed.[/] Make sure this is the TikTok Studio analytics CSV (overview > export).")
        raise typer.Exit(code=1)

    briefs = scan_marketing_dir(cfg.marketing_dir)
    with db.connect(cfg.db_path) as conn:
        for b in briefs:
            db.upsert_brief(
                conn, brief_path=str(b.path), slug=b.slug, title=b.title,
                hook=b.hook, language=b.language, parsed=b.parsed, mtime=b.mtime_iso,
            )
        for fp in fetched:
            post_id = db.upsert_post(
                conn, platform=fp.platform, platform_post_id=fp.platform_post_id,
                permalink=fp.permalink, caption=fp.caption, media_type=fp.media_type,
                posted_at=fp.posted_at, thumbnail_url=fp.thumbnail_url,
                duration_seconds=fp.duration_seconds,
            )
            db.insert_snapshot(conn, post_id=post_id, stats=fp.stats, raw=fp.raw)
            match = match_post_to_brief(caption=fp.caption, permalink=fp.permalink, briefs=briefs)
            if match:
                db.attach_brief_to_post(
                    conn, post_id=post_id, brief_path=str(match.path),
                    local_video_path=str(match.video_path) if match.video_path else None,
                )
    console.print(f"[green]Imported {len(fetched)} TikTok posts from {file.name}.[/]")


@app.command()
def scan() -> None:
    """Scan ~/projects/merketing for briefs and rendered videos (no API calls)."""
    cfg = load_config()
    db.init_db(cfg.db_path)
    briefs = scan_marketing_dir(cfg.marketing_dir)
    with db.connect(cfg.db_path) as conn:
        for b in briefs:
            db.upsert_brief(
                conn,
                brief_path=str(b.path),
                slug=b.slug,
                title=b.title,
                hook=b.hook,
                language=b.language,
                parsed=b.parsed,
                mtime=b.mtime_iso,
            )
    paired = sum(1 for b in briefs if b.video_path)
    console.print(f"[green]Found {len(briefs)} briefs, {paired} paired with rendered videos.[/]")


@app.command()
def posts(platform: str | None = typer.Option(None, help="instagram | tiktok")) -> None:
    """List the latest posts and their most recent stats."""
    cfg = load_config()
    db.init_db(cfg.db_path)
    with db.connect(cfg.db_path) as conn:
        rows = db.latest_stats_per_post(conn)
    if platform:
        rows = [r for r in rows if r["platform"] == platform]
    if not rows:
        console.print("[yellow]No posts yet. Run `viralboy sync`.[/]")
        return
    t = Table(title="Posts (sorted by views desc)")
    for col in ("platform", "posted_at", "views", "likes", "comments", "shares", "brief"):
        t.add_column(col)
    for r in rows[:50]:
        brief = Path(r["brief_path"]).stem if r["brief_path"] else "-"
        t.add_row(
            r["platform"],
            r["posted_at"] or "-",
            str(r["views"] or "-"),
            str(r["likes"] or "-"),
            str(r["comments"] or "-"),
            str(r["shares"] or "-"),
            brief,
        )
    console.print(t)


@app.command()
def analyze() -> None:
    """Ask Claude why videos popped or flopped, save the report."""
    cfg = load_config()
    db.init_db(cfg.db_path)
    insight_id, summary = analyzer.generate_insight(cfg)
    console.print(f"[green]Saved insight #{insight_id}[/]\n")
    console.print(summary)


@app.command()
def suggest(
    n: int = typer.Option(3, help="How many briefs to generate"),
    insight_id: int | None = typer.Option(None, help="Ground in a specific insight id"),
) -> None:
    """Have Claude propose the next batch of video briefs based on what's working."""
    cfg = load_config()
    db.init_db(cfg.db_path)
    out = analyzer.generate_suggestions(cfg, n=n, source_insight_id=insight_id)
    console.print(out)


@app.command()
def dashboard(
    host: str = typer.Option("127.0.0.1"),
    port: int = typer.Option(8765),
    reload: bool = typer.Option(False, "--reload"),
) -> None:
    """Launch the local web dashboard at http://127.0.0.1:8765"""
    import uvicorn
    cfg = load_config()
    db.init_db(cfg.db_path)
    console.print(f"[green]Dashboard:[/] http://{host}:{port}")
    uvicorn.run("viralboy.dashboard.app:app", host=host, port=port, reload=reload)


if __name__ == "__main__":
    app()
