"""Razorpay payments (TEST MODE) for WorkMithra.

Flow: worker completes work & submits proof/final_price (work_reported) ->
client approves (client_confirmed) -> client opens a Razorpay order
(POST /payments/order) -> server verifies signature (POST /payments/verify) or
receives signed webhook (POST /payments/webhook) -> booking transitions to
'completed' atomically -> reviews are enabled.

Security:
  - Every Razorpay order creates its own Payment row (never overwrites).
  - payment_id and order_id carry unique DB constraints.
  - Webhook requires dedicated RAZORPAY_WEBHOOK_SECRET, deduplicates events in
    webhook_events, locks rows, and validates amount & INR currency.
  - All monetary math uses Decimal.
  - Bank account numbers are encrypted at rest (Fernet) and masked in APIs.
"""

import hashlib
import hmac
import json
import os
import uuid
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional

import requests
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import case, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

import database, models, schemas
from auth import get_current_user, verify_password
from booking_status import normalize_status
from rate_limit import limiter
from routers.notifications import build_notification, publish_notification
from services.audit import record_audit_log
from services.crypto import encrypt_secret_field, mask_account_number
from socket_events import emit_to_user

router = APIRouter()

_RAZORPAY_ORDERS_URL = "https://api.razorpay.com/v1/orders"


def _to_decimal(value) -> Decimal:
    return Decimal(str(value if value is not None else "0")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _to_paise(amount: Decimal) -> int:
    return int((_to_decimal(amount) * Decimal("100")).to_integral_value(rounding=ROUND_HALF_UP))


def _key_id() -> str:
    return os.getenv("RAZORPAY_KEY_ID", "").strip()


def _key_secret() -> str:
    return os.getenv("RAZORPAY_KEY_SECRET", "").strip()


def _webhook_secret() -> str:
    # Dedicated secret only — never fall back to RAZORPAY_KEY_SECRET.
    return os.getenv("RAZORPAY_WEBHOOK_SECRET", "").strip()


def _require_configured() -> None:
    """Payments are optional at startup — but calling them without keys must
    fail with a clean 503 instead of a half-built order."""
    if not _key_id() or not _key_secret():
        raise HTTPException(
            status_code=503,
            detail="Payments are not configured (RAZORPAY_KEY_ID / RAZORPAY_KEY_SECRET missing)",
        )


def create_razorpay_order(amount_paise: int, receipt: str, notes: Dict[str, Any]) -> Dict[str, Any]:
    """Create an order on Razorpay. Isolated so tests can monkeypatch it.
    Raises HTTPException(502) when the gateway rejects or fails the request."""
    try:
        resp = requests.post(
            _RAZORPAY_ORDERS_URL,
            auth=(_key_id(), _key_secret()),
            json={
                "amount": amount_paise,
                "currency": "INR",
                "receipt": receipt[:40],
                "notes": notes,
                "payment_capture": 1,
            },
            timeout=20,
        )
    except requests.RequestException as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Could not reach Razorpay ({exc.__class__.__name__})",
        )
    if resp.status_code != 200:
        raise HTTPException(
            status_code=502,
            detail=f"Razorpay order creation failed (HTTP {resp.status_code})",
        )
    try:
        data = resp.json()
    except ValueError:
        raise HTTPException(status_code=502, detail="Razorpay returned invalid JSON")
    if not data.get("id"):
        raise HTTPException(status_code=502, detail="Razorpay returned an invalid order")
    return data


def _current_user_id(current: Dict[str, Any]) -> int:
    try:
        return int(current["sub"])
    except (KeyError, ValueError, TypeError):
        raise HTTPException(status_code=401, detail="Invalid token payload")


def _load_booking(db: Session, booking_id: int) -> models.Booking:
    booking = (
        db.query(models.Booking)
        .filter(models.Booking.id == booking_id)
        .with_for_update()
        .first()
    )
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    return booking


def _assert_client(booking: models.Booking, current: Dict[str, Any]) -> int:
    """Only the booking's client (role 'user') pays. Worker/admin tokens must not
    open or verify payments on a booking."""
    uid = _current_user_id(current)
    if current.get("role") != "user" or booking.user_id != uid:
        raise HTTPException(status_code=403, detail="Only the customer can pay for this booking")
    return uid


def _assert_participant(booking: models.Booking, current: Dict[str, Any]) -> None:
    uid = _current_user_id(current)
    role = current.get("role")
    if role == "worker":
        if booking.worker_id != uid:
            raise HTTPException(status_code=403, detail="Not your booking")
    elif role == "user":
        if booking.user_id != uid:
            raise HTTPException(status_code=403, detail="Not your booking")
    else:
        raise HTTPException(status_code=403, detail="Only booking participants can access this payment")


def _paid_payment(db: Session, booking_id: int) -> Optional[models.Payment]:
    return (
        db.query(models.Payment)
        .filter(
            models.Payment.booking_id == booking_id,
            models.Payment.payment_status == "paid",
        )
        .first()
    )


def is_booking_paid(db: Session, booking_id: int) -> bool:
    """Shared with the reviews router: the client's review (and the booking's
    auto-completion) is gated on a verified payment."""
    return _paid_payment(db, booking_id) is not None


def _fmt_price(value) -> str:
    return f"₹{_to_decimal(value):g}"


def _serialize_bank_account(ba: models.WorkerBankAccount) -> schemas.WorkerBankAccountResponse:
    masked = mask_account_number(ba.account_number)
    return schemas.WorkerBankAccountResponse(
        id=ba.id,
        worker_id=ba.worker_id,
        bank_name=ba.bank_name,
        account_number_masked=masked,
        has_account_number=bool(ba.account_number),
        ifsc_code=ba.ifsc_code,
        upi_id=ba.upi_id,
        account_holder_name=ba.account_holder_name,
        updated_at=ba.updated_at,
    )


def _complete_booking_in_tx(db: Session, booking: models.Booking):
    from routers.bookings import complete_booking
    return complete_booking(db, booking)


@router.post("/order", response_model=schemas.PaymentOrderResponse)
@limiter.limit("10/minute")
def create_order(
    request: Request,
    payload: schemas.PaymentOrderRequest,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Open a new Razorpay order for the booking's locked final_price.
    Every order creates its own Payment row so abandoned orders are never
    overwritten and late webhooks can still reconcile accurately."""
    _require_configured()
    # Validate WITHOUT holding a DB row lock across the outbound HTTP call.
    booking = db.query(models.Booking).filter(models.Booking.id == payload.booking_id).first()
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    uid = _assert_client(booking, current)

    status = normalize_status(booking.status) or ""
    if status != "client_confirmed":
        raise HTTPException(
            status_code=400,
            detail="Payment is only open after the client confirms the work report",
        )
    if getattr(booking, "price_approval_required", False):
        raise HTTPException(
            status_code=400,
            detail="Customer must approve or decline the proposed final price before payment",
        )
    if _paid_payment(db, booking.id) is not None:
        raise HTTPException(status_code=409, detail="This booking is already paid")
    if booking.final_price is None:
        raise HTTPException(status_code=400, detail="No agreed price to pay for this booking")

    amount_dec = _to_decimal(booking.final_price)
    if amount_dec <= Decimal("0"):
        raise HTTPException(status_code=400, detail="Booking price must be greater than zero")
    amount_paise = _to_paise(amount_dec)

    order = create_razorpay_order(
        amount_paise,
        receipt=f"booking-{booking.id}-{uuid.uuid4().hex[:8]}",
        notes={"booking_id": booking.id, "user_id": booking.user_id, "worker_id": booking.worker_id},
    )

    # Re-lock booking before persisting the order row.
    locked_booking = _load_booking(db, payload.booking_id)
    if normalize_status(locked_booking.status) != "client_confirmed":
        raise HTTPException(status_code=409, detail="Booking is no longer awaiting payment")
    if _paid_payment(db, locked_booking.id) is not None:
        raise HTTPException(status_code=409, detail="This booking is already paid")

    payment = models.Payment(
        booking_id=locked_booking.id,
        user_id=uid,
        worker_id=locked_booking.worker_id,
        amount=amount_dec,
        payment_method="razorpay",
        payment_status="created",
        razorpay_order_id=order["id"],
    )
    db.add(payment)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Duplicate payment order — please retry")
    db.refresh(payment)

    return schemas.PaymentOrderResponse(
        payment_id=payment.id,
        order_id=order["id"],
        key_id=_key_id(),
        amount_paise=amount_paise,
        amount=float(amount_dec),
        currency="INR",
    )


@router.post("/verify", response_model=schemas.PaymentResponse)
@limiter.limit("10/minute")
def verify_payment(
    request: Request,
    payload: schemas.PaymentVerifyRequest,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Verify the Razorpay Checkout signature server-side. Successful
    verification marks the payment paid AND completes the booking atomically,
    unlocking reviews without any manual payment-proof gate."""
    _require_configured()
    booking = _load_booking(db, payload.booking_id)
    _assert_client(booking, current)

    payment = (
        db.query(models.Payment)
        .filter(
            models.Payment.booking_id == booking.id,
            models.Payment.razorpay_order_id == payload.razorpay_order_id,
        )
        .with_for_update()
        .first()
    )
    if payment is None:
        raise HTTPException(status_code=404, detail="No payment request found for this order")
    if payment.payment_status == "paid":
        return payment  # idempotent retry

    # Guard against paying a booking that was already paid via another order.
    other_paid = _paid_payment(db, booking.id)
    if other_paid is not None and other_paid.id != payment.id:
        raise HTTPException(status_code=409, detail="This booking is already paid via another order")

    status = normalize_status(booking.status) or ""
    if status not in ("client_confirmed", "payment_completed", "payment_proof_submitted"):
        raise HTTPException(status_code=400, detail="Booking is not eligible for payment verification")
    if getattr(booking, "price_approval_required", False):
        raise HTTPException(status_code=400, detail="Customer must approve or decline the proposed final price before payment verification")
    if booking.final_price is not None and _to_decimal(payment.amount) != _to_decimal(booking.final_price):
        raise HTTPException(status_code=400, detail="Payment amount does not match the approved booking price")

    expected = hmac.new(
        _key_secret().encode("utf-8"),
        f"{payload.razorpay_order_id}|{payload.razorpay_payment_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected, payload.razorpay_signature or ""):
        payment.payment_status = "failed"
        payment.razorpay_payment_id = payload.razorpay_payment_id
        payment.razorpay_signature = payload.razorpay_signature
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
        raise HTTPException(status_code=400, detail="Payment signature verification failed")

    payment.payment_status = "paid"
    payment.payment_method = "razorpay"
    payment.transaction_id = payload.razorpay_payment_id
    payment.razorpay_payment_id = payload.razorpay_payment_id
    payment.razorpay_signature = payload.razorpay_signature
    payment.paid_at = datetime.utcnow()

    # Authoritative completion happens RIGHT HERE upon verified payment.
    completion_notif = _complete_booking_in_tx(db, booking)

    pay_notif = None
    if booking.worker_id is not None:
        pay_notif = build_notification(
            db, booking.worker_id, "worker", "payment_received",
            "Payment verified & job completed 💰",
            f"The client paid {_fmt_price(payment.amount)} for your job. The booking is now complete and reviews are open.",
        )
    try:
        record_audit_log(
            db,
            action="payment.verify",
            actor_id=booking.user_id,
            actor_role="user",
            description=f"Customer #{booking.user_id} verified payment for booking #{booking.id}",
            resource_type="payment",
            resource_id=payment.id,
            result="success",
            request=request,
            details={"booking_id": booking.id, "amount": float(_to_decimal(payment.amount))},
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="This payment ID has already been processed")
    db.refresh(payment)

    if pay_notif is not None:
        publish_notification(db, pay_notif, "worker")
    if completion_notif is not None:
        publish_notification(db, completion_notif, "worker")
    if booking.worker_id is not None:
        emit_to_user(booking.worker_id, "payment_received", {
            "booking_id": booking.id,
            "payment_id": payment.id,
            "amount": float(_to_decimal(payment.amount)),
            "timestamp": datetime.utcnow().isoformat(),
        }, role="worker")
        emit_to_user(booking.worker_id, "booking_status_changed", {
            "booking_id": booking.id,
            "status": booking.status,
            "estimated_price": float(booking.estimated_price) if booking.estimated_price is not None else None,
            "final_price": float(booking.final_price) if booking.final_price is not None else None,
            "price_proposed_by": booking.price_proposed_by,
            "timestamp": datetime.utcnow().isoformat(),
        }, role="worker")

    return payment


@router.post("/webhook")
@limiter.limit("120/minute")
async def razorpay_webhook(
    request: Request,
    db: Session = Depends(database.get_db),
):
    """Server-to-server Razorpay webhook listener with dedicated secret HMAC
    check, event-id deduplication, amount/currency validation, row locking,
    and terminal-state protection."""
    secret = _webhook_secret()
    if not secret:
        raise HTTPException(status_code=503, detail="Webhook secret not configured (RAZORPAY_WEBHOOK_SECRET)")

    signature = request.headers.get("X-Razorpay-Signature", "")
    if not signature:
        raise HTTPException(status_code=400, detail="Missing X-Razorpay-Signature header")

    raw_body = await request.body()
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(status_code=400, detail="Invalid webhook signature")

    try:
        event_data = json.loads(raw_body.decode("utf-8"))
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON body")

    event_type = event_data.get("event")
    payload_hash = hashlib.sha256(raw_body).hexdigest()
    event_id = (request.headers.get("X-Razorpay-Event-Id") or "").strip() or f"body:{payload_hash}"

    # Atomic event deduplication.
    db.add(models.WebhookEvent(event_id=event_id, event_type=str(event_type or ""), payload_hash=payload_hash))
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        return {"status": "duplicate", "event": event_type}

    if event_type in ("payment.captured", "order.paid"):
        payload_data = event_data.get("payload", {}) or {}
        payment_entity = (payload_data.get("payment") or {}).get("entity") or {}
        order_entity = (payload_data.get("order") or {}).get("entity") or {}
        entity = payment_entity or order_entity

        order_id = (payment_entity.get("order_id") or order_entity.get("id") or "").strip()
        if not order_id:
            db.commit()
            return {"status": "ignored", "reason": "missing_order_id", "event": event_type}

        payment_id = (payment_entity.get("id") or "").strip() or None

        payment = (
            db.query(models.Payment)
            .filter(models.Payment.razorpay_order_id == order_id)
            .with_for_update()
            .first()
        )
        if payment is None:
            db.commit()
            return {"status": "ignored", "reason": "order_not_found", "event": event_type}

        # Currency & amount validation against server-locked payment amount.
        currency = entity.get("currency")
        if currency is not None and str(currency).upper() != "INR":
            db.commit()
            return {"status": "rejected", "reason": "currency_mismatch", "event": event_type}
        captured_amount = entity.get("amount")
        expected_paise = _to_paise(_to_decimal(payment.amount))
        if captured_amount is None or int(captured_amount) != expected_paise:
            db.commit()
            return {"status": "rejected", "reason": "amount_mismatch", "event": event_type}

        if payment.payment_status == "paid":
            db.commit()
            return {"status": "ok", "event": event_type, "duplicate_payment": True}

        booking = (
            db.query(models.Booking)
            .filter(models.Booking.id == payment.booking_id)
            .with_for_update()
            .first()
        )
        other_paid = _paid_payment(db, payment.booking_id) if payment.booking_id else None
        if other_paid is not None and other_paid.id != payment.id:
            # Record for manual reconciliation instead of double-completing.
            payment.payment_status = "duplicate_paid"
            if payment_id:
                payment.razorpay_payment_id = payment_id
                payment.transaction_id = payment_id
            payment.paid_at = datetime.utcnow()
            db.commit()
            return {"status": "ok", "event": event_type, "reconciliation_needed": True}

        payment.payment_status = "paid"
        if payment_id:
            payment.transaction_id = payment_id
            payment.razorpay_payment_id = payment_id
        payment.paid_at = datetime.utcnow()

        notif = None
        completion_notif = None
        completed_now = False
        if booking is not None:
            b_status = normalize_status(booking.status) or ""
            amount_matches = (
                booking.final_price is None
                or _to_decimal(payment.amount) == _to_decimal(booking.final_price)
            )
            # Never resurrect rejected / unpaid / not_completed bookings or settle mismatched prices.
            if (
                b_status in ("client_confirmed", "payment_completed", "payment_proof_submitted")
                and not getattr(booking, "price_approval_required", False)
                and amount_matches
            ):
                completion_notif = _complete_booking_in_tx(db, booking)
                completed_now = True

        if payment.worker_id is not None:
            notif = build_notification(
                db,
                payment.worker_id,
                "worker",
                "payment_received",
                "Payment verified via webhook 💰",
                f"The client paid {_fmt_price(payment.amount)} for your job.",
            )
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            return {"status": "duplicate", "event": event_type}

        if notif is not None:
            publish_notification(db, notif, "worker")
        if completion_notif is not None:
            publish_notification(db, completion_notif, "worker")
        if payment.worker_id is not None:
            emit_to_user(
                payment.worker_id,
                "payment_received",
                {
                    "booking_id": payment.booking_id,
                    "payment_id": payment.id,
                    "amount": float(_to_decimal(payment.amount)),
                    "timestamp": datetime.utcnow().isoformat(),
                },
                role="worker",
            )
            if completed_now and booking is not None:
                emit_to_user(
                    payment.worker_id,
                    "booking_status_changed",
                    {
                        "booking_id": booking.id,
                        "status": booking.status,
                        "estimated_price": float(booking.estimated_price) if booking.estimated_price is not None else None,
                        "final_price": float(booking.final_price) if booking.final_price is not None else None,
                        "price_proposed_by": booking.price_proposed_by,
                        "timestamp": datetime.utcnow().isoformat(),
                    },
                    role="worker",
                )
        return {"status": "ok", "event": event_type}

    if event_type == "payment.failed":
        payload_data = event_data.get("payload", {}) or {}
        payment_entity = (payload_data.get("payment") or {}).get("entity") or {}
        order_id = (payment_entity.get("order_id") or "").strip()
        if order_id:
            payment = (
                db.query(models.Payment)
                .filter(models.Payment.razorpay_order_id == order_id)
                .with_for_update()
                .first()
            )
            if payment is not None and payment.payment_status != "paid":
                payment.payment_status = "failed"
        db.commit()
        return {"status": "ok", "event": event_type}

    db.commit()
    return {"status": "ok", "event": event_type}


@router.patch("/{booking_id}/proof", response_model=schemas.PaymentResponse)
@limiter.limit("10/minute")
def upload_payment_proof(
    request: Request,
    booking_id: int,
    payload: schemas.PaymentProofRequest,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Attach optional payment receipt screenshot(s) AFTER Razorpay payment has
    been verified server-side. Does NOT gate completion or reviews."""
    booking = _load_booking(db, booking_id)
    _assert_client(booking, current)

    payment = _paid_payment(db, booking_id)
    if payment is None:
        raise HTTPException(status_code=400, detail="Payment must be verified before uploading receipt proof")

    urls: List[str] = []
    if payload.payment_proof_images:
        urls = list(payload.payment_proof_images)
    elif payload.payment_proof_image:
        urls = [payload.payment_proof_image]

    if not urls:
        raise HTTPException(status_code=400, detail="Provide at least one http(s) receipt URL")

    serialized = urls[0] if len(urls) == 1 else json.dumps(urls)
    if len(serialized) > 1000:
        raise HTTPException(status_code=400, detail="Payment proof payload exceeds maximum length")

    payment.payment_proof_image = serialized
    db.commit()
    db.refresh(payment)
    return payment


@router.get("/booking/{booking_id}", response_model=Optional[schemas.PaymentResponse])
@limiter.limit("30/minute")
def booking_payment(
    request: Request,
    booking_id: int,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Latest payment state for a booking (either participant) — the client
    screen uses it to swap Pay/Rate buttons, the worker screen for the Paid
    badge. Null when no payment was ever opened."""
    booking = db.query(models.Booking).filter(models.Booking.id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    _assert_participant(booking, current)

    payment = (
        db.query(models.Payment)
        .filter(models.Payment.booking_id == booking_id)
        .order_by(
            # 'paid' first so a paid row always wins over stale open ones,
            # then newest.
            models.Payment.payment_status != "paid",
            models.Payment.id.desc(),
        )
        .first()
    )
    return payment


# ── Worker Earnings Summary ───────────────────────────────────────────────────

def _worker_balances(db: Session, worker_id: int) -> Dict[str, Decimal]:
    total_received = _to_decimal(
        db.query(func.coalesce(func.sum(models.Payment.amount), 0))
        .filter(
            models.Payment.worker_id == worker_id,
            models.Payment.payment_status == "paid",
        )
        .scalar() or 0
    )
    completed_earnings = _to_decimal(
        db.query(func.coalesce(func.sum(models.Payment.amount), 0))
        .join(models.Booking, models.Payment.booking_id == models.Booking.id)
        .filter(
            models.Payment.worker_id == worker_id,
            models.Payment.payment_status == "paid",
            models.Booking.status == "completed",
        )
        .scalar() or 0
    )
    pending_earnings = max(Decimal("0.00"), total_received - completed_earnings)
    withdrawn_amount = _to_decimal(
        db.query(func.coalesce(func.sum(models.WithdrawalRequest.amount), 0))
        .filter(
            models.WithdrawalRequest.worker_id == worker_id,
            models.WithdrawalRequest.status == "success",
        )
        .scalar() or 0
    )
    pending_withdrawals = _to_decimal(
        db.query(func.coalesce(func.sum(models.WithdrawalRequest.amount), 0))
        .filter(
            models.WithdrawalRequest.worker_id == worker_id,
            models.WithdrawalRequest.status == "pending",
        )
        .scalar() or 0
    )
    available_balance = max(Decimal("0.00"), total_received - withdrawn_amount - pending_withdrawals)
    return {
        "total_received": total_received,
        "completed_earnings": completed_earnings,
        "pending_earnings": pending_earnings,
        "withdrawn_amount": withdrawn_amount,
        "pending_withdrawals": pending_withdrawals,
        "available_balance": available_balance,
    }


@router.get("/worker/summary", response_model=schemas.WorkerEarningsSummaryResponse)
@limiter.limit("30/minute")
def worker_earnings_summary(
    request: Request,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Single SQL-aggregated earnings endpoint for workers — avoids the old
    20-booking truncation and N+1 per-booking payment fetches."""
    if current.get("role") != "worker":
        raise HTTPException(status_code=403, detail="Only workers can view worker earnings")
    worker_id = _current_user_id(current)
    bals = _worker_balances(db, worker_id)
    total_count = (
        db.query(func.count(models.Payment.id))
        .filter(
            models.Payment.worker_id == worker_id,
            models.Payment.payment_status == "paid",
        )
        .scalar() or 0
    )
    rows = (
        db.query(models.Payment)
        .options(joinedload(models.Payment.user), joinedload(models.Payment.booking))
        .filter(
            models.Payment.worker_id == worker_id,
            models.Payment.payment_status == "paid",
        )
        .order_by(models.Payment.paid_at.desc(), models.Payment.id.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    items = [
        schemas.WorkerPaymentHistoryItem(
            id=p.id,
            booking_id=p.booking_id,
            booking_status=p.booking.status if p.booking else None,
            amount=float(_to_decimal(p.amount)),
            payment_status=p.payment_status or "paid",
            payment_method=p.payment_method,
            razorpay_payment_id=p.razorpay_payment_id,
            paid_at=p.paid_at,
            created_at=p.created_at,
            payment_proof_image=p.payment_proof_image,
            client_name=(p.user.full_name if p.user and p.user.full_name else "Client"),
        )
        for p in rows
    ]
    return schemas.WorkerEarningsSummaryResponse(
        total_received=float(bals["total_received"]),
        completed_earnings=float(bals["completed_earnings"]),
        pending_earnings=float(bals["pending_earnings"]),
        withdrawn_amount=float(bals["withdrawn_amount"]),
        pending_withdrawals=float(bals["pending_withdrawals"]),
        available_balance=float(bals["available_balance"]),
        total_payments_count=int(total_count),
        payments=items,
    )


# ── Withdrawal Requests ────────────────────────────────────────────────────────

@router.post("/withdraw", response_model=schemas.WithdrawalRequestResponse)
@limiter.limit("5/minute")
def request_withdrawal(
    request: Request,
    payload: schemas.WithdrawRequestCreate,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Worker requests a withdrawal using Decimal balance validation, row
    locking, and a required saved bank account OR UPI ID."""
    if current.get("role") != "worker":
        raise HTTPException(status_code=403, detail="Only workers can request withdrawals")

    worker_id = _current_user_id(current)

    worker = db.query(models.Worker).filter(models.Worker.id == worker_id).with_for_update().first()
    if not worker:
        raise HTTPException(status_code=404, detail="Worker not found")

    bank_account = (
        db.query(models.WorkerBankAccount)
        .filter(models.WorkerBankAccount.worker_id == worker_id)
        .first()
    )
    has_bank = bool(bank_account and bank_account.account_number and bank_account.ifsc_code)
    has_upi = bool(bank_account and bank_account.upi_id)
    if not (has_bank or has_upi):
        raise HTTPException(
            status_code=400,
            detail="Add your bank account (with IFSC) or a valid UPI ID before requesting a withdrawal",
        )

    pending = db.query(models.WithdrawalRequest).filter(
        models.WithdrawalRequest.worker_id == worker_id,
        models.WithdrawalRequest.status == "pending",
    ).first()
    if pending is not None:
        raise HTTPException(
            status_code=409,
            detail="A withdrawal request is already pending. Wait for it to be processed.",
        )

    req_amount = _to_decimal(payload.amount)
    bals = _worker_balances(db, worker_id)
    available = bals["available_balance"]
    if req_amount > available:
        raise HTTPException(
            status_code=400,
            detail=f"Amount exceeds available balance of ₹{available:.2f}",
        )

    withdrawal = models.WithdrawalRequest(
        worker_id=worker_id,
        amount=req_amount,
        status="pending",
        requested_at=datetime.utcnow(),
    )
    db.add(withdrawal)
    db.flush()
    record_audit_log(
        db,
        action="worker.withdraw_request",
        actor_id=worker_id,
        actor_role="worker",
        description=f"Worker #{worker_id} requested withdrawal of ₹{req_amount:.2f}",
        resource_type="withdrawal",
        resource_id=withdrawal.id,
        result="success",
        request=request,
        details={"amount": float(req_amount)},
    )
    db.commit()
    db.refresh(withdrawal)
    return withdrawal


@router.get("/withdraw/history", response_model=List[schemas.WithdrawalRequestResponse])
@limiter.limit("30/minute")
def withdraw_history(
    request: Request,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Returns all withdrawal requests for the current worker, newest first."""
    if current.get("role") != "worker":
        raise HTTPException(status_code=403, detail="Only workers can view their withdrawal history")

    worker_id = _current_user_id(current)
    return (
        db.query(models.WithdrawalRequest)
        .filter(models.WithdrawalRequest.worker_id == worker_id)
        .order_by(models.WithdrawalRequest.requested_at.desc())
        .all()
    )


# ── Worker Bank Account ─────────────────────────────────────────────────────────

@router.get("/bank-account", response_model=Optional[schemas.WorkerBankAccountResponse])
@limiter.limit("30/minute")
def get_bank_account(
    request: Request,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Returns the worker's masked bank account / UPI details (never plaintext)."""
    if current.get("role") != "worker":
        raise HTTPException(status_code=403, detail="Only workers can view their bank details")

    worker_id = _current_user_id(current)
    bank_account = (
        db.query(models.WorkerBankAccount)
        .filter(models.WorkerBankAccount.worker_id == worker_id)
        .first()
    )
    if bank_account is None:
        return None
    return _serialize_bank_account(bank_account)


@router.put("/bank-account", response_model=schemas.WorkerBankAccountResponse)
@limiter.limit("5/minute")
def save_bank_account(
    request: Request,
    payload: schemas.WorkerBankAccountBase,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Upserts encrypted bank account / UPI details. Requires current_password
    re-authentication and valid bank+IFSC or UPI format."""
    if current.get("role") != "worker":
        raise HTTPException(status_code=403, detail="Only workers can save bank details")

    worker_id = _current_user_id(current)
    worker = db.query(models.Worker).filter(models.Worker.id == worker_id).first()
    if not worker:
        raise HTTPException(status_code=404, detail="Worker not found")

    if not payload.current_password or not verify_password(payload.current_password, worker.hashed_password or ""):
        raise HTTPException(
            status_code=403,
            detail="Enter your current password to update payout details",
        )

    bank_account = (
        db.query(models.WorkerBankAccount)
        .filter(models.WorkerBankAccount.worker_id == worker_id)
        .first()
    )

    has_new_bank = bool(payload.account_number and payload.ifsc_code)
    has_existing_bank = bool(bank_account and bank_account.account_number and (payload.ifsc_code or bank_account.ifsc_code))
    has_upi = bool(payload.upi_id)
    if payload.account_number and not payload.ifsc_code and not (bank_account and bank_account.ifsc_code):
        raise HTTPException(status_code=400, detail="IFSC code is required alongside a bank account number")
    if not (has_new_bank or has_existing_bank or has_upi):
        raise HTTPException(
            status_code=400,
            detail="Provide either a bank account number with IFSC code, or a valid UPI ID",
        )

    if bank_account is None:
        bank_account = models.WorkerBankAccount(worker_id=worker_id)
        db.add(bank_account)

    if payload.bank_name is not None:
        bank_account.bank_name = payload.bank_name.strip() or None
    if payload.account_holder_name is not None:
        bank_account.account_holder_name = payload.account_holder_name.strip() or None
    if payload.account_number is not None:
        bank_account.account_number = encrypt_secret_field(payload.account_number)
    if payload.ifsc_code is not None:
        bank_account.ifsc_code = payload.ifsc_code
    if payload.upi_id is not None:
        bank_account.upi_id = payload.upi_id
    bank_account.updated_at = datetime.utcnow()

    record_audit_log(
        db,
        action="worker.bank_update",
        actor_id=worker_id,
        actor_role="worker",
        description=f"Worker #{worker_id} updated payout bank/UPI details",
        resource_type="worker",
        resource_id=worker_id,
        result="success",
        request=request,
    )
    db.commit()
    db.refresh(bank_account)
    return _serialize_bank_account(bank_account)
