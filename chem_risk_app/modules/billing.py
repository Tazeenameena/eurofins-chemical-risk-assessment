"""
modules/billing.py
==================
Stripe subscription links.

The app never handles card details. "Upgrade" opens a Stripe Payment Link
(Stripe's own checkout page). The signed-in user's id is passed as
`client_reference_id`, so the stripe-webhook Edge Function in Supabase can
switch that user to the Pro plan when the payment succeeds.

Settings (Streamlit secrets / environment variables):
    STRIPE_PAYMENT_LINK   https://buy.stripe.com/...           (required to show "Upgrade")
    STRIPE_PORTAL_URL     https://billing.stripe.com/p/login/... (customer portal login link)
"""

from __future__ import annotations

import os
from typing import Optional
from urllib.parse import urlencode


def billing_enabled() -> bool:
    return bool(os.getenv("STRIPE_PAYMENT_LINK", "").strip())


def _with_params(base: str, params: dict) -> str:
    params = {k: v for k, v in params.items() if v}
    if not params:
        return base
    sep = "&" if "?" in base else "?"
    return f"{base}{sep}{urlencode(params)}"


def checkout_url(user: Optional[dict]) -> Optional[str]:
    """Payment Link for this user, or None if billing isn't set up / nobody is signed in."""
    base = os.getenv("STRIPE_PAYMENT_LINK", "").strip()
    if not base or not user or not user.get("id"):
        return None
    return _with_params(base, {
        "client_reference_id": user["id"],
        "prefilled_email": user.get("email", ""),
    })


def portal_url(user: Optional[dict]) -> Optional[str]:
    """Stripe customer portal (cancel, change card, invoices)."""
    base = os.getenv("STRIPE_PORTAL_URL", "").strip()
    if not base:
        return None
    return _with_params(base, {"prefilled_email": (user or {}).get("email", "")})
