"""Billing module — quota enforcement and AI backend routing."""

from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import DailyRenderCount, Plan, Subscription, User


async def get_active_subscription(
    user: User, db: AsyncSession
) -> Subscription | None:
    """Get the user's active subscription with plan details."""
    result = await db.execute(
        select(Subscription)
        .where(Subscription.user_id == user.id)
        .where(Subscription.status == "active")
        .options(selectinload(Subscription.plan))
    )
    return result.scalar_one_or_none()


async def get_effective_plan(user: User, db: AsyncSession) -> Plan:
    """Get the effective plan for a user (subscription plan or free default)."""
    sub = await get_active_subscription(user, db)
    if sub and sub.plan:
        return sub.plan

    # Return in-memory free plan defaults
    return Plan(
        name="Free",
        daily_render_limit=0,
        lifetime_render_limit=5,
        max_video_duration_sec=60,
        uses_local_ai=True,
        uses_cloud_ai=False,
        watermark_enabled=True,
        allow_custom_voice=False,
        allow_nsfw=False,
        allow_api_access=False,
        allow_custom_prompt=False,
    )


async def check_render_quota(
    user: User, db: AsyncSession
) -> tuple[bool, str, str]:
    """Check if user can render and determine which AI backend to use.

    Returns:
        (allowed, message_or_backend, backend_name)
        - allowed: True if render is permitted
        - message_or_backend: "cloud" or "local" if allowed, error message if not
        - backend_name: human-readable backend name for display
    """
    plan = await get_effective_plan(user, db)

    # Check if user has an active Pro subscription
    sub = await get_active_subscription(user, db)
    is_pro = sub is not None and sub.plan is not None

    if is_pro:
        # Pro: check daily limit
        daily_limit = plan.daily_render_limit
        if daily_limit and daily_limit > 0:
            today = datetime.now(timezone.utc).date()
            result = await db.execute(
                select(DailyRenderCount).where(
                    DailyRenderCount.user_id == user.id,
                )
            )
            today_row = None
            for row in result.scalars().all():
                if row.render_date and row.render_date.date() == today:
                    today_row = row
                    break

            today_count = today_row.count if today_row else 0
            if today_count >= daily_limit:
                return (
                    False,
                    f"Daily render limit reached ({daily_limit}/day). Resets at midnight UTC.",
                    "cloud",
                )

        return True, "cloud", f"Cloud AI ({plan.name})"

    else:
        # Free tier: check lifetime limit
        lifetime_limit = plan.lifetime_render_limit
        if lifetime_limit is not None and user.lifetime_render_count >= lifetime_limit:
            return (
                False,
                f"Free trial exhausted ({user.lifetime_render_count}/{lifetime_limit} renders used). Upgrade to Pro for unlimited daily renders.",
                "local",
            )

        return True, "local", "Local AI (Free)"


async def increment_render_count(user: User, db: AsyncSession) -> None:
    """Increment the user's render counters after a successful render."""
    # Increment lifetime count
    user.lifetime_render_count = (user.lifetime_render_count or 0) + 1

    # Increment daily count
    today = datetime.now(timezone.utc).date()
    result = await db.execute(
        select(DailyRenderCount).where(
            DailyRenderCount.user_id == user.id,
        )
    )

    today_row = None
    for row in result.scalars().all():
        if row.render_date and row.render_date.date() == today:
            today_row = row
            break

    if today_row:
        today_row.count = (today_row.count or 0) + 1
    else:
        db.add(DailyRenderCount(user_id=user.id, count=1))

    await db.commit()
