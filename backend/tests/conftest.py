import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Disable per-IP rate limiting before any test module imports `main`.
# Every request in the suite comes from the same TestClient IP, which would
# otherwise trip the auth endpoint limits mid-run.
os.environ.setdefault("RATE_LIMITING", "0")
os.environ.setdefault("BOOKING_OTP_RESEND_COOLDOWN_SECONDS", "0")

# Point the app at a throwaway SQLite database BEFORE `database` is imported.
# load_dotenv() never overrides existing env vars, so this wins over the
# (production) DATABASE_URL in backend/.env — tests must never touch Supabase.
_db_path = os.path.join(tempfile.gettempdir(), f"workmithra_tests_{os.getpid()}.db")
try:
    if os.path.exists(_db_path):
        os.remove(_db_path)
except OSError:
    pass
os.environ["DATABASE_URL"] = f"sqlite:///{_db_path}"

os.environ.setdefault("JWT_SECRET", "test-secret-do-not-use-in-prod-32bytes-secure")
# Fresh valid Fernet key for isolated offline test runs (never reads backend/.env).
import base64 as _b64, secrets as _secrets
os.environ.setdefault("BANK_ENCRYPTION_KEY", _b64.urlsafe_b64encode(_secrets.token_bytes(32)).decode("utf-8"))

# SQLite engines don't accept the pool_size/max_overflow args used for Postgres.
import sqlalchemy

_orig_create_engine = sqlalchemy.create_engine


def _create_engine_for_tests(url, **kw):
    if str(url).startswith("sqlite"):
        kw = {k: v for k, v in kw.items() if k in ("pool_pre_ping",)}
    return _orig_create_engine(url, **kw)


sqlalchemy.create_engine = _create_engine_for_tests


def issue_verify_token(email: str) -> str:
    """Test-only stand-in for the email OTP challenge.

    /register requires the `verify_token` issued by /verify-otp, but that
    endpoint verifies OTPs against Supabase over the network — unavailable in
    offline tests. This reproduces the server-side half of the flow (pending
    EmailVerification row + signed email_verify token) so tests can exercise
    the real registration path end to end.
    """
    import secrets
    from auth import create_email_verify_token, hash_reset_jti
    from database import SessionLocal
    import models

    normalized_email = email.strip().lower()
    jti = secrets.token_urlsafe(16)
    db = SessionLocal()
    try:
        ev = (
            db.query(models.EmailVerification)
            .filter(models.EmailVerification.email.ilike(normalized_email))
            .order_by(models.EmailVerification.id.desc())
            .first()
        )
        if ev is None:
            ev = models.EmailVerification(email=normalized_email)
            db.add(ev)
        else:
            ev.email = normalized_email
        ev.jti = hash_reset_jti(jti)
        ev.consumed_at = None
        db.commit()
    finally:
        db.close()
    return create_email_verify_token(normalized_email, jti)

# Set Razorpay test environment variables for tests that need payments
os.environ.setdefault("RAZORPAY_KEY_ID", "rzp_test_dummy_key_id")
os.environ.setdefault("RAZORPAY_KEY_SECRET", "dummy_secret")
os.environ.setdefault("RAZORPAY_WEBHOOK_SECRET", "test-webhook-secret-do-not-use-in-prod")


# ---------------------------------------------------------------------------
# Shared test helpers (usable across all test modules)
# ---------------------------------------------------------------------------
from fastapi.testclient import TestClient
from main import app as _app

_test_client = TestClient(_app)


def _auth(token: str):
    return {"Authorization": f"Bearer {token}"}


TEST_PROOF_URL = "https://example.com/proof/sample.jpg"


def start_booking_via_otp(booking_id: int, ctok: str, wtok: str, client=_test_client) -> dict:
    """Advance an accepted (`upcoming`) booking to `in_progress` via Start OTP."""
    r = client.post(f"/bookings/{booking_id}/otp/request", json={"phase": "start"}, headers=_auth(wtok))
    assert r.status_code == 200, r.text
    r = client.get(f"/bookings/{booking_id}/otp", params={"phase": "start"}, headers=_auth(ctok))
    assert r.status_code == 200, r.text
    start_otp = r.json()["otp"]
    r = client.post(
        f"/bookings/{booking_id}/otp/verify",
        json={"phase": "start", "otp": start_otp},
        headers=_auth(wtok),
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "in_progress"
    return r.json()


def confirm_completion_via_otp(
    booking_id: int,
    ctok: str,
    wtok: str,
    client=_test_client,
) -> dict:
    """Two-party Completion OTP handover: customer presses Work Done · Give OTP,
    views the code, and assigned worker enters/verifies it (work_reported -> client_confirmed)."""
    r = client.post(
        f"/bookings/{booking_id}/otp/request",
        json={"phase": "completion"},
        headers=_auth(ctok),
    )
    assert r.status_code == 200, r.text
    r = client.get(f"/bookings/{booking_id}/otp", params={"phase": "completion"}, headers=_auth(ctok))
    assert r.status_code == 200, r.text
    completion_otp = r.json()["otp"]
    r = client.post(
        f"/bookings/{booking_id}/otp/verify",
        json={"phase": "completion", "otp": completion_otp},
        headers=_auth(wtok),
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "client_confirmed"
    return r.json()


def advance_booking_via_otp(booking_id: int, ctok: str, wtok: str, client=_test_client) -> dict:
    """Advance an accepted (`upcoming`) booking to `work_completed` via Start OTP + mark-work-complete."""
    start_booking_via_otp(booking_id, ctok, wtok, client=client)
    r = client.post(f"/bookings/{booking_id}/mark-work-complete", headers=_auth(wtok))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "work_completed"
    return r.json()


def complete_booking_work_report_to_awaiting_payment(ctok, wtok, wid, client=_test_client, booking_id=None):
    """Bring a booking from `pending`/`upcoming` through work report, client
    confirmation, and verified Razorpay payment (which completes the booking).

    Returns the booking dict (status='completed', payment verified).
    """
    import hmac
    import hashlib
    from unittest.mock import patch

    if booking_id is None:
        r = client.post(
            "/bookings/",
            json={"worker_id": wid, "problem_description": "Test job"},
            headers=_auth(ctok),
        )
        assert r.status_code == 200, r.text
        b = r.json()
        booking_id = b["id"]

        r = client.put(f"/bookings/{booking_id}", json={"status": "upcoming"}, headers=_auth(wtok))
        assert r.status_code == 200, r.text
    else:
        r = client.get(f"/bookings/{booking_id}", headers=_auth(ctok))
        assert r.status_code == 200, r.text
        b = r.json()

    advance_booking_via_otp(booking_id, ctok, wtok, client=client)

    r = client.get(f"/bookings/{booking_id}", headers=_auth(ctok))
    assert r.status_code == 200, r.text
    existing = r.json()
    agreed_price = existing.get("final_price") or existing.get("estimated_price") or 500
    r = client.post(
        f"/bookings/{booking_id}/work-report",
        json={"note": "Work done", "images": [TEST_PROOF_URL], "final_price": agreed_price},
        headers=_auth(wtok),
    )
    assert r.status_code == 200, r.text
    r = client.get(f"/bookings/{booking_id}", headers=_auth(ctok))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "work_reported"

    confirm_completion_via_otp(booking_id, ctok, wtok, client=client)

    razorpay_order_id = f"order_{booking_id}_{wid}"
    key_secret = os.environ.get("RAZORPAY_KEY_SECRET", "dummy_secret")
    mock_response = {
        "id": razorpay_order_id,
        "amount": int(round(float(agreed_price) * 100)),
        "currency": "INR",
        "receipt": f"booking-{booking_id}",
        "status": "created",
        "notes": {"booking_id": str(booking_id)},
    }
    with patch("routers.payments.create_razorpay_order", side_effect=lambda *a, **k: mock_response):
        r = client.post("/payments/order", json={"booking_id": booking_id}, headers=_auth(ctok))
        assert r.status_code == 200, r.text

    razorpay_payment_id = f"pay_{razorpay_order_id}"
    msg = f"{razorpay_order_id}|{razorpay_payment_id}"
    signature = hmac.new(key_secret.encode(), msg.encode(), hashlib.sha256).hexdigest()
    r = client.post(
        "/payments/verify",
        json={
            "booking_id": booking_id,
            "razorpay_order_id": razorpay_order_id,
            "razorpay_payment_id": razorpay_payment_id,
            "razorpay_signature": signature,
        },
        headers=_auth(ctok),
    )
    assert r.status_code == 200, r.text

    # Verified Razorpay payment completes the booking immediately — no manual
    # payment-proof gate is required.
    r = client.get(f"/bookings/{booking_id}", headers=_auth(ctok))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "completed"
    return r.json()


def complete_booking_via_work_report(ctok, wtok, wid, client=_test_client, booking_id=None):
    """Bring a booking to 'completed' via work-report -> confirm -> verified
    Razorpay payment (reviews are enabled afterward, not required to complete)."""
    return complete_booking_work_report_to_awaiting_payment(ctok, wtok, wid, client, booking_id)
