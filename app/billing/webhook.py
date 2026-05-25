"""Stripe webhook handler — processes subscription lifecycle events."""

import os
from datetime import datetime, timezone

import stripe
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.deps import get_db
from app.db.models import Plan, Subscription, User

router = APIRouter(prefix="/api/billing", tags=["billing"])

stripe.api_key = os.getenv("STRIPE_SECRET_KEY", "")
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "")


@router.post("/webhook")
async def stripe_webhook(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Handle Stripe webhook events."""
    payload = await request.body()
    sig_header = request.headers.get("stripe-signature")

    if not sig_header or not STRIPE_WEBHOOK_SECRET:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST)

    try:
        event = stripe.Webhook.construct_event(
            payload, sig_header, STRIPE_WEBHOOK_SECRET
        )
    except (ValueError, stripe.error.SignatureVerificationError):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST)

    event_type = event["type"]
    data = event["data"]["object"]

    if event_type == "checkout.session.completed":
        await _handle_checkout_completed(data, db)
    elif event_type == "customer.subscription.updated":
        await _handle_subscription_updated(data, db)
    elif event_type == "customer.subscription.deleted":
        await _handle_subscription_deleted(data, db)

    return {"status": "ok"}


async def _handle_checkout_completed(session: dict, db: AsyncSession) -> None:
    """Handle successful checkout — create subscription record."""
    user_id = int(session.get("metadata", {}).get("user_id", 0))
    if not user_id:
        return

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        return

    # Get Pro plan
    result = await db.execute(select(Plan).where(Plan.name == "Pro"))
    plan = result.scalar_one_or_none()
    if not plan:
        # Create Pro plan on the fly if not seeded
        plan = Plan(
            name="Pro",
            stripe_price_id=os.getenv("STRIPE_PRO_PRICE_ID", ""),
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

    subscription_id = session.get("subscription")
    customer_id = session.get("customer")

    # Create subscription
    sub = Subscription(
        user_id=user.id,
        plan_id=plan.id,
        stripe_subscription_id=subscription_id,
        stripe_customer_id=customer_id,
        status="active",
        created_at=datetime.now(timezone.utc),
    )
    db.add(sub)
    await db.commit()


async def _handle_subscription_updated(subscription: dict, db: AsyncSession) -> None:
    """Handle subscription update — sync status and period."""
    sub_id = subscription.get("id")
    if not sub_id:
        return

    result = await db.execute(
        select(Subscription).where(Subscription.stripe_subscription_id == sub_id)
    )
    sub = result.scalar_one_or_none()
    if not sub:
        return

    sub.status = subscription.get("status", sub.status)
    if subscription.get("current_period_start"):
        sub.current_period_start = datetime.fromtimestamp(
            subscription["current_period_start"], tz=timezone.utc
        )
    if subscription.get("current_period_end"):
        sub.current_period_end = datetime.fromtimestamp(
            subscription["current_period_end"], tz=timezone.utc
        )

    await db.commit()


async def _handle_subscription_deleted(subscription: dict, db: AsyncSession) -> None:
    """Handle subscription cancellation — mark as canceled."""
    sub_id = subscription.get("id")
    if not sub_id:
        return

    result = await db.execute(
        select(Subscription).where(Subscription.stripe_subscription_id == sub_id)
    )
    sub = result.scalar_one_or_none()
    if not sub:
        return

    sub.status = "canceled"
    await db.commit()
