"""Customer & Worker complaint submission, protected evidence, and tracking."""
import json
import os
import re
import time
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from sqlalchemy.orm import Session

import database
import models
import schemas
from auth import get_current_user
from rate_limit import limiter
from services.audit import record_audit_log

router = APIRouter()

CUSTOMER_COMPLAINT_CATEGORIES = [
    "Poor service quality",
    "Worker did not arrive",
    "Unprofessional behaviour",
    "Payment dispute",
    "Harassment or misconduct",
    "Fraudulent activity",
    "Other",
]

WORKER_COMPLAINT_CATEGORIES = [
    "Customer harassment",
    "Fake bookings",
    "Repeated cancellations",
    "Payment refusal or delay",
    "Abusive communication",
    "Fraudulent activity",
    "Other",
]


def _uid(current: Dict[str, Any]) -> int:
    try:
        return int(current["sub"])
    except (KeyError, ValueError, TypeError):
        raise HTTPException(status_code=401, detail="Invalid token payload")


def _parse_urls(raw: Optional[str]) -> List[str]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
        return [str(u) for u in data] if isinstance(data, list) else []
    except Exception:
        return []


def _account_name(db: Session, account_id: int, role: str) -> str:
    if role == "worker":
        row = db.query(models.Worker.full_name).filter(models.Worker.id == account_id).first()
    else:
        row = db.query(models.User.full_name).filter(models.User.id == account_id).first()
    return row[0] if row and row[0] else f"{role.title()} #{account_id}"


def _serialize_for_reporter(db: Session, c: models.Complaint) -> Dict[str, Any]:
    """Reporter view: NEVER includes internal admin_notes."""
    return {
        "id": c.id,
        "complaint_code": c.complaint_code or f"CMP-{c.id:03d}",
        "reporter_id": c.reporter_id,
        "reporter_role": c.reporter_role,
        "reported_id": c.reported_id,
        "reported_role": c.reported_role,
        "reported_name": _account_name(db, c.reported_id, c.reported_role),
        "booking_id": c.booking_id,
        "category": c.category,
        "priority": c.priority,
        "description": c.description,
        "evidence_urls": _parse_urls(c.evidence_urls),
        "status": c.status,
        "resolution_message": c.resolution_message,
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
        "resolved_at": c.resolved_at.isoformat() if c.resolved_at else None,
    }


@router.get("/categories")
@limiter.limit("60/minute")
def complaint_categories(
    request: Request,
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Return role-appropriate complaint categories."""
    role = current.get("role", "user")
    if role == "worker":
        return {"role": "worker", "categories": WORKER_COMPLAINT_CATEGORIES}
    if role == "user":
        return {"role": "user", "categories": CUSTOMER_COMPLAINT_CATEGORIES}
    return {
        "role": "admin",
        "customer_categories": CUSTOMER_COMPLAINT_CATEGORIES,
        "worker_categories": WORKER_COMPLAINT_CATEGORIES,
    }


@router.post("/upload-evidence")
@limiter.limit("10/minute")
async def upload_complaint_evidence(
    request: Request,
    file: UploadFile = File(...),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Upload validated image evidence for a complaint (customer/worker only)."""
    role = current.get("role", "user")
    if role not in ("user", "worker"):
        raise HTTPException(status_code=403, detail="Only customer or worker accounts can upload complaint evidence")
    uid = _uid(current)

    from main import SUPABASE_URL, SUPABASE_KEY, _read_validated_image, _store_image

    if not SUPABASE_URL or not SUPABASE_KEY:
        raise HTTPException(status_code=500, detail="Supabase storage not configured")

    content, content_type = await _read_validated_image(file)
    base_name = (file.filename or "evidence").rsplit("/", 1)[-1]
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", base_name) or "evidence"
    path = f"complaint_evidence_{role}_{uid}/{int(time.time())}_{uuid.uuid4().hex}_{safe_name}"
    public_url = await _store_image(content, content_type, path)
    return {
        "url": public_url,
        "path": path,
        "content_type": content_type,
        "file_size": len(content),
    }


@router.post("/")
@limiter.limit("10/minute")
def create_complaint(
    request: Request,
    payload: schemas.ComplaintCreate,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Submit a complaint against a user/worker with booking relationship validation."""
    reporter_role = current.get("role", "user")
    if reporter_role not in ("user", "worker"):
        raise HTTPException(status_code=403, detail="Only customer or worker accounts can submit complaints")
    reporter_id = _uid(current)

    expected_reported_role = "worker" if reporter_role == "user" else "user"
    if payload.reported_role != expected_reported_role:
        raise HTTPException(
            status_code=403,
            detail=f"{reporter_role.title()} accounts can only report {expected_reported_role} accounts",
        )

    # Verify target exists
    if payload.reported_role == "worker":
        target = db.query(models.Worker).filter(models.Worker.id == payload.reported_id).first()
    else:
        target = (
            db.query(models.User)
            .filter(models.User.id == payload.reported_id, models.User.role == "user")
            .first()
        )
    if target is None:
        raise HTTPException(status_code=404, detail="Reported account not found")

    # Verify booking relationship authorization
    user_side = reporter_id if reporter_role == "user" else payload.reported_id
    worker_side = payload.reported_id if reporter_role == "user" else reporter_id

    if payload.booking_id is not None:
        booking = db.query(models.Booking).filter(models.Booking.id == payload.booking_id).first()
        if booking is None:
            raise HTTPException(status_code=404, detail="Related booking not found")
        if booking.user_id != user_side or booking.worker_id != worker_side:
            raise HTTPException(
                status_code=403,
                detail="You are not authorized to file a complaint for this booking or user",
            )
    else:
        shared_booking = (
            db.query(models.Booking.id)
            .filter(
                models.Booking.user_id == user_side,
                models.Booking.worker_id == worker_side,
            )
            .first()
        )
        if shared_booking is None:
            raise HTTPException(
                status_code=403,
                detail="You can only file a complaint against someone you share a booking with",
            )

    urls: List[str] = list(payload.evidence_urls or [])
    for item in payload.evidence_items or []:
        if item.file_url not in urls:
            urls.append(item.file_url)
    urls = urls[:5]

    complaint = models.Complaint(
        reporter_id=reporter_id,
        reporter_role=reporter_role,
        reported_id=payload.reported_id,
        reported_role=payload.reported_role,
        booking_id=payload.booking_id,
        category=payload.category.strip(),
        priority=payload.priority,
        description=payload.description.strip(),
        evidence_urls=json.dumps(urls) if urls else None,
        status="submitted",
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    db.add(complaint)
    db.flush()
    complaint.complaint_code = f"CMP-{complaint.id:03d}"

    items_by_url = {it.file_url: it for it in (payload.evidence_items or [])}
    for u in urls:
        meta = items_by_url.get(u)
        db.add(
            models.ComplaintEvidence(
                complaint_id=complaint.id,
                uploader_id=reporter_id,
                uploader_role=reporter_role,
                storage_path=meta.storage_path if meta else None,
                file_url=u,
                content_type=meta.content_type if meta else None,
                file_size=meta.file_size if meta else None,
                created_at=datetime.utcnow(),
            )
        )

    record_audit_log(
        db,
        action="complaint.create",
        actor_id=reporter_id,
        actor_role=reporter_role,
        description=f"{reporter_role.title()} #{reporter_id} filed complaint {complaint.complaint_code} against {payload.reported_role} #{payload.reported_id}",
        resource_type="complaint",
        resource_id=complaint.complaint_code,
        result="success",
        request=request,
        details={"category": complaint.category, "priority": complaint.priority, "booking_id": payload.booking_id},
    )
    db.commit()
    db.refresh(complaint)
    return _serialize_for_reporter(db, complaint)


@router.get("/mine")
@limiter.limit("60/minute")
def list_my_complaints(
    request: Request,
    status: Optional[str] = Query(None, max_length=30),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """List complaints filed by the authenticated customer or worker."""
    role = current.get("role", "user")
    if role not in ("user", "worker"):
        raise HTTPException(status_code=403, detail="Only customer or worker accounts have personal complaints")
    uid = _uid(current)
    q = db.query(models.Complaint).filter(
        models.Complaint.reporter_id == uid,
        models.Complaint.reporter_role == role,
    )
    if status:
        q = q.filter(models.Complaint.status == status.strip().lower())
    rows = (
        q.order_by(models.Complaint.created_at.desc(), models.Complaint.id.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    return [_serialize_for_reporter(db, r) for r in rows]


@router.get("/{complaint_id}")
@limiter.limit("60/minute")
def get_complaint(
    request: Request,
    complaint_id: int,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Get complaint details (reporter or admin only; internal notes hidden from reporter)."""
    c = db.query(models.Complaint).filter(models.Complaint.id == complaint_id).first()
    if c is None:
        raise HTTPException(status_code=404, detail="Complaint not found")
    role = current.get("role", "user")
    uid = _uid(current)
    is_reporter = c.reporter_id == uid and c.reporter_role == role
    if role != "admin" and not is_reporter:
        raise HTTPException(status_code=403, detail="Not authorized to view this complaint")
    data = _serialize_for_reporter(db, c)
    if role == "admin":
        data["admin_notes"] = c.admin_notes
        data["reviewed_by"] = c.reviewed_by
    return data


@router.get("/{complaint_id}/evidence")
@limiter.limit("60/minute")
def get_complaint_evidence(
    request: Request,
    complaint_id: int,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Protected evidence metadata endpoint — accessible only to the reporter or an admin."""
    c = db.query(models.Complaint).filter(models.Complaint.id == complaint_id).first()
    if c is None:
        raise HTTPException(status_code=404, detail="Complaint not found")
    role = current.get("role", "user")
    uid = _uid(current)
    is_reporter = c.reporter_id == uid and c.reporter_role == role
    if role != "admin" and not is_reporter:
        raise HTTPException(status_code=403, detail="Not authorized to access complaint evidence")
    items = (
        db.query(models.ComplaintEvidence)
        .filter(models.ComplaintEvidence.complaint_id == complaint_id)
        .order_by(models.ComplaintEvidence.id.asc())
        .all()
    )
    if not items and c.evidence_urls:
        return [{"id": i + 1, "file_url": url} for i, url in enumerate(_parse_urls(c.evidence_urls))]
    return [
        {
            "id": it.id,
            "file_url": it.file_url,
            "content_type": it.content_type,
            "file_size": it.file_size,
            "created_at": it.created_at.isoformat() if it.created_at else None,
        }
        for it in items
    ]
