"""Authentication API routes — register, login, verify, reset password."""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import get_current_active_user, get_current_user
from app.auth.email import send_password_reset_email, send_verification_email
from app.auth.utils import (
    create_access_token,
    create_refresh_token,
    decode_token,
    generate_password_reset_token,
    generate_verify_token,
    hash_password,
    verify_password,
)
from app.db.deps import get_db
from app.db.models import User

router = APIRouter(prefix="/api/auth", tags=["auth"])


# ── Pydantic models ────────────────────────────────────────────────

class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    display_name: str = Field(default="", max_length=100)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str = Field(..., min_length=8, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class UserResponse(BaseModel):
    id: int
    email: str
    display_name: str
    email_verified: bool
    is_superuser: bool
    lifetime_render_count: int
    created_at: str

    @classmethod
    def from_user(cls, user: User) -> "UserResponse":
        return cls(
            id=user.id,
            email=user.email,
            display_name=user.display_name or "",
            email_verified=user.email_verified,
            is_superuser=user.is_superuser,
            lifetime_render_count=user.lifetime_render_count,
            created_at=user.created_at.isoformat() if user.created_at else "",
        )


class MessageResponse(BaseModel):
    message: str


# ═══════════════════════════════════════════════════════════════════
# POST /api/auth/register
# ═══════════════════════════════════════════════════════════════════

@router.post("/register", response_model=MessageResponse)
async def register(req: RegisterRequest, db: AsyncSession = Depends(get_db)):
    """Create a new user account and send verification email."""
    # Check if email already exists
    result = await db.execute(select(User).where(User.email == req.email))
    if result.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    # Validate password strength (server-side)
    if not _is_strong_password(req.password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be at least 8 characters with 1 uppercase and 1 digit.",
        )

    # Create user
    verify_token = generate_verify_token()
    user = User(
        email=req.email,
        hashed_password=hash_password(req.password),
        display_name=req.display_name or req.email.split("@")[0],
        email_verified=False,
        email_verify_token=verify_token,
        email_verify_sent_at=datetime.now(timezone.utc),
    )
    db.add(user)
    await db.commit()

    # Send verification email (fire-and-forget, don't fail if SMTP is down)
    await send_verification_email(user.email, verify_token)

    return MessageResponse(
        message="Account created! Please check your email to verify your account."
    )


# ═══════════════════════════════════════════════════════════════════
# POST /api/auth/login
# ═══════════════════════════════════════════════════════════════════

@router.post("/login", response_model=TokenResponse)
async def login(req: LoginRequest, db: AsyncSession = Depends(get_db)):
    """Authenticate user and return JWT tokens."""
    result = await db.execute(select(User).where(User.email == req.email))
    user = result.scalar_one_or_none()

    if not user or not verify_password(req.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is disabled.",
        )

    return TokenResponse(
        access_token=create_access_token(user.id, user.email),
        refresh_token=create_refresh_token(user.id, user.email),
    )


# ═══════════════════════════════════════════════════════════════════
# POST /api/auth/refresh
# ═══════════════════════════════════════════════════════════════════

@router.post("/refresh", response_model=TokenResponse)
async def refresh(req: RefreshRequest, db: AsyncSession = Depends(get_db)):
    """Exchange a refresh token for a new access token."""
    try:
        payload = decode_token(req.refresh_token)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token.",
        )

    if payload.get("type") != "refresh":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type.",
        )

    user_id = int(payload["sub"])
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive.",
        )

    return TokenResponse(
        access_token=create_access_token(user.id, user.email),
        refresh_token=create_refresh_token(user.id, user.email),
    )


# ═══════════════════════════════════════════════════════════════════
# GET /api/auth/me
# ═══════════════════════════════════════════════════════════════════

@router.get("/me", response_model=UserResponse)
async def get_me(current_user: User = Depends(get_current_user)):
    """Return the current authenticated user's profile."""
    return UserResponse.from_user(current_user)


# ═══════════════════════════════════════════════════════════════════
# PATCH /api/auth/me
# ═══════════════════════════════════════════════════════════════════

class UpdateProfileRequest(BaseModel):
    display_name: str | None = Field(default=None, max_length=100)
    current_password: str | None = None
    new_password: str | None = Field(default=None, min_length=8, max_length=128)


@router.patch("/me", response_model=UserResponse)
async def update_me(
    req: UpdateProfileRequest,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Update the current user's profile (display_name and/or password)."""
    if req.display_name is not None:
        current_user.display_name = req.display_name.strip() or current_user.email.split("@")[0]

    if req.new_password is not None:
        if not req.current_password:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Current password is required to set a new password.",
            )
        if not verify_password(req.current_password, current_user.hashed_password):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Current password is incorrect.",
            )
        if not _is_strong_password(req.new_password):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Password must be at least 8 characters with 1 uppercase and 1 digit.",
            )
        current_user.hashed_password = hash_password(req.new_password)

    await db.commit()
    await db.refresh(current_user)
    return UserResponse.from_user(current_user)


# ═══════════════════════════════════════════════════════════════════
# GET /api/auth/verify-email
# ═══════════════════════════════════════════════════════════════════

@router.get("/verify-email", response_model=MessageResponse)
async def verify_email(token: str, db: AsyncSession = Depends(get_db)):
    """Verify a user's email address."""
    result = await db.execute(
        select(User).where(User.email_verify_token == token)
    )
    user = result.scalar_one_or_none()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification token.",
        )

    user.email_verified = True
    user.email_verify_token = None
    await db.commit()

    return MessageResponse(message="Email verified successfully! You can now log in.")


# ═══════════════════════════════════════════════════════════════════
# POST /api/auth/resend-verify
# ═══════════════════════════════════════════════════════════════════

@router.post("/resend-verify", response_model=MessageResponse)
async def resend_verify(
    current_user: User = Depends(get_current_user),
):
    """Resend verification email to the current user."""
    if current_user.email_verified:
        return MessageResponse(message="Email is already verified.")

    token = generate_verify_token()
    current_user.email_verify_token = token
    current_user.email_verify_sent_at = datetime.now(timezone.utc)

    await send_verification_email(current_user.email, token)

    return MessageResponse(message="Verification email resent. Check your inbox.")


# ═══════════════════════════════════════════════════════════════════
# POST /api/auth/forgot-password
# ═══════════════════════════════════════════════════════════════════

@router.post("/forgot-password", response_model=MessageResponse)
async def forgot_password(req: ForgotPasswordRequest, db: AsyncSession = Depends(get_db)):
    """Send a password reset email."""
    result = await db.execute(select(User).where(User.email == req.email))
    user = result.scalar_one_or_none()

    # Always return success to prevent email enumeration
    if not user or not user.email_verified:
        return MessageResponse(
            message="If an account exists with that email, a reset link has been sent."
        )

    token = generate_password_reset_token()
    user.password_reset_token = token
    user.password_reset_expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
    await db.commit()

    await send_password_reset_email(user.email, token)

    return MessageResponse(
        message="If an account exists with that email, a reset link has been sent."
    )


# ═══════════════════════════════════════════════════════════════════
# POST /api/auth/reset-password
# ═══════════════════════════════════════════════════════════════════

@router.post("/reset-password", response_model=MessageResponse)
async def reset_password(req: ResetPasswordRequest, db: AsyncSession = Depends(get_db)):
    """Reset password using a reset token."""
    result = await db.execute(
        select(User).where(User.password_reset_token == req.token)
    )
    user = result.scalar_one_or_none()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired reset token.",
        )

    if (
        user.password_reset_expires_at
        and user.password_reset_expires_at < datetime.now(timezone.utc)
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reset token has expired.",
        )

    if not _is_strong_password(req.new_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be at least 8 characters with 1 uppercase and 1 digit.",
        )

    user.hashed_password = hash_password(req.new_password)
    user.password_reset_token = None
    user.password_reset_expires_at = None
    await db.commit()

    return MessageResponse(message="Password reset successfully! You can now log in.")


# ═══════════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════════

def _is_strong_password(password: str) -> bool:
    """Check minimum password strength."""
    if len(password) < 8:
        return False
    if not any(c.isupper() for c in password):
        return False
    if not any(c.isdigit() for c in password):
        return False
    return True
