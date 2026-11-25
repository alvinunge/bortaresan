from typing import Annotated

import stripe
from fastapi import APIRouter, Depends, Request

from app.config import get_settings
from app.db import Db, get_db
from app.errors import ServiceError
from app.payments.service import handle_event

router = APIRouter(prefix="/payments", tags=["payments"])


# Stripe webhook: verifies the signature, then applies the event idempotently.
@router.post("/webhook")
async def webhook(request: Request, db: Annotated[Db, Depends(get_db)]) -> dict[str, bool]:
    secret = get_settings().stripe_webhook_secret
    if not secret:  # an empty secret would make signatures trivially forgeable
        raise ServiceError(503, "Webhook not configured")
    try:
        event = stripe.Webhook.construct_event(
            await request.body(), request.headers.get("stripe-signature", ""), secret
        )
    except (ValueError, stripe.SignatureVerificationError):
        raise ServiceError(400, "Invalid webhook") from None
    await handle_event(db, event.to_dict())
    return {"received": True}
