# MoneyPrinter — Multi-User & Production Migration Plan v2

## Overview

Transform the current single-user MoneyPrinter prototype into a production-ready SaaS platform with:
- **Multi-user accounts** with email verification and per-user data isolation
- **Freemium model**: 5 lifetime free renders using local AI (Ollama), then paid subscription (15/day) using cloud AI
- **Rich settings dashboard** with full customization of every parameter (replacing YAML-file editing)
- **Production-grade** security, error handling, and deployment configuration

### Pricing Model (Finalized)

| Feature | Free Trial | Pro ($29/mo) |
|---------|-----------|--------------|
| Total renders | 5 lifetime | 15/day |
| AI Backend | Local (Ollama on server) | Cloud AI (DeepSeek/OpenAI-compatible) |
| Watermark | Yes | No |
| Max video duration | 60s | 120s |
| Custom TTS voice | Default only | All voices |
| NSFW content | No | Yes |
| API access | No | Yes |
| Settings customization | Basic | Full |
| Support | Community | Priority email |

---

## 1. Database Layer Overhaul

### 1.1 Replace raw `aiosqlite` with SQLAlchemy + Alembic

**Motivation:** The current [`database.py`](app/modules/database.py) has a hardcoded schema with manual SQL. We need proper migrations, a user model, and relational integrity.

**Files to create/modify:**

| File | Purpose |
|------|---------|
| `app/db/__init__.py` | SQLAlchemy engine + session factory |
| `app/db/base.py` | Declarative base |
| `app/db/models.py` | All ORM models |
| `alembic/` | Migration directory |
| `alembic.ini` | Alembic config |
| `app/db/deps.py` | FastAPI dependency injection (get_db) |

**New schema:**

```mermaid
erDiagram
    User ||--o{ UserConfig : has
    User ||--o{ RenderedVideo : owns
    User ||--o{ Subscription : has
    User ||--o{ ApiKey : has
    RenderedVideo }o--|| RedditPost : from
    Subscription }o--|| Plan : belongs_to

    User {
        int id PK
        string email UK
        string hashed_password
        string display_name
        bool is_active
        bool is_superuser
        bool email_verified
        string email_verify_token nullable
        datetime email_verify_sent_at nullable
        int lifetime_render_count
        datetime created_at
        datetime updated_at
    }

    Plan {
        int id PK
        string name
        string stripe_price_id UK
        int daily_render_limit
        int lifetime_render_limit nullable
        int max_video_duration_sec
        bool uses_local_ai
        bool uses_cloud_ai
        bool watermark_enabled
        bool allow_custom_voice
        bool allow_nsfw
        bool allow_api_access
        jsonb features
    }

    Subscription {
        int id PK
        int user_id FK
        int plan_id FK
        string stripe_subscription_id UK
        string stripe_customer_id
        string status
        datetime current_period_start
        datetime current_period_end
        datetime created_at
    }

    UserConfig {
        int id PK
        int user_id FK UK
        jsonb config_json
        datetime updated_at
    }

    DailyRenderCount {
        int id PK
        int user_id FK
        date render_date
        int count
    }

    RedditPost {
        int id PK
        string reddit_post_id UK
        string reddit_url UK
        string title
        string subreddit
        datetime processed_at
    }

    RenderedVideo {
        int id PK
        int user_id FK
        int reddit_post_id FK_nullable
        string source_type
        string ai_backend_used
        string output_filename
        string output_path
        float duration_seconds
        string status
        datetime created_at
    }

    ApiKey {
        int id PK
        int user_id FK
        string name
        string key_hash UK
        string prefix
        datetime created_at
        datetime last_used_at
        bool is_active
    }

    EmailVerification {
        int id PK
        int user_id FK
        string token UK
        datetime expires_at
        datetime created_at
    }
```

### 1.2 Migration from old SQLite

The existing `moneyprinter.db` `processed_posts` table maps to the new `RedditPost` model. Write a one-time Alembic migration that:
1. Creates all new tables
2. Copies existing `processed_posts` rows into `reddit_posts`
3. Seeds default plans (Free, Pro)

### 1.3 Database engine

- **Development:** SQLite (same as now, zero setup)
- **Production:** PostgreSQL (configurable via `DATABASE_URL` env var)
- SQLAlchemy abstracts both behind the same ORM

---

## 2. Authentication & Authorization System

### 2.1 JWT-based auth flow with email verification

```
POST   /api/auth/register         — Create account (email + password), sends verification email
GET    /api/auth/verify-email     — Verify email via token link (?token=xxx)
POST   /api/auth/resend-verify    — Resend verification email
POST   /api/auth/login            — Returns access_token + refresh_token
POST   /api/auth/refresh          — Refresh expired access token
POST   /api/auth/logout           — Invalidate refresh token
POST   /api/auth/forgot-password  — Send password reset email
POST   /api/auth/reset-password   — Reset password with token
GET    /api/auth/me               — Get current user profile
PATCH  /api/auth/me               — Update profile (display_name, password)
```

### 2.2 Email verification flow

```mermaid
sequenceDiagram
    actor User
    participant Frontend
    participant Backend
    participant SMTP

    User->>Frontend: Register (email + password)
    Frontend->>Backend: POST /api/auth/register
    Backend->>Backend: Create user (email_verified=False)
    Backend->>Backend: Generate verify token (UUID, 24h expiry)
    Backend->>SMTP: Send verification email with link
    SMTP-->>User: Verify your MoneyPrinter account
    Backend-->>Frontend: Check your email to verify

    User->>Frontend: Clicks verify link
    Frontend->>Backend: GET /api/auth/verify-email?token=xxx
    Backend->>Backend: Set email_verified=True, clear token
    Backend-->>Frontend: Email verified, you can now log in

    User->>Frontend: Login
    Frontend->>Backend: POST /api/auth/login
    Backend->>Backend: Check email_verified=True - block if not
    Backend-->>Frontend: access_token + refresh_token
```

**Unverified users cannot render.** All render/protected endpoints require `email_verified=True`.

### 2.3 Implementation details

| Dependency | Purpose |
|------------|---------|
| `python-jose[cryptography]` | JWT creation/validation |
| `passlib[bcrypt]` | Password hashing |
| `python-multipart` | OAuth2 form data |
| `aiosmtplib` | Async email sending |
| `jinja2` | Email templates |

### 2.4 Middleware & dependency injection

```python
# app/auth/deps.py
async def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> User: ...

async def get_current_active_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """Requires email_verified=True."""
    if not current_user.email_verified:
        raise HTTPException(403, "Email not verified")
    return current_user

async def get_current_superuser(
    current_user: User = Depends(get_current_active_user),
) -> User: ...
```

### 2.5 WebSocket auth

The `/ws/logs` WebSocket endpoint must also authenticate. Pass the JWT as a query parameter:

```javascript
const wsUrl = `ws://host/ws/logs?token=${accessToken}`;
```

On the server, validate the token during the handshake. Each user only receives their own render logs.

### 2.6 New files

| File | Purpose |
|------|---------|
| `app/auth/__init__.py` | Auth module |
| `app/auth/deps.py` | FastAPI dependencies |
| `app/auth/routes.py` | Auth endpoints (register/login/verify/reset/me) |
| `app/auth/utils.py` | JWT encode/decode, password hashing, token generation |
| `app/auth/email.py` | Email sending (verification, password reset) |
| `app/auth/templates/` | Jinja2 email templates |

---

## 3. Subscription & Monetization System

### 3.1 Pricing tiers (seeded in DB)

| Feature | Free Trial | Pro ($29/mo) |
|---------|-----------|--------------|
| Total renders | **5 lifetime** | **15/day** |
| AI Backend | Local Ollama (free, server-side) | Cloud AI (DeepSeek/OpenAI) |
| Watermark | Yes (semi-transparent overlay) | No |
| Max video duration | 60s | 120s |
| Custom TTS voice | Default only | All Edge TTS voices |
| NSFW content | No | Yes |
| Custom AI prompt | No (system default) | Yes (full prompt editing) |
| Settings customization | Basic subset | Full (all sections) |
| API access | No | Yes (API keys) |
| Support | Community | Priority email |

### 3.2 Local AI vs Cloud AI routing

The system automatically routes to the correct AI backend based on the user's subscription tier. This is the key architectural decision that makes the free tier truly $0 to operate.

```mermaid
flowchart TD
    A[Render Request] --> B{User has active Pro sub?}
    B -->|Yes| C[Check daily limit]
    C -->|Under 15/day| D[Cloud AI - OpenAI-compatible API]
    C -->|Exceeded| E[402: Daily limit reached]
    B -->|No| F[Check lifetime count]
    F -->|Under 5| G[Local AI - Ollama on server]
    F -->|5+ used| H[402: Free trial exhausted - Upgrade]
    D --> I[Render Pipeline]
    G --> I
```

**Local AI (Ollama) integration:**
- Runs on the same server as MoneyPrinter
- Model: `llama3.2` or `mistral` (configurable, ~3-8GB VRAM)
- Called via Ollama's OpenAI-compatible endpoint (`http://localhost:11434/v1`)
- Same `openai` Python SDK — just different `base_url`
- Rewrite prompt is simplified for smaller models
- Story generation uses a shorter prompt template

### 3.3 Stripe integration

```mermaid
sequenceDiagram
    actor User
    participant Frontend
    participant Backend
    participant Stripe

    User->>Frontend: Clicks "Upgrade to Pro"
    Frontend->>Backend: POST /api/billing/create-checkout
    Backend->>Stripe: Create Checkout Session
    Stripe-->>Backend: Session URL
    Backend-->>Frontend: Redirect to Stripe Checkout
    Frontend->>Stripe: User completes payment
    Stripe->>Backend: POST /api/billing/webhook - checkout.session.completed
    Backend->>Backend: Create/update Subscription row
    Backend->>Backend: Update user to Pro plan
    Stripe-->>Frontend: Redirect back to app - success URL
```

### 3.4 Billing endpoints

```
POST   /api/billing/create-checkout    — Create Stripe checkout session
GET    /api/billing/portal             — Redirect to Stripe Customer Portal (cancel, update payment)
GET    /api/billing/subscription       — Get current subscription status + usage
POST   /api/billing/webhook            — Stripe webhook receiver (checkout, invoice, cancel)
```

### 3.5 Render quota enforcement

```python
# app/billing/quota.py
async def check_render_quota(user: User, db: AsyncSession) -> tuple[bool, str]:
    """Check if user has remaining renders.
    
    Returns:
        (allowed: bool, ai_backend: str) — ai_backend is 'local' or 'cloud'
    """
    subscription = await get_active_subscription(user, db)
    
    if subscription and subscription.plan.name == 'Pro':
        # Check daily limit (15/day)
        today_count = await get_today_render_count(user, db)
        if today_count >= subscription.plan.daily_render_limit:
            return False, "Daily render limit (15) reached. Resets at midnight UTC."
        return True, "cloud"
    else:
        # Free tier: 5 lifetime
        if user.lifetime_render_count >= 5:
            return False, "Free trial exhausted (5/5 renders used). Upgrade to Pro."
        return True, "local"
```

Called at the start of every render endpoint. Returns `402 Payment Required` if quota exceeded, with a descriptive message for the frontend.

### 3.6 Watermark application

For free-tier renders, a semi-transparent watermark is burned into the final video during the FFmpeg composite step:

```
ffmpeg drawtext: "Made with MoneyPrinter" at bottom-right,
fontsize=24, fontcolor=white@0.3
```

This is skipped for Pro users. Controlled by `Plan.watermark_enabled`.

### 3.7 New files

| File | Purpose |
|------|---------|
| `app/billing/__init__.py` | Billing module |
| `app/billing/routes.py` | Stripe endpoints |
| `app/billing/quota.py` | Quota enforcement + AI routing |
| `app/billing/webhook.py` | Stripe webhook handler |
| `app/modules/local_ai.py` | Ollama integration for free-tier AI |

---

## 4. Web UI Redesign

### 4.1 Framework choice: Alpine.js + Tailwind CSS

Since frameworks are allowed, use **Alpine.js** (lightweight, no build step) for reactive components and **Tailwind CSS** (CDN) for rapid styling. This gives us:
- Reactive form bindings (x-model, x-show, x-if) for the settings dashboard
- Component-scoped state without a full SPA framework
- Zero build step — loaded from CDN
- Tiny footprint (~15KB Alpine + ~50KB Tailwind CDN)

```
static/
├── index.html              # Entry point (full app shell)
├── css/
│   └── style.css           # Custom styles + animations (keep existing)
└── js/
    ├── app.js              # Alpine app init, router, global state
    ├── api.js              # API client (fetch wrapper with auth + JWT refresh)
    ├── auth.js             # Login/register/verify pages (Alpine components)
    ├── dashboard.js        # Main dashboard (Reddit/AI/Manual tabs)
    ├── settings.js         # Full settings dashboard (Alpine reactive forms)
    ├── billing.js          # Subscription management
    └── utils.js            # Shared utilities
```

### 4.2 New page structure (hash-based routing)

```
/#/login          — Login page
/#/register       — Registration page
/#/verify-email   — Email verification pending
/#/dashboard      — Main dashboard (Reddit/AI/Manual tabs)
/#/settings       — Full configuration dashboard
/#/billing        — Subscription management + usage
/#/history        — Render history (past videos)
```

### 4.3 Settings Dashboard — Full Customization

Every setting from `config.yaml` is editable in the UI. Free users see a subset; Pro users get everything. Each section is a collapsible card using Alpine.js `x-show`.

**Free-tier locked sections show:**
- Grayed-out fields
- 🔒 Pro badge on the section header
- "Upgrade to Pro" CTA button

```
┌──────────────────────────────────────────────────┐
│  ⚙️ Settings                        [Pro: Full]   │
│                                                  │
│  ┌─ AI Provider ─────────────────────────────┐   │
│  │  🔒 Pro only — Cloud AI configuration       │   │
│  │  Free users use local AI automatically     │   │
│  │  [Upgrade to Pro to configure]             │   │
│  └────────────────────────────────────────────┘   │
│                                                  │
│  ┌─ TTS Voice ───────────────────────────────┐   │
│  │  Default Voice: [en-US-GuyNeural ▼]        │   │
│  │  Pitch:  [+0Hz           ▼]               │   │
│  │  Rate:   [+30%           ▼]               │   │
│  │  ☑ Trim silence between sentences          │   │
│  └────────────────────────────────────────────┘   │
│                                                  │
│  ┌─ Video Output ────────────────────────────┐   │
│  │  Resolution: [1080x1920 ▼]                 │   │
│  │  Encoder:    [h264_nvenc ▼]                │   │
│  │  Parkour vid: [Choose File]  [Upload]      │   │
│  └────────────────────────────────────────────┘   │
│                                                  │
│  ┌─ Subtitles 🎨 ────────────────────────────┐   │
│  │  Style:    [brainrot ▼] [karaoke ▼]        │   │
│  │  Font:     [Arial Black ▼]                 │   │
│  │  Size:     [====○========] 140             │   │
│  │  Active:   [■ color picker] #0000FF        │   │
│  │  Past:     [■ color picker] #FFFFFF        │   │
│  │  Outline:  [■ color picker] #000000        │   │
│  │  Width:    [====○========] 5.5             │   │
│  │  Shadow:   [====○========] 2               │   │
│  │  Position: [====○========] 50%             │   │
│  │  Pop dur:  [====○========] 60ms            │   │
│  │  Words/line: [====○======] 2               │   │
│  │  [▶ Preview Sample]                        │   │
│  └────────────────────────────────────────────┘   │
│                                                  │
│  ┌─ Reddit Scraping ─────────────────────────┐   │
│  │  Subreddits: [checkboxes grid — 2 columns] │   │
│  │  [+ Add custom subreddit: _______]         │   │
│  │  Default Sort: [top_week ▼]               │   │
│  │  Default Limit: [___] posts per sub        │   │
│  │  Request Delay: [___] seconds              │   │
│  │  Min Upvotes:  [_____]                     │   │
│  │  Min Comments: [_____]                     │   │
│  │  Body Length:  [200] to [8000]             │   │
│  └────────────────────────────────────────────┘   │
│                                                  │
│  ┌─ Rewrite AI Prompt 🔒 Pro ────────────────┐   │
│  │  [Large textarea with prompt template]      │   │
│  │  Variables: {title}, {body}                 │   │
│  │  Temperature: [====○========] 1.0           │   │
│  │  Max Tokens:  [============] 10000          │   │
│  └────────────────────────────────────────────┘   │
│                                                  │
│  ┌─ Text Normalizer ─────────────────────────┐   │
│  │  [Table: Abbreviation | Expansion | Delete] │   │
│  │  WTF      | What the Fuck        | [✕]     │   │
│  │  AITA     | Am I the Asshole     | [✕]     │   │
│  │  [+ Add Row]                                │   │
│  └────────────────────────────────────────────┘   │
│                                                  │
│  ┌─ Virality Scoring 🔒 Pro ────────────────┐   │
│  │  [Table: Category | Weight | Slider]        │   │
│  │  betrayal        | 15    | [======○==]     │   │
│  │  cheating        | 15    | [======○==]     │   │
│  │  [+ Add Category]                           │   │
│  └────────────────────────────────────────────┘   │
│                                                  │
│  [🔄 Reset to System Defaults]  [💾 Save Settings]│
└──────────────────────────────────────────────────┘
```

### 4.4 Navigation shell

```
┌──────────────────────────────────────────────────────┐
│  🎬 MoneyPrinter   [Dashboard] [Settings] [Billing]  │
│                    [History]    [👤 user@email.com ▼] │
└──────────────────────────────────────────────────────┘
```

User dropdown: Profile, API Keys (Pro), Logout

### 4.5 Free tier UX — upgrade prompts

- Dashboard header: "🎬 2 of 5 free renders used" with progress bar
- After 5th render: full-page upgrade overlay
- Settings: Pro-locked sections with "🔒 Upgrade to Pro" banners
- Watermark indicator: "Video will include 'Made with MoneyPrinter' watermark" (info banner)
- AI backend indicator: "Using local AI (free)" vs "Using cloud AI — DeepSeek" badge

---

## 5. Backend API Refactoring for Multi-User

### 5.1 Config system changes

**Current:** Global `config.yaml` file, shared by all users.

**New:** Per-user config stored as JSONB in `user_configs` table. On registration, seed from `config.yaml` defaults. The config API becomes:

```
GET    /api/config              — Get current user's config (entire)
PUT    /api/config              — Replace user's config (full object)
PATCH  /api/config              — Update user's config (partial deep merge)
POST   /api/config/reset        — Reset to system defaults
```

The `app/config.py` module is rewritten to:
1. `load_defaults()` — reads `config.yaml` once at startup (system defaults)
2. `get_user_config(user_id, db)` — fetches from DB, falls back to defaults
3. `save_user_config(user_id, config, db)` — writes merged config to DB

### 5.2 AI backend routing

A new module [`app/modules/local_ai.py`](app/modules/local_ai.py) wraps Ollama's OpenAI-compatible endpoint. The `rewrite.py` and `story.py` modules gain an optional `backend` parameter:

```python
# app/modules/rewrite.py
async def rewrite_post(
    title: str,
    body: str,
    custom_prompt: str | None = None,
    backend: str = "cloud",  # "cloud" or "local"
) -> str:
    if backend == "local":
        return await _rewrite_with_ollama(title, body)
    else:
        return await _rewrite_with_cloud(title, body, custom_prompt)
```

The `renderer.py` orchestrator receives the backend decision from the API layer (which got it from `check_render_quota`).

### 5.3 Rendering isolation

| Concern | Current | New |
|---------|---------|-----|
| Output directory | Shared `output/` | `output/{user_id}/` |
| Temporary files | Shared `output/tts_audio.mp3` | Unique per render (UUID filenames) |
| Scrape cache | Global `_scrape_cache` | Per-WebSocket session or short-lived |
| WebSocket logs | Broadcast to all | Only to the authenticated user |
| Dedup DB | Global `processed_posts` | Global (shared — prevents cross-user re-processing) |
| Watermark | None | Applied for free users in FFmpeg composite |

### 5.4 API endpoint changes — full list

Every existing endpoint gains `current_user` dependency + quota check:

```python
# In every render endpoint:
@app.post("/api/render")
async def api_render(
    req: RenderRequest,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    # Check quota + determine AI backend
    allowed, backend_or_msg = await check_render_quota(current_user, db)
    if not allowed:
        raise HTTPException(status_code=402, detail=backend_or_msg)
    
    # User-scoped output
    output_dir = f"output/{current_user.id}"
    
    # Pass backend to pipeline
    output = await render_video(
        text=req.text,
        voice=req.voice,
        ai_backend=backend_or_msg,  # "local" or "cloud"
        watermark=not user_has_pro,  # watermark for free tier
        on_log=log_callback,
    )
    
    # Increment counters
    await increment_render_count(current_user, db)
    
    return output
```

### 5.5 New API endpoints (multi-user additions)

```
GET    /api/user/usage           — Get render counts (lifetime, today, limit)
GET    /api/user/history         — List past rendered videos
DELETE /api/user/history/{id}    — Delete a rendered video
POST   /api/keys                 — Create API key (Pro only)
GET    /api/keys                 — List API keys (Pro only)
DELETE /api/keys/{id}            — Revoke API key (Pro only)
```

### 5.6 Background task queue (future, out of scope for v1)

For v1, renders stay synchronous (blocking the request). A proper task queue (Celery/ARQ) should be a follow-up but isn't required for initial multi-user launch.

---

## 6. Production Hardening & Security

### 6.1 Environment-based configuration

Move secrets out of `config.yaml`:

| Secret | Env Var | Fallback |
|--------|---------|----------|
| AI API key | `AI_API_KEY` | config.yaml `ai.api_key` |
| JWT secret | `JWT_SECRET` | (required, no fallback) |
| Stripe secret key | `STRIPE_SECRET_KEY` | (required for production) |
| Stripe webhook secret | `STRIPE_WEBHOOK_SECRET` | (required for production) |
| Database URL | `DATABASE_URL` | `sqlite+aiosqlite:///./moneyprinter.db` |
| Reddit client ID | `REDDIT_CLIENT_ID` | config.yaml `reddit.client_id` |
| SMTP host | `SMTP_HOST` | `localhost` |
| SMTP port | `SMTP_PORT` | `587` |
| SMTP user | `SMTP_USER` | (required for email) |
| SMTP password | `SMTP_PASSWORD` | (required for email) |
| SMTP from | `SMTP_FROM` | `noreply@moneyprinter.app` |
| Ollama base URL | `OLLAMA_BASE_URL` | `http://localhost:11434/v1` |
| Ollama model | `OLLAMA_MODEL` | `llama3.2` |
| Frontend URL | `FRONTEND_URL` | `http://localhost:8000` |

### 6.2 Security checklist

- [ ] CORS middleware restricted to frontend origin
- [ ] Rate limiting on auth endpoints (5 attempts/min per IP)
- [ ] Password strength validation (min 8 chars, 1 upper, 1 digit)
- [ ] Email verification required before rendering
- [ ] HTTPS enforcement in production (HSTS header)
- [ ] SQL injection prevention (handled by SQLAlchemy ORM)
- [ ] Input validation on all endpoints (Pydantic models)
- [ ] File upload validation (parkour video: mp4 only, max 500MB)
- [ ] API keys for programmatic access (Pro tier, SHA-256 hashed)
- [ ] JWT access tokens: 15min expiry, refresh tokens: 7 days
- [ ] Refresh token rotation on use
- [ ] Stripe webhook signature verification
- [ ] X-Forwarded-For trusted proxy config (behind Nginx)

### 6.3 New dependencies

```
# requirements.txt additions
sqlalchemy[asyncio]>=2.0
alembic>=1.13
python-jose[cryptography]>=3.3
passlib[bcrypt]>=1.7
python-multipart>=0.0.9
stripe>=9.0
aiosqlite>=0.20      # keep for dev
asyncpg>=0.29        # for production PostgreSQL
pydantic-settings>=2.0
slowapi>=0.1         # rate limiting
aiosmtplib>=3.0      # async email
jinja2>=3.1          # email templates
```

### 6.4 Logging & Monitoring

- Structured logging with `structlog` (JSON format)
- Render metrics: duration, success/failure rate per user, AI backend used
- Stripe event logging for billing troubleshooting
- Health check endpoint: `GET /api/health` (DB connectivity, Ollama status, disk space)

---

## 7. Testing & Deployment

### 7.1 Testing strategy

| Layer | Tool | Coverage |
|-------|------|----------|
| Unit tests | `pytest` + `pytest-asyncio` | Models, auth utils, quota logic |
| Integration tests | `httpx.AsyncClient` + test DB | All API endpoints |
| E2E tests | Out of scope for v1 | Manual testing |

### 7.2 Deployment options

Recommended: **Docker Compose** with:
- `app` container (FastAPI + uvicorn)
- `db` container (PostgreSQL)
- `redis` container (optional, for rate limiting)
- Nginx reverse proxy (TLS termination)

Add `Dockerfile`, `docker-compose.yml`, and `.env.example`.

### 7.3 Migration runbook

1. Stop existing instance
2. Run Alembic migrations
3. Seed default plans
4. Start new multi-user instance
5. Existing `moneyprinter.db` processed_posts migrated automatically

---

## Implementation Order (Sequenced by Dependency)

```mermaid
graph TD
    A[1. Database Overhaul] --> B[2. Auth + Email Verification]
    B --> C[3. Config System Rewrite]
    A --> D[4. Local AI Module - Ollama]
    C --> E[5. API Refactoring - Per-user + Quota]
    B --> E
    D --> E
    E --> F[6. Subscription + Stripe]
    F --> G[7. Frontend - Auth Pages]
    G --> H[8. Frontend - Settings Dashboard]
    H --> I[9. Frontend - Billing + Usage]
    E --> J[10. Frontend - Dashboard + Render]
    A --> K[11. Production Hardening]
    K --> L[12. Docker + Deploy Config]
```

---

## Files Changed Summary

| File | Action | Description |
|------|--------|-------------|
| `requirements.txt` | Modify | Add SQLAlchemy, Alembic, JWT, Stripe, SMTP, etc. |
| `run.py` | Modify | Add env-based config loading via pydantic-settings |
| `app/config.py` | Rewrite | DB-backed per-user config with file defaults |
| `app/models.py` | Rewrite | Move to SQLAlchemy ORM models (replaces Pydantic API models) |
| `app/main.py` | Rewrite | Add auth/billing routes, per-user isolation, CORS, rate limiting |
| `app/db/__init__.py` | **New** | SQLAlchemy async engine + session factory |
| `app/db/base.py` | **New** | Declarative base |
| `app/db/models.py` | **New** | All ORM models (User, Plan, Subscription, UserConfig, etc.) |
| `app/db/deps.py` | **New** | FastAPI dependency: get_db |
| `app/auth/__init__.py` | **New** | Auth module init |
| `app/auth/deps.py` | **New** | get_current_user, get_current_active_user |
| `app/auth/routes.py` | **New** | Auth endpoints (register/login/verify/reset/me) |
| `app/auth/utils.py` | **New** | JWT encode/decode, password hashing, tokens |
| `app/auth/email.py` | **New** | Email sending via aiosmtplib |
| `app/auth/templates/*.html` | **New** | Jinja2 email templates |
| `app/billing/__init__.py` | **New** | Billing module init |
| `app/billing/routes.py` | **New** | Stripe checkout/portal endpoints |
| `app/billing/quota.py` | **New** | Quota enforcement + AI backend routing |
| `app/billing/webhook.py` | **New** | Stripe webhook handler |
| `app/modules/local_ai.py` | **New** | Ollama integration wrapper |
| `alembic/` | **New** | Database migrations directory |
| `alembic.ini` | **New** | Alembic configuration |
| `app/static/index.html` | Rewrite | Alpine.js SPA shell with hash router |
| `app/static/js/app.js` | Rewrite | Alpine app init, router, auth state |
| `app/static/js/api.js` | **New** | Fetch wrapper with JWT + auto-refresh |
| `app/static/js/auth.js` | **New** | Login/register/verify components |
| `app/static/js/dashboard.js` | Rewrite | Reddit/AI/Manual tabs with auth |
| `app/static/js/settings.js` | **New** | Full settings dashboard (Alpine reactive) |
| `app/static/js/billing.js` | **New** | Subscription management + usage display |
| `app/static/css/style.css` | Expand | New components, pages, Tailwind supplement |
| `app/modules/database.py` | Deprecate | Replaced by `app/db/` (keep for reference) |
| `app/modules/renderer.py` | Modify | User-scoped output, watermark, AI backend param |
| `app/modules/rewrite.py` | Modify | Add backend parameter (cloud/local AI routing) |
| `app/modules/story.py` | Modify | Add backend parameter |
| `Dockerfile` | **New** | Multi-stage container build |
| `docker-compose.yml` | **New** | App + PostgreSQL + Ollama + Nginx |
| `.env.example` | **New** | Environment template with all vars |
| `.env` | **New** | Git-ignored local env file |

---

## What stays the same (untouched)

The core render pipeline modules are **unchanged** — only called with new parameters:
- `app/modules/tts.py` — TTS generation (no changes)
- `app/modules/video.py` — Video cutting (no changes)
- `app/modules/subtitles.py` — ASS subtitle generation (no changes)
- `app/modules/reddit_scraper.py` — Reddit scraping (no changes)
- `app/modules/virality.py` — Virality scoring (no changes)
- `app/modules/text_normalizer.py` — Text normalization (no changes)
