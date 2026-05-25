# MoneyPrinter — Viral Shorts Video Generator

## Architecture & Design Document v2.0

---

## Overview

A web app that generates viral short-form videos from three content sources:

1. **Reddit Stories** (NEW) — Scrape engaging subreddits, filter, score by virality, AI-rewrite for TTS, then render
2. **AI-Generated Stories** — Generate short viral stories via OpenAI-compatible API
3. **Manual Input** — Paste your own script

All sources flow through the same render pipeline: TTS → video → subtitles → composite → MP4.

---

## Tech Stack

| Layer | Technology | Rationale |
|-------|-----------|-----------|
| Backend | FastAPI (Python 3.11+) | Async, WebSocket support, easy static file serving |
| Real-time Logs | WebSocket | Stream render progress to the frontend live |
| TTS | `edge-tts` | Free, TikTok-viral neural voices, word-boundary timestamps |
| AI Story/Rewrite | `openai` Python SDK | Configurable base_url for DeepSeek/local/any OpenAI-compatible |
| Video Cutting | `moviepy` + FFmpeg | Random segment extraction, duration matching |
| Subtitle Animation | ASS (Advanced SubStation Alpha) | Karaoke effects, fade-in, brainrot pop, GPU-accelerated burn via libass |
| Final Composition | FFmpeg subprocess | Burn ASS subs + merge audio + encode MP4 |
| Reddit Scraping | `httpx` | Public JSON API (no auth required), zero setup |
| Dedup Database | `aiosqlite` | Async SQLite for persistent duplicate tracking |
| Frontend | Vanilla HTML/CSS/JS (served by FastAPI) | Zero build step, modern CSS animations, WebSocket client |
| Config | YAML (`config.yaml`) | Human-readable, easy to edit |

---

## Project Structure

```
MoneyPrinter/
├── app/
│   ├── __init__.py
│   ├── main.py                  # FastAPI app, WebSocket, routes (3 content sources)
│   ├── config.py                # Load/save config.yaml
│   ├── models.py                # Pydantic request/response schemas
│   ├── modules/
│   │   ├── __init__.py
│   │   ├── tts.py               # Edge TTS wrapper (audio + word timestamps)
│   │   ├── story.py             # AI story generator (existing, backward compat)
│   │   ├── video.py             # Video cutting from parkour source
│   │   ├── subtitles.py         # ASS subtitle generator (brainrot/karaoke)
│   │   ├── renderer.py          # Pipeline orchestrator (2 entry points)
│   │   ├── reddit_scraper.py    # (NEW) httpx-based Reddit JSON API scraper
│   │   ├── database.py          # (NEW) SQLite dedup database
│   │   ├── virality.py          # (NEW) Heuristic virality scoring 1-100
│   │   ├── rewrite.py           # (NEW) AI rewrite for TTS-friendly narration
│   │   └── text_normalizer.py   # (NEW) Abbreviation expander for TTS
│   └── static/
│       ├── index.html           # Main SPA frontend (3 tabs: Reddit/AI/Manual)
│       ├── css/
│       │   └── style.css        # Dark theme + Reddit story cards
│       └── js/
│           └── app.js            # WebSocket logs, API calls, Reddit UI logic
├── output/                       # Generated videos land here
├── assets/
│   └── minecraft_parkour.mp4     # User's source video
├── moneyprinter.db               # SQLite dedup database (auto-created)
├── config.yaml                   # User-editable configuration
├── requirements.txt
└── run.py                        # Entry point: uvicorn launcher
```

---

## Data Flow — Reddit Pipeline (NEW)

```mermaid
flowchart TD
    A[User selects subreddits + sort mode] --> B[Frontend: POST /api/scrape-reddit]
    B --> C[reddit_scraper.py: Fetch from Reddit JSON API]
    C --> D[text_normalizer.py: Expand abbreviations]
    D --> E[Filtering: Reject deleted/NSFW/short/low-upvote]
    E --> F[virality.py: Score 1-100 by emotional keywords]
    F --> G[database.py: Check SQLite for duplicates]
    G --> H[Return scored list to frontend]
    H --> I[User sees ranked story cards]
    I --> J[User clicks 'Render This' or 'Auto-Render Best']
    J --> K[POST /api/rewrite-and-render]
    K --> L[rewrite.py: AI rewrites for TTS narration]
    L --> M[Existing TTS → Video → Subtitles → Composite pipeline]
    M --> N[database.py: Mark as processed]
    N --> O[Downloadable MP4]
```

---

## Render Pipeline (Detailed)

### Reddit Path (`render_from_reddit()`)

| Step | Module | Input | Output |
|------|--------|-------|--------|
| 0. Rewrite | `rewrite.py` | Reddit title + body | TTS-optimized script |
| 1. TTS | `tts.py` | Rewritten text + voice | `tts_audio.mp3` + `tts_words.json` |
| 2. Video | `video.py` | Audio duration | Random parkour clip `clip.mp4` |
| 3. Subtitles | `subtitles.py` | Word timestamps | `subs.ass` (brainrot/karaoke) |
| 4. Composite | FFmpeg | clip + audio + subs | `final_{timestamp}.mp4` |
| 5. Dedup | `database.py` | Post URL + hash | INSERT into `processed_posts` |

### Manual/AI Path (`render_video()`) — Backward Compatible

Same as above but skips Step 0 (Rewrite) and Step 5 (Dedup).

---

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/api/scrape-reddit` | Scrape subreddits, filter, score. Body: `{subreddits, sort_mode, limit}` |
| `GET` | `/api/reddit-posts` | Get cached posts from last scrape with virality scores |
| `POST` | `/api/rewrite` | Rewrite a Reddit post (dry-run, no render). Body: `{post_id, title, body, ...}` |
| `POST` | `/api/rewrite-and-render` | Full Reddit pipeline: rewrite → render. Body: `{post_id, title, body, url, ...}` |
| `POST` | `/api/generate-story` | Generate story via AI. Body: `{genre, word_count}` |
| `GET` | `/api/voices` | List available Edge TTS voices |
| `POST` | `/api/render` | Start render pipeline. Body: `{text, voice, ...}` |
| `GET` | `/api/config` | Get current config |
| `POST` | `/api/config` | Update config |
| `GET` | `/api/db-stats` | Get dedup database statistics |
| `WS` | `/ws/logs` | Real-time log streaming |

---

## SQLite Schema

```sql
CREATE TABLE IF NOT EXISTS processed_posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reddit_post_id TEXT NOT NULL,
    reddit_url TEXT NOT NULL UNIQUE,
    title TEXT,
    subreddit TEXT,
    processed_at TIMESTAMP NOT NULL,
    status TEXT NOT NULL DEFAULT 'completed',
    rewrite_hash TEXT
);

CREATE INDEX IF NOT EXISTS idx_reddit_post_id ON processed_posts(reddit_post_id);
CREATE INDEX IF NOT EXISTS idx_reddit_url ON processed_posts(reddit_url);
```

`reddit_url` is the unique constraint — prevents any duplicate processing across runs.

---

## Virality Scoring Algorithm

Heuristic score (1–100) based on keyword matching across 8 emotional categories:

| Category | Weight | Example Keywords |
|----------|--------|-----------------|
| Betrayal | 15 | cheated, betrayed, backstabbed, affair |
| Cheating | 15 | infidelity, caught him/her, dating app, Tinder |
| Revenge | 12 | revenge, karma, payback, got even, justice |
| Money Conflict | 10 | money, inheritance, debt, stole, thousands |
| Family Drama | 12 | mom, dad, in-law, disowned, kicked out |
| Emotional Intensity | 10 | screaming, crying, furious, devastated, therapy |
| Shocking Reveal | 13 | turns out, found out, secret, plot twist |
| Moral Dilemma | 13 | AITA, should I, wrong, guilty, conflicted |

**Formula:**
```
raw = sum(weight × log₂(matches + 1)) for each category
    + upvote_bonus (max +10, based on log₂(upvotes))
    + comment_bonus (max +8, based on log₂(comments))
    + length_modifier (-5 to +3 based on body char count)
final = clamp(raw, 1, 100)
```

---

## Text Normalizer

Expands common Reddit/internet abbreviations for proper TTS pronunciation. Configurable in `config.yaml`.

| Abbreviation | Expansion |
|-------------|-----------|
| WTF | What the Fuck |
| BTW | by the way |
| AITA | Am I the Asshole |
| SO | significant other |
| MIL/FIL/SIL/BIL | mother/father/sister/brother in law |
| TLDR | too long, didn't read |
| OP | original poster |

Runs on all scraped posts **before** filtering and rewrite.

---

## Config Schema (New Sections)

```yaml
reddit:
  subreddits: [...]        # 8 configured subreddits
  default_sort: "top_week" # hot, top_day, top_week, rising
  default_limit: 25
  request_delay: 2.0       # Rate limiting between subreddits

filtering:
  min_upvotes: 100
  min_comments: 10
  min_body_length: 200
  max_body_length: 8000
  allow_nsfw: false

virality:
  keyword_weights: {...}   # Category weights for scoring

rewrite:
  prompt_template: |...    # AI prompt for TTS adaptation
  max_tokens: 10000
  temperature: 1.0

text_normalizer:
  replacements: {...}      # Abbreviation → expansion map
```

---

## Frontend Design

**Three tabs**: Reddit Stories (default) | AI Generate | Manual Input

### Reddit Tab
- Subreddit checkboxes (8 options, 3 pre-checked)
- Sort mode dropdown (top/week, top/day, hot, rising)
- Posts-per-subreddit limit
- "🔍 Fetch Stories" button → scrapes, filters, scores, displays
- **Story Cards** (scrollable):
  - Color-coded virality badge (green 70+, yellow 40-69, red <40)
  - Subreddit label, upvotes, comments, relative time
  - Title + body preview (truncated)
  - "🎬 Render This" button per card
- "⚡ Auto-Render Best" button (picks highest virality)

### AI Tab (existing, backward compat)
- Genre dropdown + word count → "✨ Generate Story"
- Generated text appears in shared textarea

### Manual Tab (existing)
- Free-text textarea for pasting scripts

---

## Edge Cases & Error Handling

| Scenario | Handling |
|----------|----------|
| Reddit API rate limited | 2s delay between subreddits, configurable |
| Reddit returns empty | Graceful "no posts found" message in UI |
| All posts filtered out | Warning status: "No stories matched criteria" |
| Post already processed | Skipped via SQLite UNIQUE constraint on reddit_url |
| AI rewrite fails | Marked as `failed_rewrite` in DB, error in log |
| TTS fails mid-pipeline | Marked as `failed_tts` in DB, error propagated |
| FFmpeg compositing fails | Marked as `failed_composite` in DB |
| Parkour video missing | Clear error in log, caught at render time |
| AI API unreachable | Timeout after 120s, specific error message |
| Empty body / [deleted] | Filtered out during scraping |
| NSFW post | Filtered out unless `allow_nsfw: true` in config |
| Too long/short posts | Filtered by body length thresholds |

---

## Mermaid: Reddit Pipeline Sequence

```mermaid
sequenceDiagram
    actor User
    participant Frontend
    participant FastAPI
    participant Scraper as Reddit Scraper
    participant Normalizer as Text Normalizer
    participant DB as SQLite Dedup
    participant Virality as Virality Scorer
    participant Rewrite as AI Rewrite
    participant TTS as TTS Module
    participant Video as Video Module
    participant Subs as Subtitle Module
    participant FFmpeg

    User->>Frontend: Selects subreddits, clicks "Fetch Stories"
    Frontend->>FastAPI: POST /api/scrape-reddit
    FastAPI->>Scraper: scrape_subreddits()
    Scraper->>Scraper: httpx GET reddit.com/r/{sub}/{sort}.json
    Scraper->>Normalizer: Expand abbreviations
    Scraper->>Scraper: Filter (deleted, NSFW, length, upvotes)
    Scraper->>DB: Check is_processed(url) for each post
    DB-->>Scraper: Skip duplicates
    Scraper-->>FastAPI: List of RedditPost objects
    FastAPI->>Virality: batch_score(posts)
    Virality-->>FastAPI: Scored & sorted list
    FastAPI-->>Frontend: ScrapeResponse with ranked posts
    Frontend->>User: Shows story cards with virality badges

    User->>Frontend: Clicks "Render This" or "Auto-Render Best"
    Frontend->>FastAPI: POST /api/rewrite-and-render {post data}
    FastAPI->>Rewrite: Rewrite for TTS narration
    Rewrite->>Rewrite: OpenAI-compatible API call
    Rewrite-->>FastAPI: Rewritten script
    FastAPI->>Frontend: WS: "Rewrite complete"

    FastAPI->>TTS: Generate speech from rewritten text
    TTS->>TTS: edge-tts: audio + word timestamps
    TTS-->>FastAPI: audio.mp3 + words.json
    FastAPI->>Frontend: WS: "TTS complete"

    FastAPI->>Video: Cut random parkour clip
    Video-->>FastAPI: clip.mp4
    FastAPI->>Frontend: WS: "Video clip ready"

    FastAPI->>Subs: Generate animated subtitles
    Subs-->>FastAPI: subs.ass
    FastAPI->>Frontend: WS: "Subtitles generated"

    FastAPI->>FFmpeg: Composite final video
    FFmpeg-->>FastAPI: final.mp4
    FastAPI->>DB: mark_processed(url, hash)
    FastAPI->>Frontend: WS: "Done! Download ready"
    Frontend->>User: Download link appears
```
