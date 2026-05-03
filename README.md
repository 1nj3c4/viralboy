```
 ██╗   ██╗██╗██████╗  █████╗ ██╗     ██████╗  ██████╗ ██╗   ██╗
 ██║   ██║██║██╔══██╗██╔══██╗██║     ██╔══██╗██╔═══██╗╚██╗ ██╔╝
 ██║   ██║██║██████╔╝███████║██║     ██████╔╝██║   ██║ ╚████╔╝ 
 ╚██╗ ██╔╝██║██╔══██╗██╔══██║██║     ██╔══██╗██║   ██║  ╚██╔╝  
  ╚████╔╝ ██║██║  ██║██║  ██║███████╗██████╔╝╚██████╔╝   ██║   
   ╚═══╝  ╚═╝╚═╝  ╚═╝╚═╝  ╚═╝╚══════╝╚═════╝  ╚═════╝    ╚═╝   
```

# viralboy

You post a video. A week later you have no idea why it got 800k views and the next one got 400. viralboy fixes that.

It pulls stats from your Instagram and TikTok accounts, matches each post back to the brief you wrote before filming, and asks an AI to figure out what worked, what flopped, and what you should make next — using tested viral hook frameworks, not generic advice.

No spreadsheets. No SaaS subscriptions. Runs entirely on your machine.

---

## What it does

```
viralboy sync       → pulls your latest posts + stats from TikTok & Instagram
viralboy analyze    → AI reads your top/bottom performers, writes a "why pop / why flop" report
viralboy suggest    → AI proposes N new video briefs grounded in what's actually working
viralboy dashboard  → opens a web UI at localhost:8765
```

Every AI-generated brief uses a proven hook architecture (prediction/stakes, tribal split, or before/after compression), gets stress-tested against four adversarial personas, and is scrubbed for AI writing tells before you see it. You get something you can actually post.

---

## One-prompt setup (Claude Code / OpenCode)

If you use [Claude Code](https://claude.ai/code) or [OpenCode](https://opencode.ai), paste this into the prompt and it will install and configure everything interactively:

```
Set up viralboy from the current directory. Do the following steps in order:

1. Install it: run `pipx install -e .` (fall back to `pip install -e .` if pipx is not available)
2. Run `viralboy setup` to initialize the config directory and database
3. Run `viralboy status` and show me the output
4. Ask me which platforms I want to connect (TikTok, Instagram, or both)
5. For each platform, ask whether I prefer:
   a) Cookie-based login — easiest, no API approval needed, just a browser session
   b) Official API tokens — more detailed stats (watch time, completion rate), but requires applying for developer access
6. For cookie login: run `viralboy install-browser` then `viralboy login`
7. For API tokens: tell me exactly which tokens I need and where to put them
8. Ask which AI provider I want:
   - Gemini (free tier) — get a key at https://aistudio.google.com/apikey
   - Anthropic / Claude (paid) — get a key at https://console.anthropic.com
   Add the key to ~/.config/viralboy/.env
9. Run `viralboy sync` and show me the results
10. Run `viralboy posts` so I can see my data
11. Run `viralboy analyze` to generate my first AI insight report
12. Start the dashboard with `viralboy dashboard` and confirm the URL

If any step fails, diagnose and fix it before continuing.
```

The AI will walk you through the whole thing, ask clarifying questions, and handle any errors.

---

## Manual setup

### Requirements

- Python 3.11+
- [`pipx`](https://pipx.pypa.io) (recommended) or pip

### Install

```bash
git clone https://github.com/yourname/viralboy
cd viralboy
pipx install -e .
viralboy --help
```

### First run

```bash
viralboy setup
```

Creates `~/.config/viralboy/.env` (your tokens go here) and the database at `~/.local/share/viralboy/viralboy.sqlite`. Nothing leaves your machine.

---

## Connecting your accounts

Two paths per platform. The cookie method requires zero API applications.

### Path A — Cookie login (no approval required)

viralboy can read stats directly from your existing browser session.

```bash
viralboy install-browser   # one-time: downloads a headless Chromium (~150 MB)
viralboy login             # reads your browser cookies, saves them locally
viralboy sync              # pulls your posts
```

You get views, likes, comments, and shares. Watch time and completion rate require Path B.

### Path B — Official API tokens

#### Instagram (Meta Graph API)

You need an Instagram Business or Creator account linked to a Facebook Page.

1. Go to [developers.facebook.com](https://developers.facebook.com), create a **Business** app
2. Add the **Instagram Graph API** product
3. In the Graph API Explorer, generate a token with these scopes:
   `instagram_basic, instagram_manage_insights, pages_show_list, pages_read_engagement`
4. Exchange it for a long-lived token (60 days) — see Meta's [Long-Lived Access Tokens](https://developers.facebook.com/docs/facebook-login/guides/access-tokens/get-long-lived/) docs
5. Get your IG Business Account ID:
   ```
   GET /me/accounts?access_token=...
   GET /{page_id}?fields=instagram_business_account&access_token=...
   ```
6. Add to `~/.config/viralboy/.env`:
   ```
   IG_ACCESS_TOKEN=EAAB...
   IG_BUSINESS_ACCOUNT_ID=17841400000000000
   ```

#### TikTok (Display API)

1. Go to [developers.tiktok.com](https://developers.tiktok.com), register an app
2. Request scopes: `user.info.basic, video.list`
3. Complete the OAuth flow once to get your access token
4. Add to `~/.config/viralboy/.env`:
   ```
   TIKTOK_ACCESS_TOKEN=act....
   TIKTOK_CLIENT_KEY=aw...
   TIKTOK_CLIENT_SECRET=...
   ```

> The Display API gives view/like/comment/share counts. Watch time and completion rate require the Business API — those fields stay `NULL` until you have one.

### AI provider (pick one)

| Provider | Cost | Link |
|----------|------|------|
| Gemini | Free tier available | [aistudio.google.com/apikey](https://aistudio.google.com/apikey) |
| Anthropic (Claude) | Paid | [console.anthropic.com](https://console.anthropic.com) |

```
# ~/.config/viralboy/.env
GEMINI_API_KEY=AIza...
# or
ANTHROPIC_API_KEY=sk-ant-...
```

If both keys are present, Gemini is used by default. Override with `LLM_PROVIDER=anthropic`.

---

## Daily workflow

```bash
viralboy sync           # pull latest stats — idempotent, safe to run repeatedly
viralboy posts          # table of your posts sorted by views
viralboy analyze        # AI report: what's working and why
viralboy suggest -n 5   # AI generates 5 new video briefs
viralboy dashboard      # web UI at http://127.0.0.1:8765
```

Automate with cron:

```cron
0 */6 * * *  viralboy sync >> ~/.local/share/viralboy/sync.log 2>&1
```

### Importing a TikTok CSV export

If you have downloaded analytics from TikTok Studio manually:

```bash
viralboy import-tiktok-csv path/to/export.csv
```

Handles all TikTok CSV export formats and normalizes messy values like `1.2M` automatically.

---

## How brief matching works

viralboy assumes your content pipeline looks like this:

```
~/projects/merketing/
  plans/
    your-video-slug.json    ← the brief you wrote before filming
  out/
    your-video-slug.mp4     ← the rendered video
```

When a post goes live on TikTok or Instagram, viralboy searches the caption and permalink for the slug. If found, the post gets linked to the brief so the dashboard can show you "what you planned" vs "what actually performed."

Override the directory:

```bash
VIRALBOY_MARKETING_DIR=/your/path viralboy scan
```

---

## Storage

| What | Where |
|------|-------|
| Config + tokens | `~/.config/viralboy/.env` |
| Database | `~/.local/share/viralboy/viralboy.sqlite` |
| Browser cookies | `~/.config/viralboy/*.cookies` |

Nothing is stored inside the project directory — none of this will end up in git.

To wipe everything: `rm -rf ~/.local/share/viralboy ~/.config/viralboy`

---

## Project layout

```
viralboy/
  cli.py                     # all commands (typer)
  config.py                  # loads .env from multiple locations
  connectors/
    instagram.py             # Meta Graph API
    instagram_unofficial.py  # cookie-based via instaloader
    tiktok.py                # TikTok Display API
    tiktok_unofficial.py     # Playwright scraper of TikTok Studio
    tiktok_csv.py            # CSV import with fuzzy column matching
  scanner/local.py           # matches local briefs to posted videos
  storage/db.py              # SQLite schema + helpers
  analyzer/insights.py       # AI analysis engine — prompts + LLM dispatch
  dashboard/
    app.py                   # FastAPI
    templates/               # Jinja2 HTML (index, video detail)
```

---

## Contributing

The most useful things to improve:

- **Watch time via TikTok Studio** — the Playwright connector gets play counts from the list endpoint; drilling into each video's analytics page would unlock watch time and completion rate without needing the Business API
- **Instagram completion rate** — same idea via Creator Studio

```bash
pip install -e ".[dev]"
pytest
```

---

MIT licensed.
