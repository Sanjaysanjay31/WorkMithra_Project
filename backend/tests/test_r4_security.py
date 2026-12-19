"""R4 security, RBAC, validation, rate limiting, identity protection, complaints, and audit log tests."""
import uuid
import pytest
from fastapi.testclient import TestClient

import models
from main import app
from database import SessionLocal
from logging_config import redact_text
from rate_limit import limiter
from scripts.seed_admin import seed_admin
from tests.conftest import issue_verify_token

client = TestClient(app)


def _uniq(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}@example.com"


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _register_and_login(role: str = "user", password: str = "StrongPass123!"):
    email = _uniq(role)
    phone = f"9{uuid.uuid4().int % 10**9:09d}"
    verify_token = issue_verify_token(email)
    reg = client.post(
        f"/register?verify_token={verify_token}",
        json={
            "full_name": f"Test {role.title()}",
            "email": email,
            "phone": phone,
            "password": password,
            "role": role,
        },
    )
    assert reg.status_code == 200, reg.text
    login = client.post(
        "/login",
        json={"identifier": email, "password": password, "role": role},
    )
    assert login.status_code == 200, login.text
    data = login.json()
    return data["user"]["id"], data["access_token"], email


def _create_admin(password: str = "AdminPass123!"):
    email = _uniq("admin")
    db = SessionLocal()
    try:
        admin_user, _ = seed_admin(db, email=email, password=password, full_name="R4 Admin")
        admin_id = admin_user.id
    finally:
        db.close()

    login = client.post(
        "/login",
        json={"identifier": email, "password": password, "role": "admin"},
    )
    assert login.status_code == 200, login.text
    return admin_id, login.json()["access_token"], email


def _make_worker_available(worker_id: int, worker_token: str):
    r = client.put(
        f"/workers/{worker_id}",
        json={"availability": True, "current_status": "available"},
        headers=_auth(worker_token),
    )
    assert r.status_code == 200, r.text


def _create_booking(user_token: str, worker_id: int) -> dict:
    resp = client.post(
        "/bookings/",
        json={
            "worker_id": worker_id,
            "problem_description": "Leaking kitchen pipe needs repair",
            "estimated_price": 500,
            "customer_address": "12 MG Road, Bengaluru",
            "latitude": 12.9716,
            "longitude": 77.5946,
        },
        headers=_auth(user_token),
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


# ---------------------------------------------------------------------------
# 1. Authentication & Role-Based Access Control (RBAC)
# ---------------------------------------------------------------------------

def test_three_role_login_and_rbac_enforcement():
    uid, utok, uemail = _register_and_login("user")
    wid, wtok, _ = _register_and_login("worker")
    aid, atok, _ = _create_admin()

    # Unauthenticated requests receive 401
    assert client.get("/admin/audit-logs").status_code == 401
    assert client.get("/complaints/mine").status_code == 401
    assert client.get("/bookings/").status_code == 401

    # Customer cannot access admin endpoints -> 403
    assert client.get("/admin/users/search", headers=_auth(utok)).status_code == 403
    assert client.get("/admin/complaints", headers=_auth(utok)).status_code == 403
    assert client.get("/admin/audit-logs", headers=_auth(utok)).status_code == 403

    # Worker cannot access admin endpoints -> 403
    assert client.get("/admin/users/search", headers=_auth(wtok)).status_code == 403
    assert client.get("/admin/reported-users", headers=_auth(wtok)).status_code == 403
    assert client.get("/admin/audit-logs", headers=_auth(wtok)).status_code == 403

    # Admin CAN access admin endpoints -> 200
    assert client.get("/admin/users/search", headers=_auth(atok)).status_code == 200
    assert client.get("/admin/complaints", headers=_auth(atok)).status_code == 200
    assert client.get("/admin/audit-logs", headers=_auth(atok)).status_code == 200

    # Customer cannot spoof admin privileges via registration or login
    forged_email = _uniq("forged")
    reg_forged = client.post(
        f"/register?verify_token={issue_verify_token(forged_email)}",
        json={
            "full_name": "Forged Admin",
            "email": forged_email,
            "phone": "9876501234",
            "password": "StrongPass123!",
            "role": "admin",
        },
    )
    assert reg_forged.status_code == 422

    fake_admin_login = client.post(
        "/login",
        json={"identifier": uemail, "password": "StrongPass123!", "role": "admin"},
    )
    assert fake_admin_login.status_code == 403

    # Admin cannot invoke customer-only booking creation or reviews
    assert (
        client.post(
            "/bookings/",
            json={"worker_id": wid, "problem_description": "Test", "estimated_price": 200},
            headers=_auth(atok),
        ).status_code
        == 403
    )


def test_cross_user_and_cross_worker_isolation():
    uid1, utok1, _ = _register_and_login("user")
    uid2, utok2, _ = _register_and_login("user")
    wid1, wtok1, _ = _register_and_login("worker")
    wid2, wtok2, _ = _register_and_login("worker")
    _make_worker_available(wid1, wtok1)

    booking = _create_booking(utok1, wid1)

    # Customer 2 cannot read/modify Customer 1's booking
    assert client.get(f"/bookings/{booking['id']}", headers=_auth(utok2)).status_code == 403

    # Worker 2 cannot read/update Worker 1's booking, payments, or profile
    assert client.get(f"/bookings/{booking['id']}", headers=_auth(wtok2)).status_code == 403
    assert client.get(f"/payments/booking/{booking['id']}", headers=_auth(wtok2)).status_code == 403
    assert client.get("/payments/worker/summary", headers=_auth(utok1)).status_code == 403
    assert client.put(f"/workers/{wid1}", json={"bio": "Hacked"}, headers=_auth(wtok2)).status_code == 403


# ---------------------------------------------------------------------------
# 2. Input Validation & Rate Limiting (HTTP 429) & Safe Errors
# ---------------------------------------------------------------------------

def test_input_validation_rejects_bad_payloads_gracefully():
    uid, utok, _ = _register_and_login("user")
    wid, wtok, _ = _register_and_login("worker")
    _, atok, _ = _create_admin()

    # Invalid email on register
    r_bad_email = client.post(
        "/register?verify_token=dummy",
        json={
            "full_name": "Bad Email",
            "email": "not-an-email",
            "phone": "9876543210",
            "password": "StrongPass123!",
            "role": "user",
        },
    )
    assert r_bad_email.status_code == 422

    # Invalid phone on register
    em = _uniq("badphone")
    r_bad_phone = client.post(
        f"/register?verify_token={issue_verify_token(em)}",
        json={
            "full_name": "Bad Phone",
            "email": em,
            "phone": "12",
            "password": "StrongPass123!",
            "role": "user",
        },
    )
    assert r_bad_phone.status_code == 422

    # Missing required fields on complaint
    assert client.post("/complaints/", json={"category": "Payment dispute"}, headers=_auth(utok)).status_code == 422

    # Invalid booking ID on complaint -> 404
    r_missing_booking = client.post(
        "/complaints/",
        json={
            "reported_id": wid,
            "reported_role": "worker",
            "booking_id": 9999999,
            "category": "Poor service quality",
            "description": "Booking never existed in the database.",
        },
        headers=_auth(utok),
    )
    assert r_missing_booking.status_code == 404

    # Complaint without booking relationship -> 403
    r_unrelated = client.post(
        "/complaints/",
        json={
            "reported_id": wid,
            "reported_role": "worker",
            "category": "Poor service quality",
            "description": "Attempting to report a worker with no shared booking.",
        },
        headers=_auth(utok),
    )
    assert r_unrelated.status_code == 403

    # Invalid moderation request: suspend without duration_days -> 400
    r_bad_mod = client.post(
        "/admin/moderation",
        json={
            "target_id": uid,
            "target_role": "user",
            "action_type": "suspend",
            "reason": "Missing duration test case",
        },
        headers=_auth(atok),
    )
    assert r_bad_mod.status_code == 400


def test_rate_limit_returns_429_json():
    _, utok, _ = _register_and_login("user")
    was_enabled = limiter.enabled
    limiter.enabled = True
    try:
        try:
            limiter._storage.reset()
        except Exception:
            pass
        email = _uniq("ratelimit")
        statuses = []
        last_resp = None
        for _ in range(15):
            last_resp = client.post(
                "/login",
                json={"identifier": email, "password": "WrongPassword1!", "role": "user"},
            )
            statuses.append(last_resp.status_code)
            if last_resp.status_code == 429:
                break
        assert 429 in statuses, f"Expected HTTP 429 on /login, got {statuses}"
        assert "Too many requests" in last_resp.json().get("detail", "")
        assert int(last_resp.headers.get("Retry-After", "0")) > 0

        # Verify newly rate-limited auxiliary endpoint (DELETE /assistant/, 15/minute)
        try:
            limiter._storage.reset()
        except Exception:
            pass
        aux_statuses = []
        aux_resp = None
        for _ in range(18):
            aux_resp = client.delete("/assistant/", headers=_auth(utok))
            aux_statuses.append(aux_resp.status_code)
            if aux_resp.status_code == 429:
                break
        assert 429 in aux_statuses, f"Expected HTTP 429 on DELETE /assistant/, got {aux_statuses}"
        assert "Too many requests" in aux_resp.json().get("detail", "")
    finally:
        limiter.enabled = was_enabled
        try:
            limiter._storage.reset()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# 3. Worker Identity Protection & Log Redaction
# ---------------------------------------------------------------------------

def test_worker_identity_protection_and_restricted_fields():
    uid, utok, _ = _register_and_login("user")
    wid, wtok, _ = _register_and_login("worker")
    _, atok, _ = _create_admin()

    # Password is stored as bcrypt hash, never plaintext or exposed in responses
    db = SessionLocal()
    try:
        worker_row = db.query(models.Worker).filter(models.Worker.id == wid).first()
        assert worker_row is not None
        assert worker_row.hashed_password.startswith("$2")
        assert worker_row.hashed_password != "StrongPass123!"
    finally:
        db.close()

    # Worker tries to self-verify or alter rating / moderation fields via PUT /workers/{wid}
    r_tamper = client.put(
        f"/workers/{wid}",
        json={
            "skill": "Electrician",
            "location": "Indiranagar",
            "pincode": "560038",
            "age": 31,
            "aadhaar_verified": True,
            "rating": 5.0,
            "moderation_status": "admin",
        },
        headers=_auth(wtok),
    )
    assert r_tamper.status_code == 200
    assert r_tamper.json()["aadhaar_verified"] is False
    assert r_tamper.json()["rating"] == 0.0

    # Stranger customer inspecting worker gets NO PII (no phone, aadhaar, upi, bank, age, pincode, location, GPS)
    r_public = client.get(f"/workers/{wid}", headers=_auth(utok))
    assert r_public.status_code == 200
    pub = r_public.json()
    for sensitive in (
        "hashed_password",
        "phone",
        "aadhaar",
        "upi_id",
        "bank_account",
        "ifsc_code",
        "age",
        "pincode",
        "location",
        "latitude",
        "longitude",
    ):
        assert pub.get(sensitive) is None, f"Leaked sensitive field {sensitive}: {pub.get(sensitive)}"

    # Admin verifies worker via dedicated endpoint
    r_verify = client.patch(
        f"/admin/workers/{wid}/verify",
        json={"aadhaar_verified": True},
        headers=_auth(atok),
    )
    assert r_verify.status_code == 200
    assert r_verify.json()["aadhaar_verified"] is True

    # Log redaction strips Bearer tokens, JWTs, secrets, emails
    sample = "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload123.sig456 key=AIzaSyDummySecretKey12345 user=worker@example.com"
    redacted = redact_text(sample)
    assert "payload123" not in redacted
    assert "AIzaSyDummySecretKey12345" not in redacted
    assert "worker@example.com" not in redacted


# ---------------------------------------------------------------------------
# 4. Complaints & Audit Logs & Moderation Lifecycle
# ---------------------------------------------------------------------------

def test_complaints_moderation_and_audit_trail_lifecycle():
    uid, utok, _ = _register_and_login("user")
    _, utok_other, _ = _register_and_login("user")
    wid, wtok, _ = _register_and_login("worker")
    aid, atok, _ = _create_admin()
    _make_worker_available(wid, wtok)

    booking = _create_booking(utok, wid)

    # Customer files complaint
    c_resp = client.post(
        "/complaints/",
        json={
            "reported_id": wid,
            "reported_role": "worker",
            "booking_id": booking["id"],
            "category": "Poor service quality",
            "description": "Worker arrived very late and left work incomplete.",
        },
        headers=_auth(utok),
    )
    assert c_resp.status_code == 200, c_resp.text
    cid = c_resp.json()["id"]
    assert "admin_notes" not in c_resp.json()

    # Worker can also file a complaint against customer on same booking
    w_comp = client.post(
        "/complaints/",
        json={
            "reported_id": uid,
            "reported_role": "user",
            "booking_id": booking["id"],
            "category": "Payment refusal or delay",
            "description": "Client delayed payment after work confirmation.",
        },
        headers=_auth(wtok),
    )
    assert w_comp.status_code == 200, w_comp.text

    # Unrelated user cannot view the complaint or its evidence
    assert client.get(f"/complaints/{cid}", headers=_auth(utok_other)).status_code == 403
    assert client.get(f"/complaints/{cid}/evidence", headers=_auth(utok_other)).status_code == 403

    # Admin adds internal notes + resolution message
    upd = client.patch(
        f"/admin/complaints/{cid}",
        json={
            "status": "resolved",
            "priority": "high",
            "admin_notes": "Internal investigator checked GPS logs.",
            "resolution_message": "Warning issued to worker.",
        },
        headers=_auth(atok),
    )
    assert upd.status_code == 200
    assert upd.json()["admin_notes"] == "Internal investigator checked GPS logs."

    # Reporter sees resolution_message, NEVER admin_notes
    mine = client.get("/complaints/mine", headers=_auth(utok))
    assert mine.status_code == 200
    found = next(item for item in mine.json() if item["id"] == cid)
    assert found["status"] == "resolved"
    assert found["resolution_message"] == "Warning issued to worker."
    assert "admin_notes" not in found

    # Reported users shows worker WITHOUT automatically suspending them
    rep = client.get("/admin/reported-users?role=worker", headers=_auth(atok))
    assert rep.status_code == 200
    rep_worker = next(r for r in rep.json()["items"] if r["id"] == wid and r["role"] == "worker")
    assert rep_worker["report_count"] >= 1
    assert rep_worker["account_status"] == "active"

    # Admin cannot self-moderate -> 403 + denied audit entry
    self_mod = client.post(
        "/admin/moderation",
        json={
            "target_id": aid,
            "target_role": "user",
            "action_type": "suspend",
            "duration_days": 3,
            "reason": "Testing self-moderation block",
        },
        headers=_auth(atok),
    )
    assert self_mod.status_code == 403

    # Admin suspends worker -> existing worker token immediately becomes 401/403
    susp = client.post(
        "/admin/moderation",
        json={
            "target_id": wid,
            "target_role": "worker",
            "action_type": "suspend",
            "duration_days": 7,
            "reason": "Repeated quality violations",
            "complaint_id": cid,
        },
        headers=_auth(atok),
    )
    assert susp.status_code == 200
    assert susp.json()["account_status"] == "suspended"

    assert client.get(f"/workers/{wid}", headers=_auth(wtok)).status_code in (401, 403)

    # Admin reinstates worker -> can access again
    reinst = client.post(
        "/admin/moderation",
        json={
            "target_id": wid,
            "target_role": "worker",
            "action_type": "reinstate",
            "reason": "Appeal approved",
        },
        headers=_auth(atok),
    )
    assert reinst.status_code == 200
    assert reinst.json()["account_status"] == "active"

    # Admin searches customer & worker and inspects 5-tab details without password hashes
    s_cust = client.get(f"/admin/users/search?role=user&q=CUS{uid:03d}", headers=_auth(atok))
    assert s_cust.status_code == 200
    assert any(u["id"] == uid and u["role"] == "user" for u in s_cust.json()["items"])

    d_worker = client.get(f"/admin/users/worker/{wid}", headers=_auth(atok))
    assert d_worker.status_code == 200
    dw = d_worker.json()
    assert dw["profile"]["id"] == wid
    assert "hashed_password" not in dw["profile"]
    assert any(b["id"] == booking["id"] for b in dw["bookings"])
    assert any(c["id"] == cid for c in dw["complaints"])
    assert any(m["action_type"] == "suspend" for m in dw["moderation_history"])

    # Audit logs contain expected actions and timestamps, and are immutable
    logs = client.get("/admin/audit-logs?limit=50", headers=_auth(atok))
    assert logs.status_code == 200
    items = logs.json()["items"]
    actions = {item["action"] for item in items}
    assert "complaint.create" in actions
    assert "complaint.update" in actions
    assert "moderation.suspend" in actions
    assert "moderation.reinstate" in actions
    assert all(item["created_at"] for item in items)

    # Denied self-moderation should NOT be logged as result='success'
    denied_rows = [
        item for item in items
        if item["action"] == "moderation.suspend" and str(item["resource_id"]) == str(aid)
    ]
    assert denied_rows and all(r["result"] == "denied" for r in denied_rows)

    # Ordinary users cannot mutate or delete audit logs
    assert client.delete("/admin/audit-logs", headers=_auth(atok)).status_code == 405
    assert client.put("/admin/audit-logs", json={}, headers=_auth(utok)).status_code == 405
