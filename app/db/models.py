"""MoneyPrinter ORM models — SQLAlchemy 2.0 async declarative mappings.

Schema mirrors the plan at plans/multi-user-migration.md §1.1.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.db.base import Base

from app.db.base import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _make_uuid() -> str:
    return uuid.uuid4().hex


# ═══════════════════════════════════════════════════════════════
# User
# ═══════════════════════════════════════════════════════════════

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    hashed_password = Column(String(255), nullable=False)
    display_name = Column(String(100), default="")
    is_active = Column(Boolean, default=True)
    is_superuser = Column(Boolean, default=False)
    email_verified = Column(Boolean, default=False)
    email_verify_token = Column(String(64), nullable=True)
    email_verify_sent_at = Column(DateTime(timezone=True), nullable=True)
    password_reset_token = Column(String(64), nullable=True)
    password_reset_expires_at = Column(DateTime(timezone=True), nullable=True)
    lifetime_render_count = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), default=_utcnow)
    updated_at = Column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    # Relationships
    config = relationship("UserConfig", back_populates="user", uselist=False)
    subscription = relationship("Subscription", back_populates="user", uselist=False)
    rendered_videos = relationship("RenderedVideo", back_populates="user")
    api_keys = relationship("ApiKey", back_populates="user")
    daily_counts = relationship("DailyRenderCount", back_populates="user")


# ═══════════════════════════════════════════════════════════════
# Plan
# ═══════════════════════════════════════════════════════════════

class Plan(Base):
    __tablename__ = "plans"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(50), unique=True, nullable=False)
    stripe_price_id = Column(String(100), unique=True, nullable=True)
    daily_render_limit = Column(Integer, default=0)        # 0 = unlimited
    lifetime_render_limit = Column(Integer, nullable=True)  # None = unlimited
    max_video_duration_sec = Column(Integer, default=60)
    uses_local_ai = Column(Boolean, default=True)
    uses_cloud_ai = Column(Boolean, default=False)
    watermark_enabled = Column(Boolean, default=True)
    allow_custom_voice = Column(Boolean, default=False)
    allow_nsfw = Column(Boolean, default=False)
    allow_api_access = Column(Boolean, default=False)
    allow_custom_prompt = Column(Boolean, default=False)
    features = Column(JSON, default=dict)

    subscriptions = relationship("Subscription", back_populates="plan")


# ═══════════════════════════════════════════════════════════════
# Subscription
# ═══════════════════════════════════════════════════════════════

class Subscription(Base):
    __tablename__ = "subscriptions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, nullable=False)
    plan_id = Column(Integer, ForeignKey("plans.id"), nullable=False)
    stripe_subscription_id = Column(String(100), unique=True, nullable=True)
    stripe_customer_id = Column(String(100), nullable=True)
    status = Column(String(30), default="active")  # active, past_due, canceled, unpaid
    current_period_start = Column(DateTime(timezone=True), nullable=True)
    current_period_end = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=_utcnow)

    user = relationship("User", back_populates="subscription")
    plan = relationship("Plan", back_populates="subscriptions")


# ═══════════════════════════════════════════════════════════════
# UserConfig
# ═══════════════════════════════════════════════════════════════

class UserConfig(Base):
    __tablename__ = "user_configs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, nullable=False)
    config_json = Column(JSON, default=dict)
    updated_at = Column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    user = relationship("User", back_populates="config")


# ═══════════════════════════════════════════════════════════════
# DailyRenderCount
# ═══════════════════════════════════════════════════════════════

class DailyRenderCount(Base):
    __tablename__ = "daily_render_counts"
    __table_args__ = (
        UniqueConstraint("user_id", "render_date", name="uq_user_render_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    render_date = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc).date())
    count = Column(Integer, default=0)

    user = relationship("User", back_populates="daily_counts")


# ═══════════════════════════════════════════════════════════════
# RedditPost (global dedup — shared across all users)
# ═══════════════════════════════════════════════════════════════

class RedditPost(Base):
    __tablename__ = "reddit_posts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    reddit_post_id = Column(String(50), unique=True, nullable=False)
    reddit_url = Column(String(500), unique=True, nullable=False)
    title = Column(String(500), default="")
    subreddit = Column(String(100), default="")
    processed_at = Column(DateTime(timezone=True), default=_utcnow)
    status = Column(String(20), default="completed")
    rewrite_hash = Column(String(64), nullable=True)


# ═══════════════════════════════════════════════════════════════
# RenderedVideo (per-user video history)
# ═══════════════════════════════════════════════════════════════

class RenderedVideo(Base):
    __tablename__ = "rendered_videos"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    reddit_post_id = Column(Integer, ForeignKey("reddit_posts.id"), nullable=True)
    source_type = Column(String(20), default="manual")   # reddit, ai, manual
    ai_backend_used = Column(String(20), default="cloud")  # cloud or local
    output_filename = Column(String(255), nullable=False)
    output_path = Column(String(500), nullable=False)
    duration_seconds = Column(Integer, default=0)
    status = Column(String(20), default="completed")
    created_at = Column(DateTime(timezone=True), default=_utcnow)

    user = relationship("User", back_populates="rendered_videos")


# ═══════════════════════════════════════════════════════════════
# ApiKey (Pro-tier programmatic access)
# ═══════════════════════════════════════════════════════════════

class ApiKey(Base):
    __tablename__ = "api_keys"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    name = Column(String(100), default="default")
    key_hash = Column(String(128), unique=True, nullable=False)
    prefix = Column(String(12), nullable=False)  # First 8 chars for display
    created_at = Column(DateTime(timezone=True), default=_utcnow)
    last_used_at = Column(DateTime(timezone=True), nullable=True)
    is_active = Column(Boolean, default=True)

    user = relationship("User", back_populates="api_keys")
