"""Canonical booking status lifecycle for WorkMithra.

Single source of truth shared by the bookings router and socket events:

    pending -> upcoming -> in_progress -> work_completed -> work_reported -> client_confirmed -> completed
        \\---------> rejected  (pre-delivery cancel / decline)
    upcoming / in_progress / work_completed / work_reported / client_confirmed -> not_completed_pending_review -> not_completed
    work_completed / work_reported / client_confirmed -> unpaid   (worker reports non-payment)

The worker accepts (`upcoming`), requests a Start OTP when reaching the
customer and verifies it (`in_progress`), marks complete with work-proof photos
and final price (`work_completed` -> `work_reported`), and the customer verifies
the separate Completion OTP (`client_confirmed`) to unlock Razorpay Checkout.
Server-verified Razorpay payment (`POST /payments/verify` or signed
`POST /payments/webhook`) transitions the booking to `completed` and enables
mutual reviews; reviews never complete a booking.

The statuses, legacy aliases, and active set are defined ONCE in
shared/booking-status.json (repo root) and consumed by both this module and
lib/booking-status.ts — change the JSON, both sides follow.

Legacy values written by older app versions are normalized on write so the
database converges on the canonical set.
"""

import json
from pathlib import Path

_SPEC_PATH = Path(__file__).resolve().parent.parent / "shared" / "booking-status.json"

try:
    with open(_SPEC_PATH, encoding="utf-8") as _f:
        _spec = json.load(_f)
except FileNotFoundError as e:
    raise RuntimeError(
        f"shared/booking-status.json not found at {_SPEC_PATH}. "
        "It is the single source of truth for booking statuses."
    ) from e

BOOKING_STATUSES = tuple(_spec["statuses"])

_LEGACY_MAP = dict(_spec["legacy_map"])

ACTIVE_STATUSES = frozenset(_spec["active"])


def normalize_status(value):
    """Map a raw status string to the canonical enum, or None if invalid."""
    if value is None:
        return None
    s = str(value).strip().lower()
    s = _LEGACY_MAP.get(s, s)
    return s if s in BOOKING_STATUSES else None


def is_active_status(value):
    """True when a (raw or canonical) status is still active."""
    normalized = normalize_status(value)
    return normalized in ACTIVE_STATUSES if normalized else False
