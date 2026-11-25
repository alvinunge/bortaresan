import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import stripe

from app.config import get_settings
from app.errors import ServiceError

log = logging.getLogger(__name__)


# Wraps a Stripe call, mapping Stripe errors to a 502 for the client.
async def _call(coro: Any) -> Any:
    try:
        return await coro
    except stripe.StripeError as exc:
        log.exception("Stripe error")
        raise ServiceError(502, "Payment provider error") from exc


# Creates a SEK Checkout Session for a booking and returns it (id, url).
async def create_checkout_session(
    booking_id: str, description: str, total_sek: int, travelers: int, ttl_minutes: int
) -> Any:
    s = get_settings()
    # Stripe requires sessions to live at least 30 minutes; our own expiry sweep covers the rest.
    expires = datetime.now(UTC) + timedelta(minutes=max(ttl_minutes, 30) + 1)
    return await _call(
        stripe.checkout.Session.create_async(
            api_key=s.stripe_secret_key,
            mode="payment",
            client_reference_id=booking_id,
            metadata={"booking_id": booking_id},
            expires_at=int(expires.timestamp()),
            line_items=[
                {
                    "quantity": 1,
                    "price_data": {
                        "currency": "sek",
                        # SEK has 2 decimals in Stripe: amounts are in ore.
                        "unit_amount": total_sek * 100,
                        "product_data": {
                            "name": description,
                            "description": f"{travelers} traveler(s)",
                        },
                    },
                }
            ],
            success_url=f"{s.frontend_url}/bookings/{booking_id}?status=success",
            cancel_url=f"{s.frontend_url}/bookings/{booking_id}?status=cancelled",
            idempotency_key=f"checkout-{booking_id}",
        )
    )


# Expires an open Checkout Session so it can no longer be paid (best effort).
async def expire_session(session_id: str) -> None:
    try:
        await stripe.checkout.Session.expire_async(
            session_id, api_key=get_settings().stripe_secret_key
        )
    except stripe.StripeError:
        log.warning("Could not expire Stripe session %s", session_id)


# Refunds a payment in full; idempotent per booking.
async def refund_payment(payment_intent: str, booking_id: str) -> None:
    await _call(
        stripe.Refund.create_async(
            payment_intent=payment_intent,
            api_key=get_settings().stripe_secret_key,
            idempotency_key=f"refund-{booking_id}",
        )
    )
