from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from typing import List, Dict, Any, Optional, Literal
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import func
from datetime import datetime, date, timedelta
from decimal import Decimal
import json
import database, models, schemas
from auth import get_current_user
from rate_limit import limiter
from booking_status import normalize_status
from socket_events import emit_to_user
from routers.notifications import build_notification, publish_notification
from services.otp import (
    decrypt_booking_otp,
    encrypt_booking_otp,
    generate_otp_code,
    generate_otp_salt,
    get_otp_expiry_minutes,
    get_otp_max_attempts,
    get_otp_resend_cooldown_seconds,
    hash_booking_otp,
    verify_booking_otp_hash,
)
from services.audit import record_audit_log

router = APIRouter()

# Allowed status transitions (strict sequential workflow):
#
#   pending -> upcoming              (worker accepts)
#   upcoming -> in_progress          (worker verifies booking-scoped Start OTP)
#   in_progress -> work_completed    (worker marks complete)
#   work_completed -> work_reported  (worker submits proof photos/note + final_price)
#   work_reported -> client_confirmed (customer shares Completion OTP; worker verifies it)
#   client_confirmed -> completed    (server verifies Razorpay payment via /verify or /webhook)
#   completed -> reviews enabled     (client & worker can submit ratings; reviews do NOT complete bookings)
#
# Legacy rows already in payment_completed / payment_proof_submitted
# remain readable and safely reviewable once a verified paid Payment exists.
_ALLOWED_TRANSITIONS = {
    "pending": {"upcoming", "rejected"},
    "upcoming": {"in_progress", "rejected", "not_completed_pending_review"},
    "in_progress": {"work_completed", "not_completed_pending_review"},
    "work_completed": {"work_reported", "rejected", "not_completed_pending_review"},
    "work_reported": {"client_confirmed", "unpaid", "not_completed_pending_review"},
    "not_completed_pending_review": {"not_completed"},
    "client_not_completed": set(),
    "client_confirmed": {"completed", "unpaid", "not_completed_pending_review"},
    "payment_completed": {"completed", "unpaid"},
    "payment_proof_submitted": {"completed", "unpaid"},
    "rated": {"completed"},
    "completed": set(),
    "rejected": set(),
    "unpaid": set(),
    "not_completed": set(),
}

# Sanity bounds for agreed prices (Numeric(10,2) would silently accept
# absurd values; a voice/typo input should not create a ₹99,999,999 job).
_MAX_PRICE = 10_000_000


def _check_price(value, field: str):
    if value is None:
        return
    # Zero is rejected alongside negatives: a ₹0 opening proposal would let
    # the negotiation start from a meaningless number.
    if value <= 0 or value > _MAX_PRICE:
        raise HTTPException(status_code=400, detail=f"{field} must be greater than 0 and below {_MAX_PRICE}")

_DAY_NAMES = {
    "monday": "monday", "mon": "monday",
    "tuesday": "tuesday", "tue": "tuesday", "tues": "tuesday",
    "wednesday": "wednesday", "wed": "wednesday",
    "thursday": "thursday", "thu": "thursday", "thur": "thursday", "thurs": "thursday",
    "friday": "friday", "fri": "friday",
    "saturday": "saturday", "sat": "saturday",
    "sunday": "sunday", "sun": "sunday",
}


def _validate_worker_bookable(db: Session, worker: models.Worker, booking: schemas.BookingCreate) -> None:
    """Reject bookings for workers who are offline, unavailable, or have no
    matching availability slot for the requested day/time."""
    if worker.availability is False:
        raise HTTPException(status_code=400, detail="This worker is not accepting new bookings")
    if worker.current_status == "offline":
        raise HTTPException(status_code=400, detail="This worker is currently offline")

    if booking.booking_date is None:
        return  # date-less requests are allowed; nothing to check against

    day = _DAY_NAMES.get(booking.booking_date.strftime("%A").lower())
    slots = (
        db.query(models.WorkerAvailability)
        .filter(models.WorkerAvailability.worker_id == worker.id)
        .all()
    )
    if not slots:
        return  # worker has not configured availability slots yet

    for slot in slots:
        if not slot.is_available:
            continue
        slot_day = _DAY_NAMES.get(str(slot.available_day or "").strip().lower())
        if slot_day != day:
            continue
        if booking.booking_time is None:
            return  # right day, no specific time requested
        if slot.start_time and booking.booking_time < slot.start_time:
            continue
        if slot.end_time and booking.booking_time > slot.end_time:
            continue
        return  # slot covers the requested day and time

    raise HTTPException(
        status_code=400,
        detail="Worker is not available at the requested date/time",
    )


def _current_user_id(current: Dict[str, Any]) -> int:
    try:
        return int(current["sub"])
    except (KeyError, ValueError, TypeError):
        raise HTTPException(status_code=401, detail="Invalid token payload")


def _assert_participant(booking: models.Booking, current: Dict[str, Any]) -> None:
    """Only the booking's client or worker may view/modify it."""
    uid = _current_user_id(current)
    role = current.get("role")
    if role == "worker":
        if booking.worker_id != uid:
            raise HTTPException(status_code=403, detail="Not your booking")
    elif role == "user":
        if booking.user_id != uid:
            raise HTTPException(status_code=403, detail="Not your booking")
    else:
        raise HTTPException(status_code=403, detail="Only booking participants can access this booking")


def complete_booking(db: Session, booking: models.Booking) -> Optional[models.Notification]:
    """Settle a job: status -> completed, final-price settle, job-history row,
    worker stat increments, and a queued notification for the worker — ALL in
    the CALLER's transaction (no commit here) so completion can't drift from
    its side effects.

    Authoritative completion runs inside the server-verified Razorpay payment
    transaction (POST /payments/verify or signed POST /payments/webhook in
    routers/payments.py). Posting a review never completes a booking."""
    booking.status = "completed"
    # Completing settles any dangling negotiation (legacy safety net — in the
    # payment chain the price is already locked by the work report).
    if booking.final_price is None and booking.estimated_price is not None:
        booking.final_price = booking.estimated_price
    booking.original_agreed_price = booking.estimated_price
    booking.proposed_final_price = None
    booking.price_approval_required = False

    # Skipped silently if an entry already exists (e.g. created manually via
    # /job-history/ or by a legacy completion).
    existing_history = (
        db.query(models.JobHistory)
        .filter(models.JobHistory.booking_id == booking.id)
        .first()
    )
    if existing_history is None:
        db.add(models.JobHistory(
            booking_id=booking.id,
            worker_id=booking.worker_id,
            user_id=booking.user_id,
            completed_at=datetime.utcnow(),
        ))
    # Atomic SQL increment — a read-modify-write here loses updates when two
    # bookings for the same worker complete concurrently. coalesce guards
    # legacy rows whose counters are NULL.
    db.query(models.Worker).filter(models.Worker.id == booking.worker_id).update(
        {
            "completed_jobs": func.coalesce(models.Worker.completed_jobs, 0) + 1,
            "total_jobs": func.coalesce(models.Worker.total_jobs, 0) + 1,
        },
        synchronize_session=False,
    )
    if booking.worker_id is None:
        return None
    return build_notification(
        db, booking.worker_id, "worker", "booking_completed",
        "Job completed 🎉",
        f"Payment for your {_job_label(booking)} job is verified and the booking is now complete. Reviews are enabled.",
    )


@router.post("/", response_model=schemas.BookingResponse)
@limiter.limit("20/minute")
def create_booking(
    request: Request,
    booking: schemas.BookingCreate,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Create a new booking. The client id always comes from the token.
    New bookings ALWAYS start as 'pending' — a client-supplied status is
    ignored so customers can't create bookings already marked completed."""
    if current.get("role", "user") != "user":
        raise HTTPException(status_code=403, detail="Only client accounts can create bookings")
    if not booking.worker_id:
        raise HTTPException(status_code=400, detail="worker_id is required")
    user_id = _current_user_id(current)

    worker = db.query(models.Worker).filter(models.Worker.id == booking.worker_id).first()
    if not worker or worker.is_active is False:
        raise HTTPException(status_code=404, detail="Worker not found")

    # Validate the service exists — an unchecked id would fail the FK on
    # commit and surface as an unhandled 500.
    if booking.service_id is not None:
        service = db.query(models.Service).filter(models.Service.id == booking.service_id).first()
        if service is None:
            raise HTTPException(status_code=404, detail="Service not found")
        # If the worker has configured their service list, the requested
        # service must be on it. (Workers without any links yet are not
        # blocked, so existing profiles keep working.)
        offers_any = (
            db.query(models.WorkerService.id)
            .filter(models.WorkerService.worker_id == worker.id)
            .first()
            is not None
        )
        if offers_any:
            offers_this = (
                db.query(models.WorkerService.id)
                .filter(
                    models.WorkerService.worker_id == worker.id,
                    models.WorkerService.service_id == booking.service_id,
                )
                .first()
                is not None
            )
            if not offers_this:
                raise HTTPException(status_code=400, detail="This worker does not offer the selected service")

    _check_price(booking.estimated_price, "estimated_price")

    if booking.booking_date is not None:
        now = datetime.utcnow()
        if booking.booking_date < now.date():
            raise HTTPException(status_code=400, detail="booking_date cannot be in the past")
        # Same-day booking with a time that has already passed is also invalid —
        # rejecting it here keeps clients from booking a slot that can no longer
        # be fulfilled.
        if booking.booking_date == now.date() and booking.booking_time is not None:
            try:
                slot_time = datetime.strptime(str(booking.booking_time)[:5], "%H:%M").time()
            except ValueError:
                slot_time = None
            if slot_time is not None and slot_time <= now.time():
                raise HTTPException(status_code=400, detail="booking_time cannot be in the past")

    _validate_worker_bookable(db, worker, booking)

    # Serialize creation per worker: take a row lock on the worker BEFORE the
    # double-booking check. Two concurrent POSTs for the same slot would
    # otherwise both see zero conflicts (check-then-insert race); the loser
    # blocks here until the winner commits, then re-reads and correctly 409s.
    # SQLite ignores FOR UPDATE, which is fine for its single-writer model.
    db.query(models.Worker).filter(models.Worker.id == booking.worker_id).with_for_update().first()

    # Reject double-booking the same worker at the same date/time.
    if booking.booking_date is not None:
        conflict_q = db.query(models.Booking.id).filter(
            models.Booking.worker_id == booking.worker_id,
            models.Booking.booking_date == booking.booking_date,
            models.Booking.status.in_(["pending", "upcoming", "in_progress", "job_started"]),
        )
        if booking.booking_time is not None:
            conflict_q = conflict_q.filter(models.Booking.booking_time == booking.booking_time)
        if conflict_q.first() is not None:
            raise HTTPException(
                status_code=409,
                detail="This worker already has a booking at the requested date/time",
            )

    status = "pending"

    new_booking = models.Booking(
        user_id=user_id,
        worker_id=booking.worker_id,
        service_id=booking.service_id,
        booking_date=booking.booking_date,
        booking_time=booking.booking_time,
        status=status,
        problem_description=booking.problem_description,
        estimated_price=booking.estimated_price,
        # A budget supplied at booking time is the client's opening proposal —
        # the worker can accept it outright via /accept-price.
        price_proposed_by="user" if booking.estimated_price is not None else None,
        customer_address=booking.customer_address,
        latitude=booking.latitude,
        longitude=booking.longitude,
        created_at=datetime.utcnow(),
    )
    db.add(new_booking)

    # Persist the request so an OFFLINE worker still sees it on next open —
    # the socket emit below only reaches currently-connected clients.
    job = (booking.problem_description or "").strip() or "a new job"
    notif_request = build_notification(
        db,
        booking.worker_id,
        "worker",
        "booking_request",
        "New booking request",
        f"New request: {job}",
    )

    db.flush()
    record_audit_log(
        db,
        action="booking.create",
        actor_id=user_id,
        actor_role="user",
        description=f"Customer #{user_id} created booking #{new_booking.id} for worker #{new_booking.worker_id}",
        resource_type="booking",
        resource_id=new_booking.id,
        result="success",
        request=request,
    )
    db.commit()
    db.refresh(new_booking)

    publish_notification(db, notif_request, "worker")

    # Realtime: notify the worker (best-effort; the DB row above is the source of truth).
    emit_to_user(new_booking.worker_id, "new_booking_request", {
        "booking_id": new_booking.id,
        "client_id": new_booking.user_id,
        "worker_id": new_booking.worker_id,
        "booking_date": str(new_booking.booking_date) if new_booking.booking_date else None,
        "booking_time": str(new_booking.booking_time) if new_booking.booking_time else None,
        "problem_description": new_booking.problem_description,
        "estimated_price": float(new_booking.estimated_price) if new_booking.estimated_price is not None else None,
        "status": new_booking.status,
        "timestamp": datetime.utcnow().isoformat(),
    }, role="worker")

    return new_booking


@router.get("/", response_model=List[schemas.BookingResponse])
@limiter.limit("60/minute")
def list_bookings(
    request: Request,
    status: Optional[str] = Query(None, description="Optional canonical status filter"),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """List the logged-in user's bookings (own as client, or assigned as worker).
    Scope always comes from the authenticated token — never a client-supplied id."""
    uid = _current_user_id(current)
    role = current.get("role")
    query = db.query(models.Booking).options(
        joinedload(models.Booking.user), joinedload(models.Booking.worker)
    )
    if role == "worker":
        query = query.filter(models.Booking.worker_id == uid)
    elif role == "user":
        query = query.filter(models.Booking.user_id == uid)
    else:
        raise HTTPException(status_code=403, detail="Only customer or worker accounts can list personal bookings")
    if status:
        norm = normalize_status(status)
        if norm is None:
            raise HTTPException(status_code=400, detail=f"Invalid status filter '{status}'")
        query = query.filter(models.Booking.status == norm)
    bookings = query.order_by(models.Booking.created_at.desc()).offset(skip).limit(limit).all()
    return bookings


@router.get("/{booking_id}", response_model=schemas.BookingResponse)
@limiter.limit("60/minute")
def get_booking(
    request: Request,
    booking_id: int,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Get a specific booking by ID (participants only)."""
    booking = db.query(models.Booking).options(
        joinedload(models.Booking.user), joinedload(models.Booking.worker)
    ).filter(models.Booking.id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    _assert_participant(booking, current)
    return booking


@router.put("/{booking_id}", response_model=schemas.BookingResponse)
@limiter.limit("20/minute")
def update_booking(
    request: Request,
    booking_id: int,
    booking_update: schemas.BookingUpdate,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Update a booking (partial update — participants only).

    Status changes must follow the lifecycle in shared/booking-status.json:
    pending -> upcoming -> in_progress -> work_completed -> work_reported ->
    client_confirmed -> completed, with rejection allowed before delivery. Only
    the worker may accept (pending -> upcoming); later stages use their
    dedicated workflow endpoints (/otp/request, /otp/verify, /complete,
    /work-report, /approve-final-price, /confirm-work).
    Completion is server-driven via verified Razorpay payment
    (POST /payments/verify or signed POST /payments/webhook), so PUT refuses
    in_progress, job_started, work_completed, work_reported, client_confirmed,
    and completed.
    Either participant may reject/cancel while the booking is pending, upcoming,
    or work_completed.
    final_price is never writable via PUT; estimated_price is worker-writable
    only while unagreed so a customer cannot rewrite the quoted price."""
    # with_for_update() takes a row lock so concurrent updates (e.g. the
    # client rejecting while the worker completes) can't both pass the
    # transition check. The SQLite dialect ignores the hint, which is fine
    # for single-writer dev databases.
    booking = (
        db.query(models.Booking)
        .filter(models.Booking.id == booking_id)
        .with_for_update()
        .first()
    )
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    _assert_participant(booking, current)

    uid = _current_user_id(current)
    is_worker_side = current.get("role") == "worker" and booking.worker_id == uid

    data = booking_update.model_dump(exclude_unset=True)
    # final_price is NEVER writable through generic PUT (only /accept-price
    # or /work-report may lock it).
    data.pop("final_price", None)
    if not is_worker_side:
        data.pop("estimated_price", None)
    elif booking.final_price is not None and "estimated_price" in data:
        raise HTTPException(
            status_code=400,
            detail="The price for this booking is already agreed and locked",
        )

    _check_price(data.get("estimated_price"), "estimated_price")

    current_status = normalize_status(booking.status) or "pending"

    # Terminal bookings are immutable (price rewrites, date changes, etc.).
    # This check MUST run before status handling: with "status" in the body
    # a same-status PUT would otherwise skip the guard and rewrite fields on
    # a finished job (e.g. {"status": "completed", "final_price": 999999}).
    if current_status in ("completed", "rejected", "unpaid", "not_completed", "client_not_completed", "not_completed_pending_review"):
        only_same_status = (
            set(data.keys()) == {"status"}
            and normalize_status(data.get("status")) == current_status
        )
        if data and not only_same_status:
            raise HTTPException(
                status_code=400,
                detail=f"This booking is {current_status} and can no longer be modified",
            )
        # Idempotent no-op (e.g. a retried completion request).
        return booking

    if "status" in data:
        normalized = normalize_status(data["status"])
        if normalized is None:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid status '{data['status']}'. See booking-status.json for the full list.",
            )
        if normalized != current_status:
            # Generic PUT may ONLY accept (pending -> upcoming, worker only)
            # or reject/cancel before delivery (pending/upcoming/work_completed).
            # Every other stage requires its dedicated endpoint so preconditions
            # (work report, client confirmation, verified Razorpay payment) can
            # never be bypassed.
            if normalized not in ("upcoming", "rejected"):
                raise HTTPException(
                    status_code=400,
                    detail=f"Status '{normalized}' cannot be set via PUT — use the dedicated workflow endpoint",
                )
            allowed = _ALLOWED_TRANSITIONS.get(current_status, set())
            if normalized not in allowed:
                raise HTTPException(
                    status_code=400,
                    detail=f"Cannot change status from '{current_status}' to '{normalized}'",
                )
            if normalized == "upcoming" and not is_worker_side:
                raise HTTPException(
                    status_code=403,
                    detail="Only the worker can accept a booking",
                )
        data["status"] = normalized

    # Reschedules must satisfy the same rules as a new booking — including
    # same-day past-time rejection.
    if ("booking_date" in data or "booking_time" in data) and booking.worker_id is not None:
        new_date = data.get("booking_date", booking.booking_date)
        new_time = data.get("booking_time", booking.booking_time)
        now = datetime.utcnow()
        if new_date is not None and new_date < now.date():
            raise HTTPException(status_code=400, detail="booking_date cannot be in the past")
        if new_date == now.date() and new_time is not None:
            try:
                slot_time = datetime.strptime(str(new_time)[:5], "%H:%M").time()
            except ValueError:
                slot_time = None
            if slot_time is not None and slot_time <= now.time():
                raise HTTPException(status_code=400, detail="booking_time cannot be in the past")
        worker_row = db.query(models.Worker).filter(models.Worker.id == booking.worker_id).first()
        if worker_row is not None:
            _validate_worker_bookable(
                db, worker_row,
                schemas.BookingCreate(
                    worker_id=booking.worker_id,
                    booking_date=new_date,
                    booking_time=new_time,
                ),
            )
        # Same double-booking rule as creation: another ACTIVE booking for
        # this worker at the target slot blocks the move (this booking itself
        # is excluded, so rescheduling within the same slot stays allowed).
        if new_date is not None:
            conflict_q = db.query(models.Booking.id).filter(
                models.Booking.worker_id == booking.worker_id,
                models.Booking.booking_date == new_date,
                models.Booking.status.in_(["pending", "upcoming", "in_progress", "job_started"]),
                models.Booking.id != booking.id,
            )
            if new_time is not None:
                conflict_q = conflict_q.filter(models.Booking.booking_time == new_time)
            if conflict_q.first() is not None:
                raise HTTPException(
                    status_code=409,
                    detail="This worker already has a booking at the requested date/time",
                )

    status_changed = data.get("status") is not None and data.get("status") != current_status

    # Persist a status-change notification for the OTHER participant in the
    # same transaction, so someone who was offline when the status flipped
    # still sees it in their inbox on next open (mirrors the price flow).
    status_notif = None
    status_notif_audience = None
    if status_changed:
        if is_worker_side:
            recipient_id, status_notif_audience = booking.user_id, "user"
        else:
            recipient_id, status_notif_audience = booking.worker_id, "worker"
        job = _job_label(booking)
        new_status = data["status"]
        if new_status == "upcoming":
            status_notif = build_notification(
                db, recipient_id, status_notif_audience, "booking_accepted",
                "Booking accepted ✓",
                f"Your {job} booking was accepted. Check the details and get ready.",
            )
        elif new_status == "rejected":
            declined_by_client = not is_worker_side
            status_notif = build_notification(
                db, recipient_id, status_notif_audience, "booking_declined",
                "Booking cancelled" if declined_by_client else "Booking declined",
                (
                    f"The client cancelled the {job} booking."
                    if declined_by_client
                    else f"Your request for {job} was declined by the worker."
                ),
            )

    for field, value in data.items():
        setattr(booking, field, value)

    if status_changed and data.get("status") == "rejected":
        _invalidate_booking_otps(db, booking.id)

    # A worker quote made via PUT is a proposal the client can accept via
    # /accept-price.
    if is_worker_side and "estimated_price" in data and booking.final_price is None:
        booking.price_proposed_by = "worker"

    if status_changed:
        record_audit_log(
            db,
            action=f"booking.status.{booking.status}",
            actor_id=uid,
            actor_role=current.get("role", "user"),
            description=f"{current.get('role', 'user').title()} #{uid} changed booking #{booking.id} status to {booking.status}",
            resource_type="booking",
            resource_id=booking.id,
            result="success",
            request=request,
        )
    db.commit()
    db.refresh(booking)

    if status_notif is not None:
        # Only reached after the commit landed, so the socket event can never
        # point at a notification row that was rolled back.
        publish_notification(db, status_notif, status_notif_audience)

    if not data:
        # Empty PUT: nothing changed, so don't spam the other participant.
        return booking

    # Realtime: notify the OTHER participant of the change (status and/or price).
    if is_worker_side:
        other_id, other_role = booking.user_id, "user"
    else:
        other_id, other_role = booking.worker_id, "worker"
    emit_to_user(other_id, "booking_status_changed", {
        "booking_id": booking.id,
        "status": booking.status,
        "estimated_price": float(booking.estimated_price) if booking.estimated_price is not None else None,
        "final_price": float(booking.final_price) if booking.final_price is not None else None,
        "price_proposed_by": booking.price_proposed_by,
        "updated_by": uid,
        "timestamp": datetime.utcnow().isoformat(),
    }, role=other_role)

    return booking


# ---------------------------------------------------------------------------
# Price negotiation
#
# The agreed-price flow: either side proposes a number (a worker quote or a
# client budget/counter), and the OTHER side accepts it. While negotiating,
# estimated_price holds the latest proposal and price_proposed_by says who
# made it. Acceptance copies it into final_price, which locks the price —
# after that neither side can change it through PUT or new proposals.
# ---------------------------------------------------------------------------

def _fmt_price(value) -> str:
    """₹500 not ₹500.00 — 'g' drops trailing zeros on floats and Decimals."""
    return f"₹{value:g}"


def _job_label(booking: models.Booking) -> str:
    return (booking.problem_description or "").strip() or "your job"


def _price_payload(booking: models.Booking, actor_uid: int) -> Dict[str, Any]:
    return {
        "booking_id": booking.id,
        "status": booking.status,
        "estimated_price": float(booking.estimated_price) if booking.estimated_price is not None else None,
        "final_price": float(booking.final_price) if booking.final_price is not None else None,
        "original_agreed_price": float(booking.original_agreed_price) if booking.original_agreed_price is not None else None,
        "proposed_final_price": float(booking.proposed_final_price) if booking.proposed_final_price is not None else None,
        "price_approval_required": bool(getattr(booking, "price_approval_required", False)),
        "price_proposed_by": booking.price_proposed_by,
        "started_at": booking.started_at.isoformat() if booking.started_at else None,
        "ended_at": booking.ended_at.isoformat() if booking.ended_at else None,
        "updated_by": actor_uid,
        "timestamp": datetime.utcnow().isoformat(),
    }


def _invalidate_booking_otps(
    db: Session,
    booking_id: int,
    phase: Optional[str] = None,
    now: Optional[datetime] = None,
) -> None:
    """Deactivate active OTP rows and wipe ciphertexts in the caller's tx."""
    ts = now or datetime.utcnow()
    q = db.query(models.BookingOTP).filter(
        models.BookingOTP.booking_id == booking_id,
        models.BookingOTP.is_active == True,  # noqa: E712
    )
    if phase is not None:
        q = q.filter(models.BookingOTP.phase == phase)
    q.update(
        {
            "is_active": False,
            "invalidated_at": ts,
            "otp_ciphertext": None,
        },
        synchronize_session=False,
    )
    db.flush()


def _notify_price_event(
    db: Session,
    booking: models.Booking,
    recipient_id: int,
    audience: str,  # 'user' | 'worker'
    kind: str,
    title: str,
    body: str,
) -> models.Notification:
    """Queue a price-flow notification in the same transaction as the price
    change. Returns the row so the caller can publish it (socket emit) after
    the commit lands."""
    return build_notification(db, recipient_id, audience, kind, title, body)


def _load_booking_for_update(db: Session, booking_id: int) -> models.Booking:
    booking = (
        db.query(models.Booking)
        .filter(models.Booking.id == booking_id)
        .with_for_update()
        .first()
    )
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    return booking


def _reject_if_terminal(booking: models.Booking) -> None:
    current_status = normalize_status(booking.status) or "pending"
    if current_status in ("completed", "rejected", "unpaid", "not_completed", "client_not_completed", "not_completed_pending_review"):
        raise HTTPException(
            status_code=400,
            detail=f"This booking is {current_status} and can no longer be modified",
        )


@router.post("/{booking_id}/propose-price", response_model=schemas.BookingResponse)
@limiter.limit("20/minute")
def propose_price(
    request: Request,
    booking_id: int,
    proposal: schemas.PriceProposal,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Put a number on the table — a worker quote or a client budget/counter.
    Either participant may propose; the other side accepts via /accept-price.
    Proposing is blocked once a price is agreed (final_price set)."""
    booking = _load_booking_for_update(db, booking_id)
    _assert_participant(booking, current)
    _reject_if_terminal(booking)

    uid = _current_user_id(current)
    is_worker_side = current.get("role") == "worker" and booking.worker_id == uid

    if booking.final_price is not None:
        raise HTTPException(
            status_code=400,
            detail="The price for this booking is already agreed and locked",
        )
    if booking.worker_id is None:
        raise HTTPException(status_code=400, detail="This booking has no worker to negotiate with")

    _check_price(proposal.amount, "amount")

    booking.estimated_price = proposal.amount
    booking.price_proposed_by = "worker" if is_worker_side else "user"

    job = _job_label(booking)
    amount = _fmt_price(proposal.amount)
    if is_worker_side:
        notif = _notify_price_event(
            db, booking, booking.user_id, "user", "price_proposed",
            "Worker shared a price quote",
            f"{amount} proposed for {job}. Open the booking to accept it or send a counter-offer.",
        )
        notif_audience = "user"
    else:
        notif = _notify_price_event(
            db, booking, booking.worker_id, "worker", "price_proposed",
            "New price proposal",
            f"The client proposed {amount} for {job}. Open the request to accept it or send a counter-offer.",
        )
        notif_audience = "worker"

    db.commit()
    db.refresh(booking)
    publish_notification(db, notif, notif_audience)

    other_id, other_role = (booking.user_id, "user") if is_worker_side else (booking.worker_id, "worker")
    emit_to_user(other_id, "booking_status_changed", _price_payload(booking, uid), role=other_role)

    return booking


@router.post("/{booking_id}/accept-price", response_model=schemas.BookingResponse)
@limiter.limit("20/minute")
def accept_price(
    request: Request,
    booking_id: int,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Accept the number currently on the table and lock it as the agreed
    price. Only the side that did NOT propose can accept — accepting your own
    proposal would let either side force an agreement. Re-accepting an already
    agreed price is an idempotent success (safe retry)."""
    booking = _load_booking_for_update(db, booking_id)
    _assert_participant(booking, current)

    uid = _current_user_id(current)
    is_worker_side = current.get("role") == "worker" and booking.worker_id == uid

    if booking.final_price is not None:
        # Already agreed — accept again is a no-op, not an error.
        return booking

    _reject_if_terminal(booking)

    if booking.estimated_price is None:
        raise HTTPException(
            status_code=400,
            detail="There is no price to accept yet — wait for a quote or propose one first",
        )

    # Legacy rows predate price_proposed_by; historically only workers could
    # set prices, so a NULL marker is treated as a worker quote.
    proposed_by = booking.price_proposed_by or "worker"
    my_side = "worker" if is_worker_side else "user"
    if proposed_by == my_side:
        raise HTTPException(
            status_code=400,
            detail="This is your own proposal — wait for the other side to accept it or send a counter-offer",
        )

    booking.final_price = booking.estimated_price
    booking.original_agreed_price = booking.estimated_price
    booking.proposed_final_price = None
    booking.price_approval_required = False

    amount = _fmt_price(booking.final_price)
    job = _job_label(booking)
    other_id, other_role = (booking.user_id, "user") if is_worker_side else (booking.worker_id, "worker")
    notif = _notify_price_event(
        db, booking, other_id, other_role, "price_agreed",
        f"Price agreed {amount} ✓",
        f"Both sides agreed on {amount} for {job}.",
    )

    db.commit()
    db.refresh(booking)

    publish_notification(db, notif, other_role)
    emit_to_user(other_id, "booking_status_changed", _price_payload(booking, uid), role=other_role)

    return booking


# ---------------------------------------------------------------------------
# Sequential work completion workflow (two-stage booking-scoped OTPs)
#
# Stage 2 — Start OTP (Worker Arrival):
#   POST /{booking_id}/otp/request { phase: "start" }       (worker only, status: upcoming)
#   GET  /{booking_id}/otp?phase=start                      (customer only, no-store)
#   POST /{booking_id}/otp/verify  { phase: "start", otp }  (worker only)
#   booking: upcoming -> in_progress, sets started_at
#
# Stage 4 — Worker Marks Complete + Proof Photos + Final Price:
#   POST /{booking_id}/complete (or /work-report)           (worker only, status: in_progress | work_completed)
#   Requires 1..5 proof photo URLs; preserves original agreed price; flags
#   price_approval_required if final_price differs from agreed price.
#   booking: in_progress -> work_completed -> work_reported (atomic)
#   Does NOT auto-generate Completion OTP — customer reviews proof first.
#
# Stage 5 — Completion OTP (Two-Party Handover):
#   POST /{booking_id}/approve-final-price { approved }     (customer only, if price differs)
#   POST /{booking_id}/otp/request { phase: "completion" }  (customer only — "Work Done · Give OTP", status: work_reported)
#   GET  /{booking_id}/otp?phase=completion                 (customer only, no-store — displays OTP to share with worker)
#   POST /{booking_id}/otp/verify { phase: "completion", otp } (assigned worker only — enters OTP shared by customer)
#   or POST /{booking_id}/confirm-work { otp }              (assigned worker only)
#   booking: work_reported -> client_confirmed, sets ended_at
#
# Stage 6 — Client Pay (/payments/order + /payments/verify or signed /payments/webhook):
#   booking: client_confirmed -> completed (authoritative via complete_booking)
#   enables mutual reviews (reviews NEVER complete a booking)
# ---------------------------------------------------------------------------

_OTP_PHASE_REQUIRED_STATUS = {
    "start": "upcoming",
    "completion": "work_reported",
}


def _to_money(value) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"))


def _issue_booking_otp(
    db: Session,
    booking: models.Booking,
    phase: str,
    requested_by_worker_id: Optional[int],
    now: datetime,
    enforce_cooldown: bool = True,
) -> tuple:
    """Create a fresh booking-scoped OTP in the caller's transaction.

    Returns (expires_at, max_attempts, notification_row). Never returns or logs
    the plaintext OTP — the associated customer reads it via GET /otp."""
    cooldown_s = get_otp_resend_cooldown_seconds()
    if enforce_cooldown and cooldown_s > 0:
        latest = (
            db.query(models.BookingOTP)
            .filter(
                models.BookingOTP.booking_id == booking.id,
                models.BookingOTP.phase == phase,
            )
            .order_by(models.BookingOTP.id.desc())
            .first()
        )
        if latest is not None and latest.created_at is not None:
            elapsed = (now - latest.created_at).total_seconds()
            if elapsed < cooldown_s:
                remaining = int(cooldown_s - elapsed) + 1
                raise HTTPException(
                    status_code=429,
                    detail=f"Please wait {remaining} seconds before requesting another OTP",
                )

    expiry_minutes = get_otp_expiry_minutes()
    max_attempts = get_otp_max_attempts()
    expires_at = now + timedelta(minutes=expiry_minutes)

    _invalidate_booking_otps(db, booking.id, phase=phase, now=now)

    otp_code = generate_otp_code()
    salt = generate_otp_salt()
    otp_hash = hash_booking_otp(booking.id, phase, salt, otp_code)
    otp_ciphertext = encrypt_booking_otp(otp_code)

    db.add(models.BookingOTP(
        booking_id=booking.id,
        phase=phase,
        otp_hash=otp_hash,
        otp_salt=salt,
        otp_ciphertext=otp_ciphertext,
        expires_at=expires_at,
        attempts=0,
        max_attempts=max_attempts,
        is_active=True,
        requested_by_worker_id=requested_by_worker_id,
        created_at=now,
    ))

    job = _job_label(booking)
    if phase == "start":
        worker_row = (
            db.query(models.Worker).filter(models.Worker.id == requested_by_worker_id).first()
            if requested_by_worker_id is not None
            else None
        )
        worker_name = worker_row.full_name if worker_row and worker_row.full_name else "Your worker"
        notif = build_notification(
            db,
            booking.user_id,
            "user",
            "start_otp_requested",
            "Start OTP ready",
            f"{worker_name} reached your location for {job}. Open My Bookings to view the Start OTP and share it with the worker.",
        )
    else:
        notif = build_notification(
            db,
            booking.worker_id,
            "worker",
            "completion_otp_requested",
            "Completion OTP ready — enter code",
            f"The customer reviewed proof for {job} and generated the Completion OTP. Ask the customer for the 6-digit code and enter it in My Requests to confirm.",
        )

    return expires_at, max_attempts, notif


def _verify_booking_otp_in_tx(
    db: Session,
    booking: models.Booking,
    phase: str,
    otp_code: str,
    actor_uid: int,
    actor_role: str,
    approve_price_change: Optional[bool] = None,
) -> models.Booking:
    """Validate and consume a booking-scoped Start or Completion OTP atomically.

    Strict role & phase separation:
      - 'start': assigned worker only, status must be 'upcoming' -> 'in_progress'
      - 'completion': assigned worker only (enters OTP given by customer after
        proof review), status must be 'work_reported' (with existing WorkReport
        and no pending price change) -> 'client_confirmed'
    """
    current_status = normalize_status(booking.status) or "pending"
    required_status = _OTP_PHASE_REQUIRED_STATUS[phase]

    if phase == "start":
        if actor_role != "worker" or booking.worker_id != actor_uid:
            raise HTTPException(
                status_code=403,
                detail="Only the assigned worker can verify the Start OTP",
            )
        if current_status != required_status:
            raise HTTPException(
                status_code=400,
                detail="Start OTP can only be verified for an accepted (upcoming) booking",
            )
    else:
        if actor_role != "worker" or booking.worker_id != actor_uid:
            raise HTTPException(
                status_code=403,
                detail="Only the assigned worker can verify the Completion OTP shared by the customer",
            )
        if current_status != required_status:
            raise HTTPException(
                status_code=400,
                detail="Completion OTP can only be verified after the worker submits completion proof",
            )
        report = (
            db.query(models.WorkReport)
            .filter(models.WorkReport.booking_id == booking.id)
            .first()
        )
        if report is None:
            raise HTTPException(
                status_code=400,
                detail="No work report found — completion proof is required before confirming",
            )
        if getattr(booking, "price_approval_required", False):
            raise HTTPException(
                status_code=400,
                detail="Waiting for the customer to approve or decline the proposed final price before verifying completion",
            )

    otp_row = (
        db.query(models.BookingOTP)
        .filter(
            models.BookingOTP.booking_id == booking.id,
            models.BookingOTP.phase == phase,
            models.BookingOTP.is_active == True,  # noqa: E712
        )
        .with_for_update()
        .first()
    )
    if otp_row is None:
        raise HTTPException(
            status_code=400,
            detail=f"No active {phase} OTP found — request a new OTP first",
        )

    now = datetime.utcnow()
    if otp_row.consumed_at is not None or otp_row.invalidated_at is not None:
        otp_row.is_active = False
        otp_row.otp_ciphertext = None
        db.commit()
        raise HTTPException(
            status_code=400,
            detail="This OTP is no longer active — request a new OTP",
        )

    if otp_row.expires_at <= now:
        otp_row.is_active = False
        otp_row.invalidated_at = now
        otp_row.otp_ciphertext = None
        db.commit()
        raise HTTPException(
            status_code=400,
            detail="This OTP has expired — request a new OTP",
        )

    if otp_row.attempts >= otp_row.max_attempts:
        otp_row.is_active = False
        otp_row.invalidated_at = now
        otp_row.otp_ciphertext = None
        db.commit()
        raise HTTPException(
            status_code=429,
            detail="Maximum verification attempts reached — request a new OTP",
        )

    if not verify_booking_otp_hash(booking.id, phase, otp_row.otp_salt, otp_code, otp_row.otp_hash):
        otp_row.attempts += 1
        remaining = max(0, otp_row.max_attempts - otp_row.attempts)
        if remaining == 0:
            otp_row.is_active = False
            otp_row.invalidated_at = now
            otp_row.otp_ciphertext = None
            db.commit()
            raise HTTPException(
                status_code=429,
                detail="Maximum verification attempts reached — this OTP has been invalidated. Request a new OTP.",
            )
        db.commit()
        raise HTTPException(
            status_code=400,
            detail=f"Invalid OTP. {remaining} attempt{'s' if remaining != 1 else ''} remaining.",
        )

    otp_row.attempts += 1
    otp_row.is_active = False
    otp_row.verified_at = now
    otp_row.consumed_at = now
    otp_row.otp_ciphertext = None

    job = _job_label(booking)
    if phase == "start":
        booking.status = "in_progress"
        booking.started_at = now
        worker_row = db.query(models.Worker).filter(models.Worker.id == actor_uid).first()
        worker_name = worker_row.full_name if worker_row and worker_row.full_name else "The worker"
        recipient_id, recipient_role = booking.user_id, "user"
        notif = build_notification(
            db,
            recipient_id,
            recipient_role,
            "job_started",
            "Work in progress ✓",
            f"{worker_name} verified the Start OTP and started your {job} job.",
        )
    else:
        booking.status = "client_confirmed"
        booking.ended_at = now
        worker_row = db.query(models.Worker).filter(models.Worker.id == actor_uid).first()
        worker_name = worker_row.full_name if worker_row and worker_row.full_name else "The worker"
        recipient_id, recipient_role = booking.user_id, "user"
        notif = build_notification(
            db,
            recipient_id,
            recipient_role,
            "work_confirmed_by_client",
            "Work confirmed ✓ Proceed to payment",
            f"{worker_name} verified the Completion OTP for {job}. Complete payment of {_fmt_price(booking.final_price)} to finish and unlock reviews.",
        )

    record_audit_log(
        db, action=f"booking.{phase}_verified",
        actor_id=actor_uid, actor_role=actor_role,
        resource_type="booking", resource_id=booking.id,
    )
    db.commit()
    db.refresh(booking)

    if notif is not None and recipient_id is not None:
        publish_notification(db, notif, recipient_role)
    if recipient_id is not None:
        emit_to_user(recipient_id, "booking_status_changed", _price_payload(booking, actor_uid), role=recipient_role)
    return booking


@router.post("/{booking_id}/otp/request", response_model=schemas.BookingOTPRequestResponse)
@limiter.limit("5/minute")
def request_booking_otp(
    request: Request,
    booking_id: int,
    payload: schemas.BookingOTPRequest,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Generate a booking-scoped 6-digit Start or Completion OTP.

      - phase='start': assigned worker only (Reached Customer), status must be 'upcoming'.
      - phase='completion': associated customer only (Work Done · Give OTP after inspecting proof),
        status must be 'work_reported' with an existing work report and no pending price decision.

    Plaintext OTPs are never returned to callers, stored in DB, included in
    notifications, emitted via Socket.IO, or logged."""
    booking = _load_booking_for_update(db, booking_id)
    uid = _current_user_id(current)
    role = current.get("role", "user")
    phase = payload.phase
    current_status = normalize_status(booking.status) or "pending"

    if phase == "start":
        if role != "worker" or booking.worker_id != uid:
            raise HTTPException(
                status_code=403,
                detail="Only the assigned worker can request the Start OTP",
            )
        if current_status != "upcoming":
            raise HTTPException(
                status_code=400,
                detail="Start OTP can only be requested for an accepted (upcoming) booking",
            )
    else:
        if current.get("role") != "user" or booking.user_id != uid:
            raise HTTPException(
                status_code=403,
                detail="Only the customer of this booking can generate the Completion OTP",
            )
        if current_status != "work_reported":
            raise HTTPException(
                status_code=400,
                detail="Completion OTP is only available after the worker submits completion proof",
            )
        report = (
            db.query(models.WorkReport)
            .filter(models.WorkReport.booking_id == booking.id)
            .first()
        )
        if report is None:
            raise HTTPException(
                status_code=400,
                detail="No work report found — completion proof is required before generating the Completion OTP",
            )
        if getattr(booking, "price_approval_required", False):
            raise HTTPException(
                status_code=400,
                detail="Please approve or decline the proposed final price before generating the Completion OTP",
            )

    now = datetime.utcnow()
    expires_at, max_attempts, notif = _issue_booking_otp(
        db,
        booking,
        phase=phase,
        requested_by_worker_id=uid if phase == "start" else None,
        now=now,
        enforce_cooldown=True,
    )
    record_audit_log(
        db, action=f"booking.{phase}_requested",
        actor_id=uid, actor_role=role,
        resource_type="booking", resource_id=booking.id,
    )
    db.commit()

    notif_audience = "user" if phase == "start" else "worker"
    publish_notification(db, notif, notif_audience)
    # Never include the OTP code in Socket.IO events — customer fetches via GET /otp.
    event_payload = {
        "booking_id": booking.id,
        "phase": phase,
        "expires_at": expires_at.isoformat(),
        "timestamp": now.isoformat(),
    }
    emit_to_user(booking.user_id, "booking_otp_requested", event_payload, role="user")
    if phase == "completion" and booking.worker_id is not None:
        emit_to_user(booking.worker_id, "booking_otp_requested", event_payload, role="worker")

    msg = (
        "Start OTP sent to the customer. Ask the customer for the 6-digit code to begin work."
        if phase == "start"
        else "Completion OTP generated. Share this 6-digit code with the worker so they can verify and complete the job."
    )
    return schemas.BookingOTPRequestResponse(
        booking_id=booking.id,
        phase=phase,
        expires_at=expires_at,
        max_attempts=max_attempts,
        status="active",
        message=msg,
    )


@router.get("/{booking_id}/otp", response_model=Optional[schemas.BookingOTPCustomerResponse])
@limiter.limit("20/minute")
def get_active_booking_otp(
    request: Request,
    response: Response,
    booking_id: int,
    phase: Optional[Literal["start", "completion"]] = Query(None),
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Retrieve the active Start or Completion OTP for a booking (CUSTOMER ONLY).

    Workers (even the assigned worker) and unrelated users receive 403.
    Returns null when no active, unexpired OTP exists for the requested phase."""
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    response.headers["Pragma"] = "no-cache"

    booking = db.query(models.Booking).filter(models.Booking.id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    uid = _current_user_id(current)
    if current.get("role") != "user" or booking.user_id != uid:
        raise HTTPException(
            status_code=403,
            detail="Only the customer of this booking can view the OTP",
        )

    current_status = normalize_status(booking.status) or "pending"
    target_phase = phase
    if target_phase is None:
        if current_status == "upcoming":
            target_phase = "start"
        elif current_status == "work_reported":
            target_phase = "completion"
        else:
            return None

    if _OTP_PHASE_REQUIRED_STATUS[target_phase] != current_status:
        return None

    otp_row = (
        db.query(models.BookingOTP)
        .filter(
            models.BookingOTP.booking_id == booking.id,
            models.BookingOTP.phase == target_phase,
            models.BookingOTP.is_active == True,  # noqa: E712
        )
        .with_for_update()
        .first()
    )
    if otp_row is None:
        return None

    now = datetime.utcnow()
    if (
        otp_row.consumed_at is not None
        or otp_row.invalidated_at is not None
        or otp_row.expires_at <= now
        or otp_row.attempts >= otp_row.max_attempts
        or not otp_row.otp_ciphertext
    ):
        otp_row.is_active = False
        if otp_row.invalidated_at is None:
            otp_row.invalidated_at = now
        otp_row.otp_ciphertext = None
        db.commit()
        return None

    otp_code = decrypt_booking_otp(otp_row.otp_ciphertext)
    if not otp_code:
        otp_row.is_active = False
        otp_row.invalidated_at = now
        otp_row.otp_ciphertext = None
        db.commit()
        return None

    return schemas.BookingOTPCustomerResponse(
        booking_id=booking.id,
        phase=target_phase,
        otp=otp_code,
        expires_at=otp_row.expires_at,
        attempts=otp_row.attempts,
        max_attempts=otp_row.max_attempts,
        attempts_remaining=max(0, otp_row.max_attempts - otp_row.attempts),
    )


@router.post("/{booking_id}/otp/verify", response_model=schemas.BookingResponse)
@limiter.limit("10/minute")
def verify_booking_otp(
    request: Request,
    booking_id: int,
    payload: schemas.BookingOTPVerifyRequest,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Verify a booking-scoped Start OTP or Completion OTP (assigned worker only)."""
    booking = _load_booking_for_update(db, booking_id)
    uid = _current_user_id(current)
    role = current.get("role", "user")
    return _verify_booking_otp_in_tx(
        db,
        booking,
        phase=payload.phase,
        otp_code=payload.otp,
        actor_uid=uid,
        actor_role=role,
        approve_price_change=payload.approve_price_change,
    )


def _parse_report_images(raw: Optional[str]) -> List[str]:
    """images is stored as a JSON array of URLs; corrupt values degrade to
    an empty list instead of breaking the response."""
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except Exception:
        return []
    return [str(u) for u in parsed] if isinstance(parsed, list) else []


def _report_dict(r: models.WorkReport) -> Dict[str, Any]:
    return {
        "id": r.id,
        "booking_id": r.booking_id,
        "worker_id": r.worker_id,
        "user_id": r.user_id,
        "note": r.note,
        "images": _parse_report_images(r.images),
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


def _validate_proof_urls(booking_id: int, raw_images: Optional[List[str]]) -> List[str]:
    image_urls = [u.strip() for u in (raw_images or []) if u and u.strip()]
    if len(image_urls) == 0:
        raise HTTPException(
            status_code=400,
            detail="At least one work-proof photo is required to complete the job",
        )
    if len(image_urls) > 5:
        raise HTTPException(status_code=400, detail="A work report can include at most 5 images")
    for u in image_urls:
        lower = u.lower()
        if not lower.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail="Each work report image must be an http(s) URL")
        if "/work_proof/" in lower and f"/work_proof/{booking_id}/" not in lower:
            raise HTTPException(
                status_code=403,
                detail="Proof photo does not belong to this booking",
            )
    return image_urls


def _submit_completion_report(
    booking: models.Booking,
    payload: schemas.WorkReportCreate,
    uid: int,
    db: Session,
) -> Dict[str, Any]:
    current_status = normalize_status(booking.status) or "pending"
    if current_status not in ("in_progress", "work_completed"):
        raise HTTPException(
            status_code=400,
            detail="Start OTP must be verified before marking the job complete and submitting proof",
        )

    existing = (
        db.query(models.WorkReport)
        .filter(models.WorkReport.booking_id == booking.id)
        .first()
    )
    if existing is not None:
        raise HTTPException(status_code=409, detail="A work report was already submitted for this booking")

    image_urls = _validate_proof_urls(booking.id, payload.images)

    # Preserve original agreed price; never silently overwrite it on mismatch.
    price_changed = False
    if booking.final_price is None:
        if payload.final_price is None:
            raise HTTPException(
                status_code=400,
                detail="final_price is required — the price was not agreed yet, so set the amount to be paid",
            )
        _check_price(payload.final_price, "final_price")
        booking.final_price = payload.final_price
        booking.original_agreed_price = payload.final_price
        booking.proposed_final_price = None
        booking.price_approval_required = False
    elif payload.final_price is not None:
        _check_price(payload.final_price, "final_price")
        if _to_money(payload.final_price) != _to_money(booking.final_price):
            if booking.original_agreed_price is None:
                booking.original_agreed_price = booking.final_price
            booking.proposed_final_price = payload.final_price
            booking.price_approval_required = True
            price_changed = True
        else:
            if booking.original_agreed_price is None:
                booking.original_agreed_price = booking.final_price
            booking.proposed_final_price = None
            booking.price_approval_required = False
    elif booking.original_agreed_price is None:
        booking.original_agreed_price = booking.final_price

    note = (payload.note or "").strip() or None
    now = datetime.utcnow()

    # Transition atomically: in_progress -> work_completed -> work_reported
    if current_status == "in_progress":
        booking.status = "work_completed"

    report = models.WorkReport(
        booking_id=booking.id,
        worker_id=uid,
        user_id=booking.user_id,
        note=note,
        images=json.dumps(image_urls),
        created_at=now,
    )
    db.add(report)
    booking.status = "work_reported"

    worker_row = db.query(models.Worker).filter(models.Worker.id == uid).first()
    worker_name = worker_row.full_name if worker_row and worker_row.full_name else "The worker"
    job = _job_label(booking)
    price_note = (
        f" Proposed final price {_fmt_price(booking.proposed_final_price)} differs from agreed "
        f"{_fmt_price(booking.original_agreed_price)} and needs your approval."
        if price_changed
        else ""
    )
    report_notif = build_notification(
        db,
        booking.user_id,
        "user",
        "work_report_submitted",
        "Work completed — review proof & give OTP",
        f"{worker_name} submitted completion proof for {job}.{price_note} "
        "Open My Bookings to inspect the photos, then tap Work Done · Give OTP to share the Completion OTP with the worker.",
    )

    try:
        db.flush()
    except Exception:
        db.rollback()
        raise HTTPException(status_code=409, detail="A work report was already submitted for this booking")
    db.commit()
    db.refresh(report)

    publish_notification(db, report_notif, "user")
    emit_to_user(booking.user_id, "booking_status_changed", _price_payload(booking, uid), role="user")
    return _report_dict(report)


@router.post("/{booking_id}/mark-work-complete", response_model=schemas.BookingResponse)
@limiter.limit("10/minute")
def mark_work_complete(
    request: Request,
    booking_id: int,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Mark an in-progress booking as work_completed (assigned worker only).

    Requires Start OTP to have been verified first (status == 'in_progress').
    Workers must still submit work-proof photos and final price via /complete
    or /work-report before the customer receives the Completion OTP."""
    booking = _load_booking_for_update(db, booking_id)
    uid = _current_user_id(current)
    if current.get("role") != "worker" or booking.worker_id != uid:
        raise HTTPException(status_code=403, detail="Only the worker can mark their work as complete")

    current_status = normalize_status(booking.status) or "pending"
    if current_status != "in_progress":
        raise HTTPException(
            status_code=400,
            detail="Start OTP verification is required before marking work as complete",
        )

    booking.status = "work_completed"

    worker_row = db.query(models.Worker).filter(models.Worker.id == uid).first()
    worker_name = worker_row.full_name if worker_row and worker_row.full_name else "The worker"
    notif = build_notification(
        db,
        booking.user_id,
        "user",
        "work_marked_complete",
        "Work marked as complete ✓",
        f"{worker_name} marked your {_job_label(booking)} job as complete. Proof photos will be submitted shortly.",
    )

    db.commit()
    db.refresh(booking)

    publish_notification(db, notif, "user")
    emit_to_user(booking.user_id, "booking_status_changed", _price_payload(booking, uid), role="user")
    return booking


@router.post("/{booking_id}/complete", response_model=schemas.WorkReportResponse)
@limiter.limit("10/minute")
def complete_work_with_proof(
    request: Request,
    booking_id: int,
    payload: schemas.WorkReportCreate,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Stage 4: Worker submits proof photos and final price.
    Atomically transitions in_progress -> work_completed -> work_reported.
    The customer inspects proof and taps Work Done · Give OTP to generate the
    separate Completion OTP."""
    booking = _load_booking_for_update(db, booking_id)
    uid = _current_user_id(current)
    if current.get("role") != "worker" or booking.worker_id != uid:
        raise HTTPException(status_code=403, detail="Only the worker of this booking can complete the job")
    return _submit_completion_report(booking, payload, uid, db)


@router.post("/{booking_id}/work-report", response_model=schemas.WorkReportResponse)
@limiter.limit("10/minute")
def submit_work_report(
    request: Request,
    booking_id: int,
    payload: schemas.WorkReportCreate,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Submit completion proof photos and final price (in_progress or work_completed -> work_reported).
    The customer generates the separate Completion OTP after reviewing proof."""
    booking = _load_booking_for_update(db, booking_id)
    uid = _current_user_id(current)
    if current.get("role") != "worker" or booking.worker_id != uid:
        raise HTTPException(status_code=403, detail="Only the worker of this booking can submit the work report")
    return _submit_completion_report(booking, payload, uid, db)


@router.get("/{booking_id}/work-report", response_model=schemas.WorkReportResponse)
@limiter.limit("60/minute")
def get_work_report(
    request: Request,
    booking_id: int,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """The work report for a booking (participants only)."""
    booking = db.query(models.Booking).filter(models.Booking.id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")
    _assert_participant(booking, current)
    report = (
        db.query(models.WorkReport)
        .filter(models.WorkReport.booking_id == booking_id)
        .first()
    )
    if report is None:
        raise HTTPException(status_code=404, detail="No work report for this booking yet")
    return _report_dict(report)


@router.post("/{booking_id}/approve-final-price", response_model=schemas.BookingResponse)
@limiter.limit("10/minute")
def approve_final_price(
    request: Request,
    booking_id: int,
    payload: schemas.ApproveFinalPriceRequest,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Customer explicitly approves or declines a worker-proposed final price
    that differs from the original agreed price."""
    booking = _load_booking_for_update(db, booking_id)
    uid = _current_user_id(current)
    if current.get("role") != "user" or booking.user_id != uid:
        raise HTTPException(status_code=403, detail="Only the customer can approve or decline the final price")

    if normalize_status(booking.status) != "work_reported":
        raise HTTPException(status_code=400, detail="Price change approval is only available while reviewing the work report")
    if not getattr(booking, "price_approval_required", False) or booking.proposed_final_price is None:
        raise HTTPException(status_code=400, detail="No price change is pending approval for this booking")

    job = _job_label(booking)
    if payload.approved:
        if booking.original_agreed_price is None:
            booking.original_agreed_price = booking.final_price
        new_price = booking.proposed_final_price
        booking.final_price = new_price
        booking.proposed_final_price = None
        booking.price_approval_required = False
        notif = build_notification(
            db,
            booking.worker_id,
            "worker",
            "final_price_approved",
            f"Final price approved {_fmt_price(new_price)} ✓",
            f"The customer approved the updated final price of {_fmt_price(new_price)} for {job}.",
        )
    else:
        kept_price = booking.original_agreed_price or booking.final_price
        booking.final_price = kept_price
        booking.proposed_final_price = None
        booking.price_approval_required = False
        notif = build_notification(
            db,
            booking.worker_id,
            "worker",
            "final_price_declined",
            "Proposed price declined",
            f"The customer declined the price change for {job}. Original agreed price {_fmt_price(kept_price)} stays in place.",
        )

    record_audit_log(
        db, action="booking.final_price_approved" if payload.approved else "booking.final_price_declined",
        actor_id=uid, actor_role="user",
        resource_type="booking", resource_id=booking.id,
    )
    db.commit()
    db.refresh(booking)

    if notif is not None and booking.worker_id is not None:
        publish_notification(db, notif, "worker")
    if booking.worker_id is not None:
        emit_to_user(booking.worker_id, "booking_status_changed", _price_payload(booking, uid), role="worker")
    return booking


@router.post("/{booking_id}/confirm-work", response_model=schemas.BookingResponse)
@limiter.limit("10/minute")
def confirm_work(
    request: Request,
    booking_id: int,
    payload: schemas.ConfirmWorkRequest,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Stage 5: Assigned worker verifies the separate Completion OTP shared by the customer.
    Moves booking from 'work_reported' to 'client_confirmed' and unlocks Razorpay payment."""
    booking = _load_booking_for_update(db, booking_id)
    uid = _current_user_id(current)
    role = current.get("role", "user")
    return _verify_booking_otp_in_tx(
        db,
        booking,
        phase="completion",
        otp_code=payload.otp,
        actor_uid=uid,
        actor_role=role,
    )


@router.post("/{booking_id}/confirm-not-completed", response_model=schemas.BookingResponse)
@limiter.limit("5/minute")
def confirm_not_completed(
    request: Request,
    booking_id: int,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Step 3-alt of the work-flow: client has reviewed the work report but
    considers the job not completed. Moves the booking from 'work_reported' to
    the ACTIVE 'not_completed_pending_review' state — it stays in Present for
    both sides until a review is submitted, which finalizes it to terminal
    'not_completed' (Past). No payment is required."""
    booking = _load_booking_for_update(db, booking_id)
    uid = _current_user_id(current)
    if current.get("role") != "user" or booking.user_id != uid:
        raise HTTPException(status_code=403, detail="Only the client can confirm not completed")

    current_status = normalize_status(booking.status) or "pending"
    if current_status != "work_reported":
        raise HTTPException(
            status_code=400,
            detail="A work report must be submitted first",
        )

    # Ensure work report exists
    report = (
        db.query(models.WorkReport)
        .filter(models.WorkReport.booking_id == booking.id)
        .first()
    )
    if report is None:
        raise HTTPException(status_code=400, detail="No work report found")

    booking.status = "not_completed_pending_review"
    _invalidate_booking_otps(db, booking.id)

    job = _job_label(booking)
    notif = build_notification(
        db, booking.worker_id, "worker", "work_not_completed_by_client",
        "Job marked not completed ⏱",
        f"The client marked your {job} as not completed. No payment is required. "
        "It moves to history once the review is submitted.",
    )

    db.commit()
    db.refresh(booking)

    publish_notification(db, notif, "worker")
    emit_to_user(booking.worker_id, "booking_status_changed", _price_payload(booking, uid), role="worker")
    return booking


@router.post("/{booking_id}/report-nonpayment", response_model=schemas.BookingResponse)
@limiter.limit("5/minute")
def report_nonpayment(
    request: Request,
    booking_id: int,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Worker escalates an unpaid job: booking -> terminal 'unpaid' and a
    1-star review is posted on the CLIENT (with the work-report photos), so
    the non-payment shows on their account and reviews — not just as a
    report. Only available while the booking is awaiting payment."""
    booking = _load_booking_for_update(db, booking_id)
    uid = _current_user_id(current)
    if current.get("role") != "worker" or booking.worker_id != uid:
        raise HTTPException(status_code=403, detail="Only the worker of this booking can report non-payment")

    paid = (
        db.query(models.Payment)
        .filter(
            models.Payment.booking_id == booking.id,
            models.Payment.payment_status == "paid",
        )
        .first()
    )
    if paid is not None:
        raise HTTPException(status_code=409, detail="This booking has already been paid")

    current_status = normalize_status(booking.status) or "pending"
    if current_status not in ("work_completed", "work_reported", "client_confirmed", "payment_completed", "payment_proof_submitted"):
        raise HTTPException(
            status_code=400,
            detail="Non-payment can only be reported after the work is marked complete and before payment is completed",
        )

    booking.status = "unpaid"

    # The negative mark on the client's account: one review per booking per
    # side, so skip if the worker already reviewed this client for this job.
    existing_review = (
        db.query(models.RatingReview)
        .filter(
            models.RatingReview.booking_id == booking.id,
            models.RatingReview.reviewer_role == "worker",
        )
        .first()
    )
    report = (
        db.query(models.WorkReport)
        .filter(models.WorkReport.booking_id == booking.id)
        .first()
    )
    report_images = _parse_report_images(report.images if report else None)
    if existing_review is None:
        db.add(models.RatingReview(
            booking_id=booking.id,
            user_id=booking.user_id,
            worker_id=booking.worker_id,
            reviewer_role="worker",
            rating=1.0,
            review_text="Payment was not received for this job.",
            review_image=report_images[0] if report_images else None,
            review_images=json.dumps(report_images) if report_images else None,
            created_at=datetime.utcnow(),
        ))

    notif = build_notification(
        db, booking.user_id, "user", "nonpayment_reported",
        "Booking marked unpaid ⚠",
        f"The worker reported non-payment for your {_job_label(booking)} job. "
        "This is now reflected on your account and reviews.",
    )

    record_audit_log(
        db,
        action="booking.report_nonpayment",
        actor_id=uid,
        actor_role="worker",
        description=f"Worker #{uid} reported non-payment on booking #{booking.id}",
        resource_type="booking",
        resource_id=booking.id,
        result="success",
        request=request,
    )
    db.commit()
    db.refresh(booking)

    publish_notification(db, notif, "user")
    emit_to_user(booking.user_id, "booking_status_changed", _price_payload(booking, uid), role="user")

    return booking


@router.post("/{booking_id}/mark-incomplete", response_model=schemas.BookingResponse)
@limiter.limit("5/minute")
def mark_incomplete(
    request: Request,
    booking_id: int,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Either party can flag a job that reached the work-report stage but was
    not successfully completed. The booking moves to the ACTIVE
    'not_completed_pending_review' state — NO review is auto-posted. The
    flagging side is prompted to review the job (photos optional), and the
    review submission (either side) finalizes it to terminal 'not_completed' —
    which is the moment it moves to Past for both parties."""
    booking = _load_booking_for_update(db, booking_id)
    uid = _current_user_id(current)
    role = current.get("role")
    # The OTHER participant — they receive the notification and the realtime
    # status event when this side flags the job.
    reviewee_id = booking.user_id if role == "worker" else booking.worker_id

    # Either participant can flag — worker or client. Allowed from the moment
    # the booking is ACCEPTED (upcoming) — a job can always turn out to be a
    # no-show / not done, and both sides need a way to close it that way.
    _assert_participant(booking, current)

    current_status = normalize_status(booking.status) or "pending"
    if current_status not in ("upcoming", "in_progress", "work_completed", "work_reported", "client_confirmed"):
        raise HTTPException(
            status_code=400,
            detail="Only accepted bookings before verified payment can be marked as not completed",
        )

    already_paid = (
        db.query(models.Payment.id)
        .filter(
            models.Payment.booking_id == booking.id,
            models.Payment.payment_status == "paid",
        )
        .first()
    )
    if already_paid is not None:
        raise HTTPException(
            status_code=409,
            detail="Paid bookings cannot be marked incomplete without refund/support review",
        )

    booking.status = "not_completed_pending_review"
    _invalidate_booking_otps(db, booking.id)

    other_role = "user" if role == "worker" else "worker"
    notif = build_notification(
        db, reviewee_id, other_role, "job_incomplete",
        "Job marked not completed ⏱",
        f"Your {_job_label(booking)} job has been marked as not completed by the {role}. "
        "It moves to history once the review is submitted.",
    )

    record_audit_log(
        db,
        action="booking.mark_incomplete",
        actor_id=uid,
        actor_role=role,
        description=f"{role.title()} #{uid} marked booking #{booking.id} incomplete",
        resource_type="booking",
        resource_id=booking.id,
        result="success",
        request=request,
    )
    db.commit()
    db.refresh(booking)

    publish_notification(db, notif, other_role)
    emit_to_user(reviewee_id, "booking_status_changed", _price_payload(booking, uid), role=other_role)

    return booking
