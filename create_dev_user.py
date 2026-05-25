"""Create a dev/admin account for immediate use.

Usage:
    python create_dev_user.py
    python create_dev_user.py --email admin@example.com --password MyPass123

Creates a pre-verified, superuser account with a Pro subscription
so you can use the site immediately without email or Stripe setup.
"""

import argparse
import asyncio
import sys
from pathlib import Path

# Ensure the project root is on sys.path
sys.path.insert(0, str(Path(__file__).parent))

from sqlalchemy import select

from app.auth.utils import hash_password
from app.db import async_session_factory
from app.db.models import DailyRenderCount, Plan, Subscription, User, UserConfig


async def create_dev_user(email: str, password: str) -> None:
    async with async_session_factory() as db:
        # Check if user already exists
        result = await db.execute(select(User).where(User.email == email))
        existing = result.scalar_one_or_none()
        if existing:
            print(f"User {email} already exists (id={existing.id}).")
            # Make sure they're verified + superuser
            existing.email_verified = True
            existing.is_superuser = True
            await db.commit()
            await ensure_pro_plan(db, existing)
            print(f"  -> Set email_verified=True, is_superuser=True, Pro plan active.")
            return

        # Create user
        user = User(
            email=email,
            hashed_password=hash_password(password),
            display_name="Dev Admin",
            email_verified=True,
            is_superuser=True,
            is_active=True,
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
        print(f"Created user: {email} (id={user.id})")
        print(f"  email_verified: True")
        print(f"  is_superuser: True")

        # Create default config
        from app.config import load_defaults
        defaults = load_defaults()
        config = UserConfig(user_id=user.id, config_json=defaults)
        db.add(config)
        await db.commit()

        # Give Pro subscription
        await ensure_pro_plan(db, user)

    print()
    print("You can now log in at http://localhost:8000")
    print(f"  Email:    {email}")
    print(f"  Password: {password}")
    print()


async def ensure_pro_plan(db, user: User) -> None:
    """Ensure a Pro plan exists and the user has an active subscription."""
    from datetime import datetime, timezone

    # Find or create Pro plan
    result = await db.execute(select(Plan).where(Plan.name == "Pro"))
    plan = result.scalar_one_or_none()

    if not plan:
        plan = Plan(
            name="Pro",
            daily_render_limit=15,
            lifetime_render_limit=None,
            max_video_duration_sec=120,
            uses_local_ai=False,
            uses_cloud_ai=True,
            watermark_enabled=False,
            allow_custom_voice=True,
            allow_nsfw=True,
            allow_api_access=True,
            allow_custom_prompt=True,
        )
        db.add(plan)
        await db.flush()
        print(f"  Created Pro plan (id={plan.id})")

    # Check existing subscription
    result = await db.execute(
        select(Subscription).where(Subscription.user_id == user.id)
    )
    sub = result.scalar_one_or_none()

    if sub:
        sub.status = "active"
        sub.plan_id = plan.id
        print(f"  Updated subscription to active Pro (id={sub.id})")
    else:
        sub = Subscription(
            user_id=user.id,
            plan_id=plan.id,
            status="active",
            created_at=datetime.now(timezone.utc),
        )
        db.add(sub)
        print(f"  Created Pro subscription for user {user.id}")

    await db.commit()


def main():
    parser = argparse.ArgumentParser(description="Create a dev/admin account")
    parser.add_argument("--email", default="admin@moneyprinter.dev", help="Admin email")
    parser.add_argument("--password", default="Admin123!", help="Admin password")
    args = parser.parse_args()

    asyncio.run(create_dev_user(args.email, args.password))


if __name__ == "__main__":
    main()
