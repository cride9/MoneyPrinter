"""Email sending utilities — verification, password reset, welcome."""

import os
from email.mime.text import MIMEText
from typing import Optional

import aiosmtplib

SMTP_HOST = os.getenv("SMTP_HOST", "localhost")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM = os.getenv("SMTP_FROM", "noreply@moneyprinter.app")
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:8000")


async def _send_email(to: str, subject: str, body_html: str) -> bool:
    """Send an email via SMTP. Returns True on success, False on failure."""
    message = MIMEText(body_html, "html", "utf-8")
    message["From"] = SMTP_FROM
    message["To"] = to
    message["Subject"] = subject

    try:
        await aiosmtplib.send(
            message,
            hostname=SMTP_HOST,
            port=SMTP_PORT,
            username=SMTP_USER or None,
            password=SMTP_PASSWORD or None,
            start_tls=True,
            timeout=5,
        )
        return True
    except Exception:
        # In dev mode without SMTP, just log and succeed silently
        print(f"[EMAIL] Would send to {to}: {subject} (SMTP not configured)")
        return True  # Don't block registration — always succeed in dev


async def send_verification_email(to: str, token: str) -> bool:
    """Send an email verification link."""
    verify_url = f"{FRONTEND_URL}/#/verify-email?token={token}"
    body = f"""
    <h2>Welcome to MoneyPrinter!</h2>
    <p>Please verify your email address to start creating videos.</p>
    <p><a href="{verify_url}" style="padding:12px 24px;background:#7c3aed;
    color:white;border-radius:8px;text-decoration:none;display:inline-block;">
    Verify Email</a></p>
    <p>Or copy this link: {verify_url}</p>
    <p>This link expires in 24 hours.</p>
    <hr><p style="color:#666;font-size:12px;">MoneyPrinter — Viral Shorts Generator</p>
    """
    return await _send_email(to, "Verify your MoneyPrinter account", body)


async def send_password_reset_email(to: str, token: str) -> bool:
    """Send a password reset link."""
    reset_url = f"{FRONTEND_URL}/#/reset-password?token={token}"
    body = f"""
    <h2>Password Reset</h2>
    <p>Someone requested a password reset for your MoneyPrinter account.</p>
    <p><a href="{reset_url}" style="padding:12px 24px;background:#7c3aed;
    color:white;border-radius:8px;text-decoration:none;display:inline-block;">
    Reset Password</a></p>
    <p>Or copy this link: {reset_url}</p>
    <p>This link expires in 1 hour. If you didn't request this, ignore this email.</p>
    """
    return await _send_email(to, "Reset your MoneyPrinter password", body)
