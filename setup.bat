@echo off
setlocal enabledelayedexpansion
title MoneyPrinter — Setup & Launch

echo.
echo ╔══════════════════════════════════════════╗
echo ║       🎬  MONEY PRINTER  v3.0          ║
echo ║       Setup ^& Launch Script            ║
echo ╚══════════════════════════════════════════╝
echo.

:: ── Check Python ─────────────────────────────────────────────
echo [1/5] Checking Python...
python --version >nul 2>&1
if errorlevel 1 (
    echo ❌ Python not found! Please install Python 3.11+ from https://python.org
    pause
    exit /b 1
)
for /f "tokens=2" %%v in ('python --version 2^>^&1') do echo    ✅ Python %%v

:: ── Create .env if missing ───────────────────────────────────
echo.
echo [2/5] Checking environment config...
if not exist .env (
    if exist config\.env.example (
        copy config\.env.example .env >nul
        echo    ⚠️  .env created from config\.env.example — EDIT IT with your secrets!
        echo    📝 Open .env and set JWT_SECRET, Stripe keys, SMTP, etc.
        echo    Press any key after editing .env...
        start notepad .env
        pause >nul
    ) else (
        echo    ⚠️  No config\.env.example found — skipping.
    )
) else (
    echo    ✅ .env already exists
)

:: ── Install dependencies ─────────────────────────────────────
echo.
echo [3/5] Installing Python dependencies...
pip install -r requirements.txt --quiet
if errorlevel 1 (
    echo ❌ Failed to install dependencies.
    pause
    exit /b 1
)
echo    ✅ Dependencies installed

:: ── Run database migrations ──────────────────────────────────
echo.
echo [4/5] Running database migrations...
python -m alembic upgrade head
if errorlevel 1 (
    echo ❌ Migration failed! Check the error above.
    pause
    exit /b 1
)
echo    ✅ Database up to date

:: ── Start server ─────────────────────────────────────────────
echo.
echo [5/5] Starting MoneyPrinter...
echo.
echo ╔══════════════════════════════════════════╗
echo ║  🌐 http://localhost:8000               ║
echo ║  📖 http://localhost:8000/docs          ║
echo ║  Press Ctrl+C to stop                   ║
echo ╚══════════════════════════════════════════╝
echo.

python run.py --host 0.0.0.0 --port 8000

pause
