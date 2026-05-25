"""Billing API routes — Stripe checkout, customer portal, subscription status."""

import os

import stripe
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.deps import get_current_active_user
from app.billing.quota import get_active_subscription, get_effective_plan
from app.db.deps import get_db
from app.db.models import Subscription, User

router = APIRouter(prefix="/api/billing", tags=["billing"])

stripe.api_key = os.getenv("STRIPE_SECRET_KEY", "")
STRIPE_PRO_PRICE_ID = os.getenv("STRIPE_PRO_PRICE_ID", "price_xxx")
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:8000")


class SubscriptionResponse(BaseModel):
    has_subscription: bool
    plan_name: str
    status: str | None = None
    current_period_end: str | None = None
    daily_limit: int | None = None
    lifetime_limit: int | None = None
    uses_cloud_ai: bool = False
    watermark_enabled: bool = True
    render_count_lifetime: int = 0
    render_count_today: int = 0


@router.get("/subscription", response_model=SubscriptionResponse)
async def get_subscription(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Get the current user's subscription status and usage."""
    plan = await get_effective_plan(current_user, db)
    sub = await get_active_subscription(current_user, db)

    # Get today's render count
    from datetime import datetime, timezone
    from app.db.models import DailyRenderCount

    today = datetime.now(timezone.utc).date()
    result = await db.execute(
        select(DailyRenderCount).where(DailyRenderCount.user_id == current_user.id)
    )
    today_count = 0
    for row in result.scalars().all():
        if row.render_date and row.render_date.date() == today:
            today_count = row.count or 0
            break

    return SubscriptionResponse(
        has_subscription=sub is not None and sub.status == "active",
        plan_name=plan.name,
        status=sub.status if sub else None,
        current_period_end=sub.current_period_end.isoformat() if (sub and sub.current_period_end) else None,
        daily_limit=plan.daily_render_limit if plan.daily_render_limit else None,
        lifetime_limit=plan.lifetime_render_limit,
        uses_cloud_ai=plan.uses_cloud_ai,
        watermark_enabled=plan.watermark_enabled,
        render_count_lifetime=current_user.lifetime_render_count,
        render_count_today=today_count,
    )


@router.post("/create-checkout")
async def create_checkout(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Create a Stripe checkout session for Pro subscription."""
    if not stripe.api_key:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Stripe is not configured.",
        )

    # Check if already subscribed
    sub = await get_active_subscription(current_user, db)
    if sub:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You already have an active subscription.",
        )

    try:
        session = stripe.checkout.Session.create(
            payment_method_types=["card"],
            line_items=[{
                "price": STRIPE_PRO_PRICE_ID,
                "quantity": 1,
            }],
            mode="subscription",
            success_url=f"{FRONTEND_URL}/#/billing?success=true",
            cancel_url=f"{FRONTEND_URL}/#/billing?canceled=true",
            customer_email=current_user.email,
            metadata={"user_id": str(current_user.id)},
        )
        return {"url": session.url}
    except stripe.error.StripeError as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Stripe error: {str(e)}",
        )


@router.post("/create-portal")
async def create_portal(
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Create a Stripe Customer Portal session for managing subscription."""
    if not stripe.api_key:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Stripe is not configured.",
        )

    sub = await get_active_subscription(current_user, db)
    if not sub or not sub.stripe_customer_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No active subscription found.",
        )

    try:
        portal = stripe.billing_portal.Session.create(
            customer=sub.stripe_customer_id,
            return_url=f"{FRONTEND_URL}/#/billing",
        )
        return {"url": portal.url}
    except stripe.error.StripeError as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Stripe error: {str(e)}",
        )
