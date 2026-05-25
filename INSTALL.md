# MoneyPrinter v3.0 — Installation Guide

## Prerequisites

- **Python 3.11+** ([python.org](https://python.org))
- **FFmpeg** — [Download](https://ffmpeg.org/download.html), add to PATH
- **Stripe account** (for subscriptions) — [stripe.com](https://stripe.com)
- **SMTP server** (for email verification) — any provider works
- **Ollama** (for free-tier local AI) — [ollama.com](https://ollama.com)

---

## Quick Start (Windows)

Double-click [`setup.bat`](setup.bat). It will:

1. Check Python
2. Create `.env` from `config/.env.example` (opens Notepad — edit secrets, then close)
3. Install dependencies
4. Run database migrations
5. Start the server at `http://localhost:8000`

On first run, edit `.env` with your real values before closing Notepad.

---

## Manual Setup

### 1. Create environment file

```bash
copy config\.env.example .env
```

Edit `.env` with your secrets:

```ini
# REQUIRED
JWT_SECRET=generate-a-random-64-character-string-here

# OPTIONAL (for subscriptions)
STRIPE_SECRET_KEY=sk_test_xxx
STRIPE_WEBHOOK_SECRET=whsec_xxx
STRIPE_PRO_PRICE_ID=price_xxx

# OPTIONAL (for email verification)
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_USER=your@email.com
SMTP_PASSWORD=your_password
SMTP_FROM=noreply@yourdomain.com

# OPTIONAL (for local AI — free tier)
OLLAMA_BASE_URL=http://localhost:11434/v1
OLLAMA_MODEL=llama3.2

# OPTIONAL (override cloud AI from config.yaml)
AI_API_KEY=sk-your-api-key
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

### 3. Run database migrations

```bash
python -m alembic upgrade head
```

### 4. Start the server

```bash
python run.py
```

Open `http://localhost:8000` in your browser.

---

## Third-Party Service Setup

### Stripe (Subscription Payments)

1. Go to [dashboard.stripe.com](https://dashboard.stripe.com)
2. Create a product called "Pro" with a **recurring** price at $29/month
3. Copy the **Price ID** (looks like `price_1AbCdEf...`) → paste into `.env` as `STRIPE_PRO_PRICE_ID`
4. Go to **Developers > API Keys** → copy **Secret Key** (`sk_test_...` or `sk_live_...`) → `.env` `STRIPE_SECRET_KEY`
5. Go to **Developers > Webhooks** → add endpoint `https://yourdomain.com/api/billing/webhook`
   - Events: `checkout.session.completed`, `customer.subscription.updated`, `customer.subscription.deleted`
   - Copy **Signing Secret** (`whsec_...`) → `.env` `STRIPE_WEBHOOK_SECRET`

**Without Stripe:** The app still works — registration and rendering function normally. Only the "Upgrade to Pro" button won't work. All users will be on the Free tier (5 lifetime renders, local AI, watermark).

### Email Verification (SMTP)

The app sends verification emails when users register. Configure any SMTP provider:

| Provider | SMTP Host | Port | Notes |
|----------|-----------|------|-------|
| **Gmail** | `smtp.gmail.com` | 587 | Use an [App Password](https://support.google.com/accounts/answer/185833) |
| **SendGrid** | `smtp.sendgrid.net` | 587 | Use `apikey` as username |
| **Mailgun** | `smtp.mailgun.org` | 587 | From your Mailgun dashboard |
| **Resend** | `smtp.resend.com` | 587 | API key as password |
| **Zoho** | `smtp.zoho.com` | 587 | Free tier available |

Set all 5 `SMTP_*` variables in `.env`.

**Without SMTP:** Registration still works. Emails are printed to console instead of sent. Users can verify by using the "Resend verification" button in the UI — it triggers the same flow. For development, leave SMTP unset and verification emails will just log to console.

### Ollama (Local AI for Free Tier)

Free users get AI processing via Ollama running locally — this costs $0 to operate.

1. Install Ollama: [ollama.com/download](https://ollama.com/download)
2. Pull a model: `ollama pull llama3.2` (or `mistral`)
3. Ollama runs on `http://localhost:11434` by default
4. Set `OLLAMA_MODEL` in `.env` to match what you pulled

**Without Ollama:** Free-tier users will get errors when trying to generate stories or render Reddit posts. The Pro tier (using cloud AI from `config.yaml`) works independently.

### Cloud AI (Pro Tier)

Pro users use the AI provider configured in `config.yaml` (DeepSeek by default). Copy `config/config.example.yaml` → `config.yaml` and edit:

```yaml
ai:
  base_url: "https://api.deepseek.com/v1"
  api_key: "sk-your-key"       # Or set AI_API_KEY in .env
  model: "deepseek-v4-flash"
  temperature: 2.0
```

Any OpenAI-compatible API works (OpenAI, DeepSeek, Groq, Together, local LLM servers).

---

## Environment Variables Reference

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `JWT_SECRET` | **Yes** | Random UUID | Secret for signing JWT tokens |
| `DATABASE_URL` | No | SQLite | `sqlite+aiosqlite:///./moneyprinter.db` or `postgresql+asyncpg://...` |
| `AI_API_KEY` | No | `config.yaml` | Cloud AI API key |
| `STRIPE_SECRET_KEY` | No | — | Stripe secret key |
| `STRIPE_WEBHOOK_SECRET` | No | — | Stripe webhook signing secret |
| `STRIPE_PRO_PRICE_ID` | No | — | Stripe price ID for Pro plan |
| `SMTP_HOST` | No | `localhost` | SMTP server hostname |
| `SMTP_PORT` | No | `587` | SMTP port |
| `SMTP_USER` | No | — | SMTP username |
| `SMTP_PASSWORD` | No | — | SMTP password |
| `SMTP_FROM` | No | `noreply@moneyprinter.app` | From email address |
| `OLLAMA_BASE_URL` | No | `http://localhost:11434/v1` | Ollama API URL |
| `OLLAMA_MODEL` | No | `llama3.2` | Ollama model name |
| `FRONTEND_URL` | No | `http://localhost:8000` | Base URL for email links |
| `REDDIT_CLIENT_ID` | No | — | Reddit API client ID (optional) |

---

## Production Deployment

### Docker (recommended)

```bash
docker-compose -f docker/docker-compose.yml up -d
```

This starts 3 containers: app, PostgreSQL, and Ollama. Edit `.env` first.

### Without Docker

Use a process manager like `systemd` (Linux) or NSSM (Windows) to keep `python run.py` running. Put Nginx in front for TLS:

```nginx
server {
    listen 443 ssl;
    server_name yourdomain.com;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }

    location /ws/logs {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
    }
}
```

### Production Checklist

- [ ] Set `JWT_SECRET` to a random 64-char string
- [ ] Set `FRONTEND_URL` to your actual domain
- [ ] Configure Stripe with **live** keys (not test)
- [ ] Configure SMTP with real credentials
- [ ] Set `DATABASE_URL` to PostgreSQL (not SQLite)
- [ ] Restrict CORS in [`app/main.py`](app/main.py:57) from `*` to your domain
- [ ] Set up SSL (Let's Encrypt + Nginx)
- [ ] Pull Ollama model: `ollama pull llama3.2`
- [ ] Run `python -m alembic upgrade head` before starting
