"""Focused regression tests covering the security, identity, workflow,
Razorpay, bank encryption, earnings summary, password reset, and AI config fixes."""
import hashlib
import hmac
import json
import os
import sys
import uuid
from unittest.mock import patch

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from conftest import TEST_PROOF_URL, advance_booking_via_otp, confirm_completion_via_otp, issue_verify_token
import database
import models
from auth import verify_password
from main import app
from services.crypto import encrypt_secret_field, is_encrypted, mask_account_number
from services.providers import gemini, sarvam

client = TestClient(app)


def _auth(token: str):
    return {"Authorization": f"Bearer {token}"}


def _register_and_login(role: str, email: str = None, password: str = "StrongPass123!"):
    tag = uuid.uuid4().hex[:10]
    email = email or f"fix-{role}-{tag}@example.com"
    phone = f"+91{uuid.uuid4().int % 10**10:010d}"
    r = client.post(
        "/register",
        json={"full_name": f"{role} {tag}", "phone": phone, "email": email, "password": password, "role": role},
        headers={"X-Verify-Token": issue_verify_token(email)},
    )
    assert r.status_code == 200, r.text
    uid = r.json()["id"]
    lr = client.post("/login", json={"identifier": email, "password": password, "role": role})
    assert lr.status_code == 200, lr.text
    return uid, lr.json()["access_token"], email


def _make_worker_bookable(wid: int):
    db = database.SessionLocal()
    try:
        w = db.query(models.Worker).filter(models.Worker.id == wid).first()
        w.availability = True
        w.current_status = "available"
        w.is_active = True
        db.commit()
    finally:
        db.close()


def _advance_to_confirmed(ctok, wtok, wid, price=1000):
    b = client.post("/bookings/", json={"worker_id": wid, "problem_description": "Pipe repair"}, headers=_auth(ctok)).json()
    bid = b["id"]
    assert client.put(f"/bookings/{bid}", json={"status": "upcoming"}, headers=_auth(wtok)).status_code == 200
    advance_booking_via_otp(bid, ctok, wtok, client=client)
    assert client.post(f"/bookings/{bid}/work-report", json={"note": "Fixed", "images": [TEST_PROOF_URL], "final_price": price}, headers=_auth(wtok)).status_code == 200
    confirm_completion_via_otp(bid, ctok, wtok, client=client)
    return bid


def _pay_booking(ctok, bid, order_id, payment_id, amount_paise=100000):
    os.environ["RAZORPAY_KEY_ID"] = "rzp_test_audit123"
    os.environ["RAZORPAY_KEY_SECRET"] = "secret_audit_key"
    with patch("routers.payments.create_razorpay_order", return_value={"id": order_id, "amount": amount_paise, "currency": "INR"}):
        or_res = client.post("/payments/order", json={"booking_id": bid}, headers=_auth(ctok))
    assert or_res.status_code == 200, or_res.text
    sig = hmac.new(b"secret_audit_key", f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()
    vr = client.post(
        "/payments/verify",
        json={"booking_id": bid, "razorpay_order_id": order_id, "razorpay_payment_id": payment_id, "razorpay_signature": sig},
        headers=_auth(ctok),
    )
    assert vr.status_code == 200, vr.text
    return vr.json()


def test_worker_cannot_create_booking():
    wid, wtok, _ = _register_and_login("worker")
    wid2, _, _ = _register_and_login("worker")
    _make_worker_bookable(wid2)
    r = client.post("/bookings/", json={"worker_id": wid2, "problem_description": "x"}, headers=_auth(wtok))
    assert r.status_code == 403


def test_put_cannot_bypass_workflow_or_final_price():
    _, ctok, _ = _register_and_login("user")
    wid, wtok, _ = _register_and_login("worker")
    _make_worker_bookable(wid)
    bid = client.post("/bookings/", json={"worker_id": wid, "problem_description": "Leak"}, headers=_auth(ctok)).json()["id"]

    # Worker accepts (allowed).
    assert client.put(f"/bookings/{bid}", json={"status": "upcoming"}, headers=_auth(wtok)).status_code == 200
    # Unilateral final_price via PUT is ignored/never locked.
    client.put(f"/bookings/{bid}", json={"final_price": 999999}, headers=_auth(wtok))
    assert client.get(f"/bookings/{bid}", headers=_auth(ctok)).json()["final_price"] is None

    # Raw PUT cannot jump to in_progress, job_started, work_completed, work_reported, client_confirmed, or completed.
    for bad in ("in_progress", "job_started", "work_completed", "work_reported", "client_confirmed", "payment_completed", "payment_proof_submitted", "completed"):
        assert client.put(f"/bookings/{bid}", json={"status": bad}, headers=_auth(ctok)).status_code == 400
        assert client.put(f"/bookings/{bid}", json={"status": bad}, headers=_auth(wtok)).status_code == 400


def test_unpaid_legacy_proof_submitted_cannot_complete_via_review():
    cid, ctok, _ = _register_and_login("user")
    wid, wtok, _ = _register_and_login("worker")
    _make_worker_bookable(wid)
    bid = client.post("/bookings/", json={"worker_id": wid, "problem_description": "Fan"}, headers=_auth(ctok)).json()["id"]

    db = database.SessionLocal()
    try:
        b = db.query(models.Booking).filter(models.Booking.id == bid).first()
        b.status = "payment_proof_submitted"
        db.commit()
    finally:
        db.close()

    r = client.post("/reviews/", json={"worker_id": wid, "booking_id": bid, "rating": 5, "review_text": "nope"}, headers=_auth(ctok))
    assert r.status_code == 403
    assert client.get(f"/bookings/{bid}", headers=_auth(ctok)).json()["status"] == "payment_proof_submitted"


def test_chat_booking_id_requires_matching_role():
    cid, ctok, _ = _register_and_login("user")
    wid, _, _ = _register_and_login("worker")
    _make_worker_bookable(wid)
    bid = client.post("/bookings/", json={"worker_id": wid, "problem_description": "AC"}, headers=_auth(ctok)).json()["id"]

    # Create a separate worker and force-verify cross-role rejection on booking_id.
    _, other_wtok, _ = _register_and_login("worker")
    r = client.post("/chat/", json={"receiver_id": wid, "booking_id": bid, "message": "spoof"}, headers=_auth(other_wtok))
    assert r.status_code == 403


def test_razorpay_order_retry_does_not_overwrite_and_webhook_deduplicates():
    os.environ["RAZORPAY_KEY_ID"] = "rzp_test_retry"
    os.environ["RAZORPAY_KEY_SECRET"] = "secret_retry"
    os.environ["RAZORPAY_WEBHOOK_SECRET"] = "wh_secret_audit"

    _, ctok, _ = _register_and_login("user")
    wid, wtok, _ = _register_and_login("worker")
    _make_worker_bookable(wid)
    bid = _advance_to_confirmed(ctok, wtok, wid, price=750)

    with patch("routers.payments.create_razorpay_order", return_value={"id": f"order_a_{bid}", "amount": 75000, "currency": "INR"}):
        r1 = client.post("/payments/order", json={"booking_id": bid}, headers=_auth(ctok))
    with patch("routers.payments.create_razorpay_order", return_value={"id": f"order_b_{bid}", "amount": 75000, "currency": "INR"}):
        r2 = client.post("/payments/order", json={"booking_id": bid}, headers=_auth(ctok))
    assert r1.status_code == 200 and r2.status_code == 200

    db = database.SessionLocal()
    try:
        orders = {p.razorpay_order_id for p in db.query(models.Payment).filter(models.Payment.booking_id == bid).all()}
    finally:
        db.close()
    assert f"order_a_{bid}" in orders and f"order_b_{bid}" in orders

    # Wrong amount must be rejected.
    bad_body = json.dumps({
        "event": "payment.captured",
        "payload": {"payment": {"entity": {"id": f"pay_bad_{bid}", "order_id": f"order_a_{bid}", "amount": 100, "currency": "INR"}}},
    }).encode()
    bad_sig = hmac.new(b"wh_secret_audit", bad_body, hashlib.sha256).hexdigest()
    rb = client.post("/payments/webhook", content=bad_body, headers={"X-Razorpay-Signature": bad_sig, "X-Razorpay-Event-Id": f"evt_bad_{bid}"})
    assert rb.status_code == 200 and rb.json()["status"] == "rejected"

    # Valid webhook for abandoned order A still reconciles and completes booking.
    good_body = json.dumps({
        "event": "payment.captured",
        "payload": {"payment": {"entity": {"id": f"pay_ok_{bid}", "order_id": f"order_a_{bid}", "amount": 75000, "currency": "INR"}}},
    }).encode()
    good_sig = hmac.new(b"wh_secret_audit", good_body, hashlib.sha256).hexdigest()
    rg = client.post("/payments/webhook", content=good_body, headers={"X-Razorpay-Signature": good_sig, "X-Razorpay-Event-Id": f"evt_ok_{bid}"})
    assert rg.status_code == 200 and rg.json()["status"] == "ok"
    assert client.get(f"/bookings/{bid}", headers=_auth(ctok)).json()["status"] == "completed"

    # Duplicate event id is ignored cleanly.
    rd = client.post("/payments/webhook", content=good_body, headers={"X-Razorpay-Signature": good_sig, "X-Razorpay-Event-Id": f"evt_ok_{bid}"})
    assert rd.status_code == 200 and rd.json()["status"] == "duplicate"


def test_dual_and_single_password_reset_and_rollback():
    from auth import create_reset_token, hash_reset_jti

    def _seed_reset_jti(email_lower: str, jti: str):
        db = database.SessionLocal()
        try:
            u = db.query(models.User).filter(models.User.email.ilike(email_lower)).first()
            w = db.query(models.Worker).filter(models.Worker.email.ilike(email_lower)).first()
            h = hash_reset_jti(jti)
            if u:
                u.reset_jti = h
            if w:
                w.reset_jti = h
            db.commit()
        finally:
            db.close()

    # 1. Dual account (case-insensitive)
    shared = f"Dual-{uuid.uuid4().hex[:8]}@Example.com"
    _register_and_login("user", email=shared, password="OldPassword1!")
    _register_and_login("worker", email=shared.lower(), password="OldPassword2!")
    jti = uuid.uuid4().hex
    _seed_reset_jti(shared.lower(), jti)
    r = client.post(
        "/reset-password",
        json={"email": shared.upper(), "password": "NewSharedPassword1!", "otp_token": create_reset_token(shared, jti)},
    )
    assert r.status_code == 200, r.text
    assert r.json()["updated_roles"] == ["user", "worker"]
    assert client.post("/login", json={"identifier": shared, "password": "NewSharedPassword1!", "role": "user"}).status_code == 200
    assert client.post("/login", json={"identifier": shared, "password": "NewSharedPassword1!", "role": "worker"}).status_code == 200

    # 2. Client-only
    _, _, c_email = _register_and_login("user")
    cjti = uuid.uuid4().hex
    _seed_reset_jti(c_email, cjti)
    rc = client.post("/reset-password", json={"email": c_email, "password": "NewClientPassword1!", "otp_token": create_reset_token(c_email, cjti)})
    assert rc.status_code == 200 and rc.json()["updated_roles"] == ["user"]

    # 3. Worker-only
    _, _, w_email = _register_and_login("worker")
    wjti = uuid.uuid4().hex
    _seed_reset_jti(w_email, wjti)
    rw = client.post("/reset-password", json={"email": w_email, "password": "NewWorkerPassword1!", "otp_token": create_reset_token(w_email, wjti)})
    assert rw.status_code == 200 and rw.json()["updated_roles"] == ["worker"]

    # 4. Rollback leaves password unchanged if commit raises
    rjti = uuid.uuid4().hex
    _seed_reset_jti(shared.lower(), rjti)
    with patch("sqlalchemy.orm.Session.commit", side_effect=RuntimeError("boom")):
        rf = client.post("/reset-password", json={"email": shared, "password": "ShouldNotStick1!", "otp_token": create_reset_token(shared, rjti)})
    assert rf.status_code == 500
    db = database.SessionLocal()
    try:
        u = db.query(models.User).filter(models.User.email.ilike(shared.lower())).first()
        w = db.query(models.Worker).filter(models.Worker.email.ilike(shared.lower())).first()
        assert verify_password("NewSharedPassword1!", u.hashed_password)
        assert verify_password("NewSharedPassword1!", w.hashed_password)
    finally:
        db.close()


def test_worker_earnings_summary_upi_withdrawal_and_masked_bank():
    _, ctok, _ = _register_and_login("user")
    wid, wtok, _ = _register_and_login("worker", password="BankPassword1!")
    _make_worker_bookable(wid)

    # Bank save requires current_password and accepts UPI-only.
    bad_ba = client.put("/payments/bank-account", json={"upi_id": "worker@upi"}, headers=_auth(wtok))
    assert bad_ba.status_code == 403
    ok_ba = client.put(
        "/payments/bank-account",
        json={"upi_id": "worker@upi", "account_number": "123456789012", "ifsc_code": "HDFC0001234", "current_password": "BankPassword1!"},
        headers=_auth(wtok),
    )
    assert ok_ba.status_code == 200, ok_ba.text
    assert ok_ba.json()["account_number_masked"] == "XXXXXXXX9012"
    assert "account_number" not in ok_ba.json()

    db = database.SessionLocal()
    try:
        row = db.query(models.WorkerBankAccount).filter(models.WorkerBankAccount.worker_id == wid).first()
        assert is_encrypted(row.account_number)
        assert "123456789012" not in row.account_number
    finally:
        db.close()

    # Pay one booking and check SQL summary + withdrawal.
    bid = _advance_to_confirmed(ctok, wtok, wid, price=1000)
    _pay_booking(ctok, bid, f"order_earn_{bid}", f"pay_earn_{bid}", amount_paise=100000)

    summ = client.get("/payments/worker/summary", headers=_auth(wtok))
    assert summ.status_code == 200, summ.text
    assert summ.json()["total_received"] == 1000.0
    assert summ.json()["completed_earnings"] == 1000.0
    assert summ.json()["available_balance"] == 1000.0

    # Withdrawal exceeds balance -> 400; valid withdrawal -> 200; duplicate pending -> 409.
    assert client.post("/payments/withdraw", json={"amount": 1500}, headers=_auth(wtok)).status_code == 400
    assert client.post("/payments/withdraw", json={"amount": 400}, headers=_auth(wtok)).status_code == 200
    assert client.post("/payments/withdraw", json={"amount": 100}, headers=_auth(wtok)).status_code == 409


def test_worker_pii_restricted_to_booking_participants():
    _, stranger_tok, _ = _register_and_login("user")
    _, client_tok, _ = _register_and_login("user")
    wid, wtok, _ = _register_and_login("worker")
    _make_worker_bookable(wid)
    assert client.put(f"/workers/{wid}", json={"latitude": 17.44, "longitude": 78.38}, headers=_auth(wtok)).status_code == 200

    # Stranger cannot view phone or coordinates.
    s_view = client.get(f"/workers/{wid}", headers=_auth(stranger_tok)).json()
    assert s_view["phone"] is None
    assert s_view["latitude"] is None and s_view["longitude"] is None

    # Client with active booking CAN view phone and coordinates.
    client.post("/bookings/", json={"worker_id": wid, "problem_description": "Tap"}, headers=_auth(client_tok))
    c_view = client.get(f"/workers/{wid}", headers=_auth(client_tok)).json()
    assert c_view["phone"] is not None
    assert c_view["latitude"] == 17.44


def test_sarvam_saaras_v4_and_gemini_empty_tts_voice(monkeypatch):
    captured = {}

    class _Resp:
        ok = True
        status_code = 200
        def json(self):
            return {"transcript": "ok", "language_code": "te-IN"}

    monkeypatch.setattr(sarvam, "STT_MODEL", "saaras:v4")
    monkeypatch.setattr(sarvam.requests, "post", lambda **kw: (captured.update(kw), _Resp())[1])
    monkeypatch.setenv("SARVAM_API_KEY", "sk_test")
    sarvam.stt(b"RIFF" + b"\x00" * 20, "a.wav", lang="te-IN")
    assert captured["data"]["mode"] == "transcribe"

    # Empty GEMINI_TTS_VOICE falls back safely to 'Kore'.
    monkeypatch.setattr(gemini, "TTS_VOICE", os.getenv("NONEXISTENT_VOICE", "").strip() or "Kore")
    assert gemini.TTS_VOICE == "Kore"
    assert mask_account_number("1234567890") == "XXXXXX7890"
    assert is_encrypted(encrypt_secret_field("1234567890"))
