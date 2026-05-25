<p align="center">
  <img src="https://img.shields.io/badge/version-3.0.0-blue?style=for-the-badge" alt="Version 3.0.0">
  <img src="https://img.shields.io/badge/python-3.11+-green?style=for-the-badge&logo=python" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/license-Source%20Available-yellow?style=for-the-badge" alt="License: Source Available">
</p>

<h1 align="center">💰 MoneyPrinter</h1>

<p align="center">
  <b>Automated short-form video factory.</b><br>
  Scrape Reddit → AI rewrite → TTS narration → brainrot subtitles → vertical video.<br>
  <em>Generate viral-ready TikTok/YouTube Shorts content on autopilot.</em>
</p>

---

## 🎬 What It Does

| Stage | Description |
|-------|-------------|
| 🔍 **Scrape** | Pulls top posts from Reddit (AITA, relationship_advice, prorevenge, etc.) |
| 🎯 **Score** | Keyword-based virality heuristic — ranks posts by engagement potential |
| ✍️ **Rewrite** | AI rewrites Reddit posts into tight, fast-paced narration scripts |
| 🗣️ **TTS** | Edge TTS (Microsoft Neural voices) — natural-sounding narration |
| 🎨 **Subtitles** | `brainrot` style: 1-2 words at a time, pop animation, no fade (TikTok ADHD style) |
| 🎥 **Render** | Burn subtitles onto Minecraft parkour gameplay — vertical 1080×1920 |
| ☁️ **SaaS** | Multi-user with Stripe subscriptions, email verification, and tiered quotas |

---

## 🚀 Quick Start

### Windows
Double-click [`setup.bat`](setup.bat) — it handles everything.

### Manual
```bash
# 1. Clone & configure
copy config\.env.example .env             # Edit .env with your secrets
copy config\config.example.yaml config.yaml  # Edit config.yaml with your AI key

# 2. Install
pip install -r requirements.txt

# 3. Migrate database
python -m alembic upgrade head

# 4. Run
python run.py
```

Open **http://localhost:8000** in your browser.

---

## 🏗️ Architecture

```
MoneyPrinter/
├── app/
│   ├── main.py              # FastAPI server + WebSocket log streaming
│   ├── config.py            # DB-backed per-user config system
│   ├── models.py            # Pydantic request/response schemas
│   ├── modules/
│   │   ├── reddit_scraper.py    # Public/authenticated Reddit scraping
│   │   ├── virality.py          # Keyword-based engagement scoring
│   │   ├── rewrite.py           # AI story rewriting pipeline
│   │   ├── text_normalizer.py   # Abbreviation expansion for TTS
│   │   ├── tts.py               # Edge TTS + word-level timing
│   │   ├── subtitles.py         # ASS subtitle generation (brainrot/karaoke)
│   │   ├── video.py             # FFmpeg rendering with NVENC acceleration
│   │   ├── renderer.py          # Orchestrates full render pipeline
│   │   ├── story.py             # AI story generation
│   │   ├── database.py          # SQLite stats (legacy)
│   │   └── local_ai.py          # Ollama integration for free tier
│   ├── auth/                # JWT authentication + email verification
│   ├── billing/             # Stripe subscriptions + quota management
│   ├── db/                  # SQLAlchemy models + session management
│   └── static/              # SPA frontend (HTML + vanilla JS + CSS)
├── alembic/                 # Database migrations
├── assets/                  # Background video (Minecraft parkour)
├── config/
│   ├── .env.example         # Environment variables template
│   └── config.example.yaml  # Config template (copy to config.yaml)
├── docker/
│   ├── Dockerfile
│   └── docker-compose.yml   # 3-container stack: app + PostgreSQL + Ollama
└── requirements.txt
```

---

## ⚙️ Configuration

Copy [`config/config.example.yaml`](config/config.example.yaml) → `config.yaml` and edit:

| Section | What to set |
|---------|-------------|
| `ai.api_key` | Your DeepSeek (or OpenAI-compatible) API key |
| `video.encoder` | `h264_nvenc` (GPU) or `libx264` (CPU) |
| `reddit.subreddits` | Which subreddits to scrape |
| `subtitles.style` | `brainrot` (TikTok pop style) or `karaoke` |

Copy [`config/.env.example`](config/.env.example) → `.env` for:
- `JWT_SECRET` (required)
- Stripe keys (optional — for subscriptions)
- SMTP credentials (optional — for email verification)
- Ollama config (optional — for free-tier local AI)

**Both `config.yaml` and `.env` are gitignored** — your secrets stay local.

---

## 🐳 Docker

```bash
docker-compose -f docker/docker-compose.yml up -d
```

Starts 3 containers: **app** (FastAPI), **PostgreSQL** (production DB), **Ollama** (free-tier AI).

---

## 🎨 Subtitle Styles

### Brainrot (default)
- 1-2 words displayed at a time
- Scale bounce animation (60ms)
- No fade — instant pop
- Perfect for TikTok/Shorts retention

### Karaoke
- Classic word-by-word highlighting
- Smooth fade transitions
- Better for longer-form content

---

## 📦 Dependencies

| Category | Package |
|----------|---------|
| **Web Framework** | FastAPI, Uvicorn |
| **AI / LLM** | OpenAI SDK (DeepSeek compatible), Ollama |
| **TTS** | Edge TTS (Microsoft Neural) |
| **Video** | MoviePy, FFmpeg |
| **Speech Recognition** | Faster-Whisper (word timing) |
| **Database** | SQLAlchemy (async), Alembic, aiosqlite, asyncpg |
| **Auth** | python-jose (JWT), python-multipart |
| **Billing** | Stripe Python SDK |
| **Rate Limiting** | SlowAPI |
| **Email** | aiosmtplib, Jinja2 |

---

## 🔒 Security Notes

- `config.yaml` and `.env` are **gitignored** — never commit real secrets
- Use [`config/config.example.yaml`](config/config.example.yaml) and [`config/.env.example`](config/.env.example) as templates
- Rotate API keys if they were ever exposed
- Set `JWT_SECRET` to a strong random string in production
- Restrict CORS in [`app/main.py`](app/main.py) before deploying publicly

---

## 📄 License

This project is **source available** under the terms in [`LICENSE`](LICENSE):

- ✅ **Personal, educational, and non-commercial use** — freely allowed
- ❌ **Commercial use, selling, sublicensing, or hosting as a paid service** — prohibited without explicit written permission
- ⚠️ **Provided "AS IS"** — no warranty of any kind

See [`LICENSE`](LICENSE) for the full text. © 2026 Cride
