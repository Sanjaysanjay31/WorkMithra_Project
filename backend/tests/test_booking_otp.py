"""Comprehensive R1.3 tests: Start OTP, in_progress, proof photos, price mismatch,
separate Completion OTP, Razorpay payment verification, and security invariants."""

import hashlib
import hmac
import os
import sys
import uuid
from datetime import datetime, timedelta
from unittest.mock import patch

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

import database
import models
from booking_status import is_active_status, normalize_status
from conftest import TEST_PROOF_URL, issue_verify_token
from main import app

client = TestClient(app)


def _uniq() -> str:
    return uuid.uuid4().hex[:10]


def _auth(token: str):
    return {"Authorization": f"Bearer {token}"}


def _register_and_login(role: str):
    tag = _uniq()
    email = f"{role}-r1-{tag}@example.com"
    phone = f"+91{uuid.uuid4().int % 10**10:010d}"
    payload = {
        "full_name": f"{role.title()} {tag}",
        "phone": phone,
        "email": email,
        "password": "strongpass123",
        "role": role,
    }
    r = client.post("/register", json=payload, params={"verify_token": issue_verify_token(email)})
    assert r.status_code == 200, r.text
    account_id = r.json()["id"]
    r = client.post("/login", json={"identifier": email, "password": "strongpass123", "role": role})
    assert r.status_code == 200, r.text
    return account_id, r.json()["access_token"]


def _available_worker():
    wid, wtok = _register_and_login("worker")
    r = client.put(
        f"/workers/{wid}",
        json={"current_status": "available", "availability": True},
        headers=_auth(wtok),
    )
    assert r.status_code == 200, r.text
    return wid, wtok


def _create_accepted_booking(ctok: str, wid: int, wtok: str, agreed_price=None, **overrides):
    body = {"worker_id": wid, "problem_description": "Repair kitchen wiring", **overrides}
    if agreed_price is not None:
        body["estimated_price"] = agreed_price
    r = client.post("/bookings/", json=body, headers=_auth(ctok))
    assert r.status_code == 200, r.text
    bid = r.json()["id"]
    if agreed_price is not None:
        r = client.post(f"/bookings/{bid}/accept-price", headers=_auth(wtok))
        assert r.status_code == 200, r.text
    r = client.put(f"/bookings/{bid}", json={"status": "upcoming"}, headers=_auth(wtok))
    assert r.status_code == 200, r.text
    return bid


def _start_job(bid: int, ctok: str, wtok: str) -> str:
    r = client.post(f"/bookings/{bid}/otp/request", json={"phase": "start"}, headers=_auth(wtok))
    assert r.status_code == 200, r.text
    start_otp = client.get(f"/bookings/{bid}/otp", params={"phase": "start"}, headers=_auth(ctok)).json()["otp"]
    r = client.post(
        f"/bookings/{bid}/otp/verify",
        json={"phase": "start", "otp": start_otp},
        headers=_auth(wtok),
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "in_progress"
    return start_otp


def test_admin_cannot_act_as_customer_and_start_is_audited():
    from auth import get_current_user
    from main import _fastapi_app

    cid, ctok = _register_and_login("user")
    wid, wtok = _available_worker()
    bid = _create_accepted_booking(ctok, wid, wtok)
    path = f"/bookings/{bid}"
    with patch.dict(_fastapi_app.dependency_overrides, {
        get_current_user: lambda: {"role": "admin", "sub": str(cid)}
    }):
        assert client.get(f"{path}/otp").status_code == 403
        assert client.post(f"{path}/otp/request", json={"phase": "completion"}).status_code == 403
        assert client.post(f"{path}/approve-final-price", json={"approved": True}).status_code == 403

    _start_job(bid, ctok, wtok)
    with database.SessionLocal() as db:
        events = db.query(models.AuditLog).filter_by(
            resource_type="booking", resource_id=str(bid), actor_role="worker", actor_id=wid
        ).all()
        assert {"booking.start_requested", "booking.start_verified"} <= {e.action for e in events}


def test_in_progress_is_canonical_and_legacy_job_started_maps_cleanly():
    assert normalize_status("in_progress") == "in_progress"
    assert normalize_status("in_progress") != "upcoming"
    assert normalize_status("job_started") == "in_progress"
    assert is_active_status("in_progress") is True


def test_full_r1_two_stage_otp_proof_payment_and_mutual_reviews():
    os.environ["RAZORPAY_KEY_ID"] = "rzp_test_r1_key"
    os.environ["RAZORPAY_KEY_SECRET"] = "secret_r1_key"

    cid, ctok = _register_and_login("user")
    wid, wtok = _available_worker()
    bid = _create_accepted_booking(ctok, wid, wtok, agreed_price=500)

    # 1. Worker presses Reached Customer -> Start OTP generated (never returned to worker or leaked in notifications)
    emitted = []
    with patch("routers.bookings.emit_to_user", side_effect=lambda *a, **k: emitted.append((a, k))):
        r = client.post(f"/bookings/{bid}/otp/request", json={"phase": "start"}, headers=_auth(wtok))
    assert r.status_code == 200, r.text
    req_data = r.json()
    for secret_key in ("otp", "otp_hash", "otp_salt", "otp_ciphertext"):
        assert secret_key not in req_data

    otp_resp = client.get(f"/bookings/{bid}/otp", params={"phase": "start"}, headers=_auth(ctok))
    assert otp_resp.status_code == 200
    assert "no-store" in otp_resp.headers.get("cache-control", "")
    start_otp = otp_resp.json()["otp"]
    assert len(start_otp) == 6 and start_otp.isdigit()

    # Check DB hashing & encryption + secret-free notifications & socket payloads
    db = database.SessionLocal()
    try:
        otp_row = db.query(models.BookingOTP).filter_by(booking_id=bid, phase="start").first()
        assert otp_row is not None
        assert otp_row.otp_hash != start_otp
        assert otp_row.otp_ciphertext.startswith("enc:v1:")
        assert start_otp not in otp_row.otp_ciphertext
        for n in db.query(models.Notification).filter_by(user_id=cid, user_role="user").all():
            assert start_otp not in (n.message or "")
            assert start_otp not in (n.title or "")
    finally:
        db.close()
    assert all(start_otp not in str(e[0][2]) for e in emitted)

    # 2. Worker verifies Start OTP -> in_progress + started_at recorded
    r = client.post(f"/bookings/{bid}/otp/verify", json={"phase": "start", "otp": start_otp}, headers=_auth(wtok))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "in_progress"
    assert r.json()["started_at"] is not None

    # Replay fails and ciphertext is cleared.
    assert client.post(f"/bookings/{bid}/otp/verify", json={"phase": "start", "otp": start_otp}, headers=_auth(wtok)).status_code == 400
    db = database.SessionLocal()
    try:
        otp_row = db.query(models.BookingOTP).filter_by(booking_id=bid, phase="start").first()
        assert otp_row.is_active is False
        assert otp_row.consumed_at is not None
        assert otp_row.otp_ciphertext is None
    finally:
        db.close()

    # 3. Worker marks complete & uploads proof photo -> atomic in_progress -> work_completed -> work_reported.
    # Completion OTP is NOT auto-generated until the customer taps Work Done · Give OTP.
    r = client.post(
        f"/bookings/{bid}/complete",
        json={"note": "Wiring fixed", "images": [f"https://example.com/work_proof/{bid}/worker_{wid}/done.jpg"], "final_price": 500},
        headers=_auth(wtok),
    )
    assert r.status_code == 200, r.text
    b_reported = client.get(f"/bookings/{bid}", headers=_auth(ctok)).json()
    assert b_reported["status"] == "work_reported"
    assert b_reported["final_price"] == 500.0
    assert b_reported["price_approval_required"] is False
    assert client.get(f"/bookings/{bid}/otp", headers=_auth(ctok)).json() is None

    # 4. Customer reviews proof and presses Work Done · Give OTP -> generates Completion OTP.
    # Worker cannot request or view Completion OTP; customer cannot self-verify it.
    assert client.post(f"/bookings/{bid}/otp/request", json={"phase": "completion"}, headers=_auth(wtok)).status_code == 403
    req_comp = client.post(f"/bookings/{bid}/otp/request", json={"phase": "completion"}, headers=_auth(ctok))
    assert req_comp.status_code == 200, req_comp.text
    for secret_key in ("otp", "otp_hash", "otp_salt", "otp_ciphertext"):
        assert secret_key not in req_comp.json()

    comp_resp = client.get(f"/bookings/{bid}/otp", headers=_auth(ctok))
    assert comp_resp.status_code == 200
    assert comp_resp.json()["phase"] == "completion"
    completion_otp = comp_resp.json()["otp"]

    # Worker cannot view Completion OTP; customer cannot self-verify Completion OTP.
    assert client.get(f"/bookings/{bid}/otp", headers=_auth(wtok)).status_code == 403
    assert client.post(f"/bookings/{bid}/confirm-work", json={"otp": completion_otp}, headers=_auth(ctok)).status_code == 403
    assert client.post(f"/bookings/{bid}/otp/verify", json={"phase": "completion", "otp": completion_otp}, headers=_auth(ctok)).status_code == 403

    # Start OTP cannot verify completion (unless randomly identical)
    if start_otp != completion_otp:
        assert client.post(f"/bookings/{bid}/otp/verify", json={"phase": "completion", "otp": start_otp}, headers=_auth(wtok)).status_code == 400
    # Completion OTP cannot verify start
    assert client.post(f"/bookings/{bid}/otp/verify", json={"phase": "start", "otp": completion_otp}, headers=_auth(wtok)).status_code == 400

    # 5. Customer shares Completion OTP -> assigned worker verifies it -> client_confirmed + ended_at
    r = client.post(f"/bookings/{bid}/otp/verify", json={"phase": "completion", "otp": completion_otp}, headers=_auth(wtok))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "client_confirmed"
    assert r.json()["ended_at"] is not None

    # Replay fails
    assert client.post(f"/bookings/{bid}/otp/verify", json={"phase": "completion", "otp": completion_otp}, headers=_auth(wtok)).status_code == 400

    # Reviews are blocked before payment completes
    assert client.post("/reviews/", json={"worker_id": wid, "booking_id": bid, "rating": 5}, headers=_auth(ctok)).status_code == 403
    assert client.post("/reviews/", json={"user_id": cid, "booking_id": bid, "rating": 5}, headers=_auth(wtok)).status_code == 403

    # 6. Razorpay payment verified -> completed + payment record saved
    order_id = f"order_r1_{_uniq()}"
    pay_id = f"pay_r1_{_uniq()}"
    with patch("routers.payments.create_razorpay_order", return_value={"id": order_id, "amount": 50000, "currency": "INR"}):
        or_res = client.post("/payments/order", json={"booking_id": bid}, headers=_auth(ctok))
    assert or_res.status_code == 200, or_res.text
    sig = hmac.new(b"secret_r1_key", f"{order_id}|{pay_id}".encode(), hashlib.sha256).hexdigest()
    vr = client.post(
        "/payments/verify",
        json={"booking_id": bid, "razorpay_order_id": order_id, "razorpay_payment_id": pay_id, "razorpay_signature": sig},
        headers=_auth(ctok),
    )
    assert vr.status_code == 200, vr.text
    assert client.get(f"/bookings/{bid}", headers=_auth(ctok)).json()["status"] == "completed"

    # 7. Mutual ratings enabled & worker average updated
    assert client.post("/reviews/", json={"worker_id": wid, "booking_id": bid, "rating": 5, "review_text": "Great"}, headers=_auth(ctok)).status_code == 200
    assert client.post("/reviews/", json={"user_id": cid, "booking_id": bid, "rating": 4, "review_text": "Polite"}, headers=_auth(wtok)).status_code == 200
    assert client.post("/reviews/", json={"worker_id": wid, "booking_id": bid, "rating": 3}, headers=_auth(ctok)).status_code == 400
    assert client.post("/reviews/", json={"user_id": cid, "booking_id": bid, "rating": 2}, headers=_auth(wtok)).status_code == 400
    assert client.get(f"/workers/{wid}", headers=_auth(ctok)).json()["rating"] == 5.0


def test_proof_photo_validation_and_cross_booking_rejection():
    _, ctok = _register_and_login("user")
    wid, wtok = _available_worker()
    bid = _create_accepted_booking(ctok, wid, wtok, agreed_price=400)
    bid2 = _create_accepted_booking(ctok, wid, wtok, agreed_price=400)

    # Cannot submit completion before Start OTP
    assert client.post(
        f"/bookings/{bid}/complete",
        json={"note": "Early", "images": [TEST_PROOF_URL], "final_price": 400},
        headers=_auth(wtok),
    ).status_code == 400
    assert client.post(f"/bookings/{bid}/mark-work-complete", headers=_auth(wtok)).status_code == 400

    _start_job(bid, ctok, wtok)

    # Missing proof photos rejected
    assert client.post(
        f"/bookings/{bid}/complete",
        json={"note": "No photo", "images": [], "final_price": 400},
        headers=_auth(wtok),
    ).status_code == 400

    # Invalid URL rejected
    assert client.post(
        f"/bookings/{bid}/complete",
        json={"note": "Bad url", "images": ["ftp://evil.example/a.jpg"], "final_price": 400},
        headers=_auth(wtok),
    ).status_code == 400

    # Cross-booking work_proof URL rejected
    assert client.post(
        f"/bookings/{bid}/complete",
        json={"note": "Wrong booking", "images": [f"https://example.com/work_proof/{bid2}/worker_{wid}/x.jpg"], "final_price": 400},
        headers=_auth(wtok),
    ).status_code == 403

    # Upload-proof endpoint rejects wrong role, invalid file type (SVG/text), and allows valid JPEG for in_progress booking
    with patch("main.SUPABASE_URL", "https://example.supabase.co"), patch("main.SUPABASE_KEY", "test_key"):
        assert client.post(
            f"/bookings/{bid}/upload-proof",
            files={"file": ("x.jpg", b"\xff\xd8\xff\xe0" + b"0" * 32, "image/jpeg")},
            headers=_auth(ctok),
        ).status_code == 403

        # SVG rejected
        r_svg = client.post(
            f"/bookings/{bid}/upload-proof",
            files={"file": ("evil.svg", b"<svg></svg>", "image/svg+xml")},
            headers=_auth(wtok),
        )
        assert r_svg.status_code == 400

        # Valid JPEG stored under work_proof/{bid}/
        with patch("main._store_image", return_value=f"https://example.supabase.co/storage/v1/object/public/all_images/work_proof/{bid}/worker_{wid}/ok.jpg"):
            r_ok = client.post(
                f"/bookings/{bid}/upload-proof",
                files={"file": ("done.jpg", b"\xff\xd8\xff\xe0" + b"0" * 32, "image/jpeg")},
                headers=_auth(wtok),
            )
        assert r_ok.status_code == 200, r_ok.text
        assert f"work_proof/{bid}/" in r_ok.json()["path"]


def test_price_mismatch_preserves_agreed_price_and_blocks_payment_until_approved():
    os.environ["RAZORPAY_KEY_ID"] = "rzp_test_pm"
    os.environ["RAZORPAY_KEY_SECRET"] = "secret_pm"

    _, ctok = _register_and_login("user")
    wid, wtok = _available_worker()
    bid = _create_accepted_booking(ctok, wid, wtok, agreed_price=500)
    _start_job(bid, ctok, wtok)

    # Worker submits higher final price (750 vs agreed 500)
    r = client.post(
        f"/bookings/{bid}/complete",
        json={"note": "Extra part", "images": [TEST_PROOF_URL], "final_price": 750},
        headers=_auth(wtok),
    )
    assert r.status_code == 200, r.text

    b = client.get(f"/bookings/{bid}", headers=_auth(ctok)).json()
    assert b["final_price"] == 500.0  # Original agreed price preserved!
    assert b["original_agreed_price"] == 500.0
    assert b["proposed_final_price"] == 750.0
    assert b["price_approval_required"] is True

    # Generating Completion OTP before deciding on the price change is blocked
    assert client.post(f"/bookings/{bid}/otp/request", json={"phase": "completion"}, headers=_auth(ctok)).status_code == 400
    # Worker cannot approve price change
    assert client.post(f"/bookings/{bid}/approve-final-price", json={"approved": True}, headers=_auth(wtok)).status_code == 403

    # Customer explicitly approves 750 -> final_price updates, original_agreed_price stays 500
    r = client.post(f"/bookings/{bid}/approve-final-price", json={"approved": True}, headers=_auth(ctok))
    assert r.status_code == 200, r.text
    assert r.json()["final_price"] == 750.0
    assert r.json()["original_agreed_price"] == 500.0
    assert r.json()["price_approval_required"] is False

    # Now customer generates Completion OTP and assigned worker verifies it -> payment uses 750
    assert client.post(f"/bookings/{bid}/otp/request", json={"phase": "completion"}, headers=_auth(ctok)).status_code == 200
    completion_otp = client.get(f"/bookings/{bid}/otp", headers=_auth(ctok)).json()["otp"]
    assert client.post(f"/bookings/{bid}/otp/verify", json={"phase": "completion", "otp": completion_otp}, headers=_auth(wtok)).status_code == 200
    with patch("routers.payments.create_razorpay_order", return_value={"id": f"order_pm_{_uniq()}", "amount": 75000, "currency": "INR"}):
        or_res = client.post("/payments/order", json={"booking_id": bid}, headers=_auth(ctok))
    assert or_res.status_code == 200
    assert or_res.json()["amount"] == 750.0

    # Payment amount mismatch in DB is blocked during verify
    db = database.SessionLocal()
    try:
        pay_row = db.query(models.Payment).filter_by(booking_id=bid).first()
        order_id = pay_row.razorpay_order_id
        pay_row.amount = 100
        db.commit()
    finally:
        db.close()
    bad_pay_id = f"pay_mismatch_{_uniq()}"
    sig = hmac.new(b"secret_pm", f"{order_id}|{bad_pay_id}".encode(), hashlib.sha256).hexdigest()
    assert client.post(
        "/payments/verify",
        json={"booking_id": bid, "razorpay_order_id": order_id, "razorpay_payment_id": bad_pay_id, "razorpay_signature": sig},
        headers=_auth(ctok),
    ).status_code == 400


def test_wrong_booking_otp_cooldown_attempts_and_expiry():
    _, ctok = _register_and_login("user")
    wid, wtok = _available_worker()
    bid1 = _create_accepted_booking(ctok, wid, wtok, agreed_price=500)
    bid2 = _create_accepted_booking(ctok, wid, wtok, agreed_price=500)

    # Cooldown protection against repeated OTP requests
    with patch.dict(os.environ, {"BOOKING_OTP_RESEND_COOLDOWN_SECONDS": "60"}):
        assert client.post(f"/bookings/{bid1}/otp/request", json={"phase": "start"}, headers=_auth(wtok)).status_code == 200
        assert client.post(f"/bookings/{bid1}/otp/request", json={"phase": "start"}, headers=_auth(wtok)).status_code == 429

    # Cross-booking OTP rejection
    assert client.post(f"/bookings/{bid2}/otp/request", json={"phase": "start"}, headers=_auth(wtok)).status_code == 200
    otp1 = client.get(f"/bookings/{bid1}/otp", headers=_auth(ctok)).json()["otp"]
    otp2 = client.get(f"/bookings/{bid2}/otp", headers=_auth(ctok)).json()["otp"]
    if otp1 != otp2:
        assert client.post(f"/bookings/{bid2}/otp/verify", json={"phase": "start", "otp": otp1}, headers=_auth(wtok)).status_code == 400

    # 5 failed attempts lock out otp1
    wrong = "000000" if otp1 != "000000" else "999999"
    for rem in (4, 3, 2, 1):
        r = client.post(f"/bookings/{bid1}/otp/verify", json={"phase": "start", "otp": wrong}, headers=_auth(wtok))
        assert r.status_code == 400 and f"{rem} attempt" in r.json()["detail"]
    assert client.post(f"/bookings/{bid1}/otp/verify", json={"phase": "start", "otp": wrong}, headers=_auth(wtok)).status_code == 429
    assert client.post(f"/bookings/{bid1}/otp/verify", json={"phase": "start", "otp": otp1}, headers=_auth(wtok)).status_code == 400

    # Expired OTP rejected and cleared
    db = database.SessionLocal()
    try:
        r2 = db.query(models.BookingOTP).filter_by(booking_id=bid2, phase="start", is_active=True).first()
        r2.expires_at = datetime.utcnow() - timedelta(seconds=5)
        db.commit()
    finally:
        db.close()
    assert client.post(f"/bookings/{bid2}/otp/verify", json={"phase": "start", "otp": otp2}, headers=_auth(wtok)).status_code == 400
    db = database.SessionLocal()
    try:
        r2 = db.query(models.BookingOTP).filter_by(booking_id=bid2, phase="start").first()
        assert r2.is_active is False and r2.otp_ciphertext is None
    finally:
        db.close()


def test_in_progress_authorization_dispute_nonpayment_and_double_booking():
    _, ctok = _register_and_login("user")
    _, ctok2 = _register_and_login("user")
    wid, wtok = _available_worker()
    _, other_wtok = _available_worker()
    tomorrow = (datetime.utcnow() + timedelta(days=1)).date().isoformat()
    bid = _create_accepted_booking(ctok, wid, wtok, agreed_price=500, booking_date=tomorrow, booking_time="11:00:00")

    # Unrelated worker & customer cannot request or verify Start OTP
    assert client.post(f"/bookings/{bid}/otp/request", json={"phase": "start"}, headers=_auth(other_wtok)).status_code == 403
    assert client.post(f"/bookings/{bid}/otp/request", json={"phase": "start"}, headers=_auth(ctok)).status_code == 403

    start_otp = _start_job(bid, ctok, wtok)

    # Double-booking while in_progress is blocked
    assert client.post(
        "/bookings/",
        json={"worker_id": wid, "booking_date": tomorrow, "booking_time": "11:00:00", "problem_description": "Overlap"},
        headers=_auth(ctok2),
    ).status_code == 409

    # Simple reject/cancel blocked while in_progress; non-payment blocked before work_completed
    assert client.put(f"/bookings/{bid}", json={"status": "rejected"}, headers=_auth(ctok)).status_code == 400
    assert client.post(f"/bookings/{bid}/report-nonpayment", headers=_auth(wtok)).status_code == 400
    # Generic PUT cannot bypass lifecycle stages (already in_progress -> cannot jump forward)
    for forbidden in ("work_completed", "work_reported", "client_confirmed", "completed"):
        assert client.put(f"/bookings/{bid}", json={"status": forbidden}, headers=_auth(wtok)).status_code == 400

    # Mark incomplete transitions cleanly
    r = client.post(f"/bookings/{bid}/mark-incomplete", headers=_auth(ctok))
    assert r.status_code == 200 and r.json()["status"] == "not_completed_pending_review"
    assert start_otp is not None
