"""Admin Portal API endpoints (strictly require_role('admin')).

Provides:
  - Search Users (customers & workers) + 5-tab detailed view
  - Complaint Management (list, detail, evidence, notes, status updates)
  - Reported Users aggregation (no automatic suspension)
  - User Moderation (warning, suspend, deactivate, block, reinstate + audit + notify)
  - Worker verification toggle
  - Audit Logs viewer (read-only, filterable, paginated)
"""
import json
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

import database
import models
import schemas
from auth import require_role
from rate_limit import limiter
from routers.notifications import build_notification, publish_notification
from services.audit import record_audit_log

router = APIRouter()
admin_only = require_role("admin")


def _display_code(role: str, account_id: int) -> str:
    prefix = "WKR" if role == "worker" else "CUS"
    return f"{prefix}{account_id:03d}"


def _mask_phone(phone: Optional[str]) -> Optional[str]:
    if not phone:
        return None
    s = str(phone).strip()
    if len(s) <= 4:
        return "XXXX"
    return f"{'X' * (len(s) - 4)}{s[-4:]}"


def _parse_urls(raw: Optional[str]) -> List[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return [str(u) for u in parsed] if isinstance(parsed, list) else []
    except Exception:
        return []


def _parse_search_id(q: str) -> Optional[int]:
    s = q.strip().upper()
    for prefix in ("CUS", "WKR", "#"):
        if s.startswith(prefix):
            s = s[len(prefix):]
    return int(s) if s.isdigit() else None


def _account_summary_user(db: Session, u: models.User) -> Dict[str, Any]:
    total_bookings = db.query(func.count(models.Booking.id)).filter(models.Booking.user_id == u.id).scalar() or 0
    completed_bookings = (
        db.query(func.count(models.Booking.id))
        .filter(models.Booking.user_id == u.id, models.Booking.status == "completed")
        .scalar() or 0
    )
    avg_rating = (
        db.query(func.avg(models.RatingReview.rating))
        .filter(models.RatingReview.user_id == u.id, models.RatingReview.reviewer_role == "worker")
        .scalar()
    )
    complaint_count = (
        db.query(func.count(models.Complaint.id))
        .filter(models.Complaint.reported_id == u.id, models.Complaint.reported_role == "user")
        .scalar() or 0
    )
    return {
        "id": u.id,
        "display_id": _display_code("user", u.id),
        "role": "user",
        "role_label": "Customer",
        "full_name": u.full_name,
        "phone_masked": _mask_phone(u.phone),
        "city": u.city or u.location,
        "profile_image": u.profile_image,
        "account_status": (u.moderation_status or "active") if u.is_active is not False else (u.moderation_status or "deactivated"),
        "is_active": bool(u.is_active is not False),
        "total_bookings": int(total_bookings),
        "completed_bookings": int(completed_bookings),
        "average_rating": round(float(avg_rating), 1) if avg_rating is not None else None,
        "complaint_count": int(complaint_count),
        "created_at": u.created_at.isoformat() if u.created_at else None,
    }


def _account_summary_worker(db: Session, w: models.Worker) -> Dict[str, Any]:
    total_bookings = db.query(func.count(models.Booking.id)).filter(models.Booking.worker_id == w.id).scalar() or 0
    completed_bookings = (
        db.query(func.count(models.Booking.id))
        .filter(models.Booking.worker_id == w.id, models.Booking.status == "completed")
        .scalar() or 0
    )
    complaint_count = (
        db.query(func.count(models.Complaint.id))
        .filter(models.Complaint.reported_id == w.id, models.Complaint.reported_role == "worker")
        .scalar() or 0
    )
    return {
        "id": w.id,
        "display_id": _display_code("worker", w.id),
        "role": "worker",
        "role_label": "Worker",
        "full_name": w.full_name,
        "skill": w.skill,
        "phone_masked": _mask_phone(w.phone),
        "city": w.city or w.location,
        "profile_image": w.profile_image,
        "aadhaar_verified": bool(w.aadhaar_verified),
        "account_status": (w.moderation_status or "active") if w.is_active is not False else (w.moderation_status or "deactivated"),
        "is_active": bool(w.is_active is not False),
        "total_bookings": int(total_bookings),
        "completed_bookings": int(completed_bookings),
        "average_rating": round(float(w.rating), 1) if w.rating is not None else 0.0,
        "complaint_count": int(complaint_count),
        "created_at": w.created_at.isoformat() if w.created_at else None,
    }


@router.get("/users/search")
@limiter.limit("60/minute")
def search_users(
    request: Request,
    q: Optional[str] = Query(None, max_length=100),
    role: str = Query("all", pattern="^(all|user|worker)$"),
    status: Optional[str] = Query(None, max_length=30),
    skip: int = Query(0, ge=0),
    limit: int = Query(30, ge=1, le=100),
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(admin_only),
):
    """Search customers and workers by name, mobile, or ID."""
    term = (q or "").strip()
    id_match = _parse_search_id(term) if term else None
    results: List[Dict[str, Any]] = []

    if role in ("all", "user"):
        uq = db.query(models.User).filter(models.User.role == "user")
        if term:
            clauses = [
                models.User.full_name.ilike(f"%{term}%"),
                models.User.phone.ilike(f"%{term}%"),
            ]
            if id_match is not None and not term.upper().startswith("WKR"):
                clauses.append(models.User.id == id_match)
            uq = uq.filter(or_(*clauses))
        if status:
            uq = uq.filter(models.User.moderation_status == status.strip().lower())
        for u in uq.order_by(models.User.id.desc()).limit(limit + skip).all():
            results.append(_account_summary_user(db, u))

    if role in ("all", "worker"):
        wq = db.query(models.Worker)
        if term:
            clauses = [
                models.Worker.full_name.ilike(f"%{term}%"),
                models.Worker.phone.ilike(f"%{term}%"),
                models.Worker.skill.ilike(f"%{term}%"),
            ]
            if id_match is not None and not term.upper().startswith("CUS"):
                clauses.append(models.Worker.id == id_match)
            wq = wq.filter(or_(*clauses))
        if status:
            wq = wq.filter(models.Worker.moderation_status == status.strip().lower())
        for w in wq.order_by(models.Worker.id.desc()).limit(limit + skip).all():
            results.append(_account_summary_worker(db, w))

    # Deterministic ordering: newest / highest ID first across mixed list
    results.sort(key=lambda item: (item.get("created_at") or "", item["id"]), reverse=True)
    total = len(results)
    return {
        "items": results[skip:skip + limit],
        "total": total,
        "skip": skip,
        "limit": limit,
    }


@router.get("/users/{target_role}/{target_id}")
@limiter.limit("60/minute")
def get_user_detail(
    request: Request,
    target_role: str,
    target_id: int,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(admin_only),
):
    """Detailed admin profile with 5 tabs: Profile, Bookings, Reviews, Complaints, Moderation History."""
    if target_role not in ("user", "worker"):
        raise HTTPException(status_code=400, detail="target_role must be 'user' or 'worker'")

    if target_role == "worker":
        acct = db.query(models.Worker).filter(models.Worker.id == target_id).first()
        if acct is None:
            raise HTTPException(status_code=404, detail="Worker not found")
        summary = _account_summary_worker(db, acct)
        profile_data = {
            **summary,
            "email_masked": (
                f"{acct.email[:2]}***@{acct.email.split('@', 1)[1]}"
                if acct.email and "@" in acct.email else None
            ),
            "experience_years": acct.experience_years,
            "hourly_rate": float(acct.hourly_rate) if acct.hourly_rate is not None else None,
            "availability": acct.availability,
            "current_status": acct.current_status,
            "timings": acct.timings,
            "bio": acct.bio,
            "moderation_status": acct.moderation_status or "active",
            "suspended_until": acct.suspended_until.isoformat() if acct.suspended_until else None,
            "moderation_reason": acct.moderation_reason,
        }
        booking_rows = (
            db.query(models.Booking)
            .filter(models.Booking.worker_id == target_id)
            .order_by(models.Booking.created_at.desc())
            .limit(30)
            .all()
        )
        review_rows = (
            db.query(models.RatingReview)
            .filter(
                models.RatingReview.worker_id == target_id,
                or_(models.RatingReview.reviewer_role == "user", models.RatingReview.reviewer_role.is_(None)),
            )
            .order_by(models.RatingReview.created_at.desc())
            .limit(30)
            .all()
        )
    else:
        acct = (
            db.query(models.User)
            .filter(models.User.id == target_id, models.User.role == "user")
            .first()
        )
        if acct is None:
            raise HTTPException(status_code=404, detail="Customer not found")
        summary = _account_summary_user(db, acct)
        profile_data = {
            **summary,
            "email_masked": (
                f"{acct.email[:2]}***@{acct.email.split('@', 1)[1]}"
                if acct.email and "@" in acct.email else None
            ),
            "state": acct.state,
            "is_verified": bool(acct.is_verified),
            "moderation_status": acct.moderation_status or "active",
            "suspended_until": acct.suspended_until.isoformat() if acct.suspended_until else None,
            "moderation_reason": acct.moderation_reason,
        }
        booking_rows = (
            db.query(models.Booking)
            .filter(models.Booking.user_id == target_id)
            .order_by(models.Booking.created_at.desc())
            .limit(30)
            .all()
        )
        review_rows = (
            db.query(models.RatingReview)
            .filter(models.RatingReview.user_id == target_id, models.RatingReview.reviewer_role == "worker")
            .order_by(models.RatingReview.created_at.desc())
            .limit(30)
            .all()
        )

    complaints_against = (
        db.query(models.Complaint)
        .filter(
            or_(
                (models.Complaint.reported_id == target_id) & (models.Complaint.reported_role == target_role),
                (models.Complaint.reporter_id == target_id) & (models.Complaint.reporter_role == target_role),
            )
        )
        .order_by(models.Complaint.created_at.desc())
        .limit(50)
        .all()
    )

    mod_rows = (
        db.query(models.ModerationAction)
        .filter(
            models.ModerationAction.target_id == target_id,
            models.ModerationAction.target_role == target_role,
        )
        .order_by(models.ModerationAction.created_at.desc())
        .limit(50)
        .all()
    )

    return {
        "profile": profile_data,
        "bookings": [
            {
                "id": b.id,
                "status": b.status,
                "problem_description": b.problem_description,
                "estimated_price": float(b.estimated_price) if b.estimated_price is not None else None,
                "final_price": float(b.final_price) if b.final_price is not None else None,
                "booking_date": str(b.booking_date) if b.booking_date else None,
                "created_at": b.created_at.isoformat() if b.created_at else None,
            }
            for b in booking_rows
        ],
        "reviews": [
            {
                "id": r.id,
                "booking_id": r.booking_id,
                "rating": float(r.rating),
                "review_text": r.review_text,
                "reviewer_role": r.reviewer_role or "user",
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in review_rows
        ],
        "complaints": [
            {
                "id": c.id,
                "complaint_code": c.complaint_code or f"CMP-{c.id:03d}",
                "direction": "received" if (c.reported_id == target_id and c.reported_role == target_role) else "filed",
                "category": c.category,
                "priority": c.priority,
                "status": c.status,
                "created_at": c.created_at.isoformat() if c.created_at else None,
            }
            for c in complaints_against
        ],
        "moderation_history": [
            {
                "id": m.id,
                "action_type": m.action_type,
                "reason": m.reason,
                "duration_days": m.duration_days,
                "expires_at": m.expires_at.isoformat() if m.expires_at else None,
                "admin_id": m.admin_id,
                "complaint_id": m.complaint_id,
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in mod_rows
        ],
    }


@router.get("/reported-users")
@limiter.limit("60/minute")
def list_reported_users(
    request: Request,
    role: str = Query("all", pattern="^(all|user|worker)$"),
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(admin_only),
):
    """List users and workers who have received complaints (no auto-suspension)."""
    q = db.query(models.Complaint)
    if role in ("user", "worker"):
        q = q.filter(models.Complaint.reported_role == role)
    all_complaints = q.order_by(models.Complaint.created_at.desc()).all()

    grouped: Dict[tuple, Dict[str, Any]] = {}
    for c in all_complaints:
        key = (c.reported_role, c.reported_id)
        bucket = grouped.get(key)
        if bucket is None:
            bucket = {
                "id": c.reported_id,
                "display_id": _display_code(c.reported_role, c.reported_id),
                "role": c.reported_role,
                "role_label": "Worker" if c.reported_role == "worker" else "Customer",
                "report_count": 0,
                "open_count": 0,
                "high_priority_count": 0,
                "latest_report_at": c.created_at.isoformat() if c.created_at else None,
            }
            grouped[key] = bucket
        bucket["report_count"] += 1
        if c.status in ("submitted", "under_review"):
            bucket["open_count"] += 1
        if c.priority == "high":
            bucket["high_priority_count"] += 1

    items: List[Dict[str, Any]] = []
    for (r_role, r_id), entry in grouped.items():
        if r_role == "worker":
            acct = db.query(models.Worker).filter(models.Worker.id == r_id).first()
        else:
            acct = db.query(models.User).filter(models.User.id == r_id).first()
        if acct is None:
            continue
        entry["full_name"] = acct.full_name
        entry["profile_image"] = acct.profile_image
        entry["account_status"] = (
            (acct.moderation_status or "active")
            if acct.is_active is not False
            else (acct.moderation_status or "deactivated")
        )
        if entry["report_count"] >= 3 or entry["high_priority_count"] >= 1:
            entry["risk_indicator"] = "High Risk"
        elif entry["report_count"] == 2:
            entry["risk_indicator"] = "Under Review"
        else:
            entry["risk_indicator"] = "Flagged"
        items.append(entry)

    items.sort(key=lambda x: (x["report_count"], x["latest_report_at"] or ""), reverse=True)
    return {"items": items, "total": len(items)}


@router.get("/complaints")
@limiter.limit("60/minute")
def list_all_complaints(
    request: Request,
    status: Optional[str] = Query(None, max_length=30),
    priority: Optional[str] = Query(None, max_length=20),
    q: Optional[str] = Query(None, max_length=100),
    skip: int = Query(0, ge=0),
    limit: int = Query(30, ge=1, le=100),
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(admin_only),
):
    """List all complaints for admin review and resolution."""
    query = db.query(models.Complaint)
    if status and status.lower() != "all":
        query = query.filter(models.Complaint.status == status.strip().lower())
    if priority and priority.lower() != "all":
        query = query.filter(models.Complaint.priority == priority.strip().lower())
    if q and q.strip():
        term = q.strip()
        query = query.filter(
            or_(
                models.Complaint.complaint_code.ilike(f"%{term}%"),
                models.Complaint.category.ilike(f"%{term}%"),
                models.Complaint.description.ilike(f"%{term}%"),
            )
        )
    total = query.count()
    rows = (
        query.order_by(models.Complaint.created_at.desc(), models.Complaint.id.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )

    def _name(role_name: str, account_id: int) -> str:
        if role_name == "worker":
            r = db.query(models.Worker.full_name).filter(models.Worker.id == account_id).first()
        else:
            r = db.query(models.User.full_name).filter(models.User.id == account_id).first()
        return r[0] if r and r[0] else _display_code(role_name, account_id)

    items = [
        {
            "id": c.id,
            "complaint_code": c.complaint_code or f"CMP-{c.id:03d}",
            "reporter_id": c.reporter_id,
            "reporter_role": c.reporter_role,
            "reporter_name": _name(c.reporter_role, c.reporter_id),
            "reporter_display_id": _display_code(c.reporter_role, c.reporter_id),
            "reported_id": c.reported_id,
            "reported_role": c.reported_role,
            "reported_name": _name(c.reported_role, c.reported_id),
            "reported_display_id": _display_code(c.reported_role, c.reported_id),
            "booking_id": c.booking_id,
            "category": c.category,
            "priority": c.priority,
            "description": c.description,
            "status": c.status,
            "resolution_message": c.resolution_message,
            "created_at": c.created_at.isoformat() if c.created_at else None,
        }
        for c in rows
    ]
    return {"items": items, "total": total, "skip": skip, "limit": limit}


@router.get("/complaints/{complaint_id}")
@limiter.limit("60/minute")
def get_admin_complaint_detail(
    request: Request,
    complaint_id: int,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(admin_only),
):
    """Admin detail view for a complaint, including evidence and related booking."""
    c = db.query(models.Complaint).filter(models.Complaint.id == complaint_id).first()
    if c is None:
        raise HTTPException(status_code=404, detail="Complaint not found")

    def _name(role_name: str, account_id: int) -> str:
        if role_name == "worker":
            r = db.query(models.Worker.full_name).filter(models.Worker.id == account_id).first()
        else:
            r = db.query(models.User.full_name).filter(models.User.id == account_id).first()
        return r[0] if r and r[0] else _display_code(role_name, account_id)

    booking_info = None
    if c.booking_id is not None:
        b = db.query(models.Booking).filter(models.Booking.id == c.booking_id).first()
        if b is not None:
            booking_info = {
                "id": b.id,
                "status": b.status,
                "problem_description": b.problem_description,
                "estimated_price": float(b.estimated_price) if b.estimated_price is not None else None,
                "final_price": float(b.final_price) if b.final_price is not None else None,
                "booking_date": str(b.booking_date) if b.booking_date else None,
                "created_at": b.created_at.isoformat() if b.created_at else None,
            }

    ev_rows = (
        db.query(models.ComplaintEvidence)
        .filter(models.ComplaintEvidence.complaint_id == c.id)
        .order_by(models.ComplaintEvidence.id.asc())
        .all()
    )
    evidence = (
        [
            {
                "id": ev.id,
                "file_url": ev.file_url,
                "content_type": ev.content_type,
                "file_size": ev.file_size,
            }
            for ev in ev_rows
        ]
        if ev_rows
        else [{"id": i + 1, "file_url": u} for i, u in enumerate(_parse_urls(c.evidence_urls))]
    )

    return {
        "id": c.id,
        "complaint_code": c.complaint_code or f"CMP-{c.id:03d}",
        "reporter_id": c.reporter_id,
        "reporter_role": c.reporter_role,
        "reporter_name": _name(c.reporter_role, c.reporter_id),
        "reporter_display_id": _display_code(c.reporter_role, c.reporter_id),
        "reported_id": c.reported_id,
        "reported_role": c.reported_role,
        "reported_name": _name(c.reported_role, c.reported_id),
        "reported_display_id": _display_code(c.reported_role, c.reported_id),
        "booking_id": c.booking_id,
        "booking": booking_info,
        "category": c.category,
        "priority": c.priority,
        "description": c.description,
        "evidence": evidence,
        "status": c.status,
        "admin_notes": c.admin_notes,
        "resolution_message": c.resolution_message,
        "reviewed_by": c.reviewed_by,
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
        "resolved_at": c.resolved_at.isoformat() if c.resolved_at else None,
    }


@router.patch("/complaints/{complaint_id}")
@limiter.limit("30/minute")
def update_complaint(
    request: Request,
    complaint_id: int,
    payload: schemas.ComplaintUpdateRequest,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(admin_only),
):
    """Update complaint status, internal notes, and resolution decision."""
    admin_id = int(current["sub"])
    c = (
        db.query(models.Complaint)
        .filter(models.Complaint.id == complaint_id)
        .with_for_update()
        .first()
    )
    if c is None:
        raise HTTPException(status_code=404, detail="Complaint not found")

    data = payload.model_dump(exclude_unset=True)
    if "status" in data and data["status"] is not None:
        c.status = data["status"]
        if data["status"] in ("action_taken", "resolved", "dismissed"):
            c.resolved_at = datetime.utcnow()
    if "priority" in data and data["priority"] is not None:
        c.priority = data["priority"]
    if "admin_notes" in data:
        c.admin_notes = (data["admin_notes"] or "").strip() or None
    if "resolution_message" in data:
        c.resolution_message = (data["resolution_message"] or "").strip() or None
    c.reviewed_by = admin_id
    c.updated_at = datetime.utcnow()

    code = c.complaint_code or f"CMP-{c.id:03d}"
    notif = None
    if "status" in data or "resolution_message" in data:
        notif = build_notification(
            db,
            c.reporter_id,
            c.reporter_role,
            "complaint_updated",
            f"Complaint {code} updated",
            f"Status: {c.status.replace('_', ' ').title()}"
            + (f" — {c.resolution_message}" if c.resolution_message else ""),
        )

    record_audit_log(
        db,
        action="complaint.update",
        actor_id=admin_id,
        actor_role="admin",
        description=f"Admin updated complaint {code} to '{c.status}'",
        resource_type="complaint",
        resource_id=code,
        result="success",
        request=request,
        details={"status": c.status, "priority": c.priority},
    )
    db.commit()
    db.refresh(c)
    if notif is not None:
        publish_notification(db, notif, c.reporter_role)
    return {
        "id": c.id,
        "complaint_code": code,
        "status": c.status,
        "priority": c.priority,
        "admin_notes": c.admin_notes,
        "resolution_message": c.resolution_message,
        "resolved_at": c.resolved_at.isoformat() if c.resolved_at else None,
    }


@router.post("/moderation")
@limiter.limit("20/minute")
def execute_moderation_action(
    request: Request,
    payload: schemas.ModerationActionRequest,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(admin_only),
):
    """Apply warning, temporary suspension, deactivation, block, or reinstatement."""
    admin_id = int(current["sub"])
    if payload.action_type == "suspend" and payload.duration_days is None:
        raise HTTPException(status_code=400, detail="duration_days is required for temporary suspension")

    # Prevent admins from modifying their own account or any other admin account.
    if payload.target_role == "user":
        if payload.target_id == admin_id:
            record_audit_log(
                db,
                action=f"moderation.{payload.action_type}",
                actor_id=admin_id,
                actor_role="admin",
                description="Denied self-moderation attempt",
                resource_type="user",
                resource_id=payload.target_id,
                result="denied",
                request=request,
                standalone_commit=True,
            )
            raise HTTPException(status_code=403, detail="Admins cannot modify their own privileges or moderation status")
        target = db.query(models.User).filter(models.User.id == payload.target_id).with_for_update().first()
        if target is None:
            raise HTTPException(status_code=404, detail="Customer account not found")
        if target.role == "admin":
            raise HTTPException(status_code=403, detail="Cannot moderate another admin account")
    else:
        target = db.query(models.Worker).filter(models.Worker.id == payload.target_id).with_for_update().first()
        if target is None:
            raise HTTPException(status_code=404, detail="Worker account not found")

    if payload.complaint_id is not None:
        comp = db.query(models.Complaint).filter(models.Complaint.id == payload.complaint_id).first()
        if comp is None:
            raise HTTPException(status_code=404, detail="Linked complaint not found")

    now = datetime.utcnow()
    expires_at = None
    reason = payload.reason.strip()

    if payload.action_type == "warning":
        target.moderation_status = "warned"
        target.is_active = True
        target.suspended_until = None
        target.moderation_reason = reason
        notif_title = "Account Warning Issued"
        notif_body = f"An administrator issued a warning on your account: {reason}"
        desc = f"Admin issued warning to {payload.target_role} (ID: {_display_code(payload.target_role, payload.target_id)})"
    elif payload.action_type == "suspend":
        expires_at = now + timedelta(days=int(payload.duration_days))
        target.moderation_status = "suspended"
        target.is_active = False
        target.suspended_until = expires_at
        target.moderation_reason = reason
        target.token_version = (target.token_version or 0) + 1
        notif_title = "Account Temporarily Suspended"
        notif_body = f"Your account is suspended for {payload.duration_days} days. Reason: {reason}"
        desc = f"Admin suspended {payload.target_role} account (ID: {_display_code(payload.target_role, payload.target_id)}) — {payload.duration_days} days"
    elif payload.action_type == "deactivate":
        target.moderation_status = "deactivated"
        target.is_active = False
        target.suspended_until = None
        target.moderation_reason = reason
        target.token_version = (target.token_version or 0) + 1
        notif_title = "Account Deactivated"
        notif_body = f"Your account has been deactivated. Reason: {reason}"
        desc = f"Admin deactivated {payload.target_role} account (ID: {_display_code(payload.target_role, payload.target_id)})"
    elif payload.action_type == "block":
        target.moderation_status = "blocked"
        target.is_active = False
        target.suspended_until = None
        target.moderation_reason = reason
        target.token_version = (target.token_version or 0) + 1
        notif_title = "Account Permanently Blocked"
        notif_body = f"Your account has been permanently blocked. Reason: {reason}"
        desc = f"Admin blocked {payload.target_role} account (ID: {_display_code(payload.target_role, payload.target_id)})"
    else:  # reinstate
        target.moderation_status = "active"
        target.is_active = True
        target.suspended_until = None
        target.moderation_reason = reason
        notif_title = "Account Reinstated"
        notif_body = f"Your account has been reinstated. Note: {reason}"
        desc = f"Admin reinstated {payload.target_role} account (ID: {_display_code(payload.target_role, payload.target_id)})"

    mod_entry = models.ModerationAction(
        target_id=payload.target_id,
        target_role=payload.target_role,
        admin_id=admin_id,
        action_type=payload.action_type,
        reason=reason,
        duration_days=payload.duration_days if payload.action_type == "suspend" else None,
        expires_at=expires_at,
        complaint_id=payload.complaint_id,
        created_at=now,
    )
    db.add(mod_entry)
    db.flush()

    notif = build_notification(
        db,
        payload.target_id,
        payload.target_role,
        f"moderation_{payload.action_type}",
        notif_title,
        notif_body,
    )
    record_audit_log(
        db,
        action=f"moderation.{payload.action_type}",
        actor_id=admin_id,
        actor_role="admin",
        description=desc,
        resource_type=payload.target_role,
        resource_id=_display_code(payload.target_role, payload.target_id),
        result="success",
        request=request,
        details={"action_type": payload.action_type, "duration_days": payload.duration_days, "complaint_id": payload.complaint_id},
    )
    db.commit()
    db.refresh(mod_entry)
    publish_notification(db, notif, payload.target_role)

    return {
        "id": mod_entry.id,
        "target_id": payload.target_id,
        "target_role": payload.target_role,
        "target_display_id": _display_code(payload.target_role, payload.target_id),
        "action_type": payload.action_type,
        "account_status": target.moderation_status,
        "is_active": target.is_active,
        "expires_at": expires_at.isoformat() if expires_at else None,
        "created_at": mod_entry.created_at.isoformat(),
    }


@router.patch("/workers/{worker_id}/verify")
@limiter.limit("20/minute")
def verify_worker(
    request: Request,
    worker_id: int,
    payload: schemas.WorkerVerifyRequest,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(admin_only),
):
    """Admin-only toggle for worker Aadhaar verification status."""
    admin_id = int(current["sub"])
    worker = db.query(models.Worker).filter(models.Worker.id == worker_id).with_for_update().first()
    if worker is None:
        raise HTTPException(status_code=404, detail="Worker not found")
    worker.aadhaar_verified = payload.aadhaar_verified
    record_audit_log(
        db,
        action="worker.verify",
        actor_id=admin_id,
        actor_role="admin",
        description=f"Admin set verification={payload.aadhaar_verified} for worker (ID: {_display_code('worker', worker_id)})",
        resource_type="worker",
        resource_id=_display_code("worker", worker_id),
        result="success",
        request=request,
    )
    db.commit()
    return {"id": worker.id, "aadhaar_verified": bool(worker.aadhaar_verified)}


@router.get("/audit-logs")
@limiter.limit("60/minute")
def list_audit_logs(
    request: Request,
    days: Optional[int] = Query(None, ge=1, le=3650),
    date_from: Optional[str] = Query(None, max_length=32),
    date_to: Optional[str] = Query(None, max_length=32),
    action: Optional[str] = Query(None, max_length=100),
    actor_role: Optional[str] = Query(None, max_length=20),
    actor_id: Optional[int] = Query(None, ge=1),
    target_id: Optional[str] = Query(None, max_length=64),
    result: Optional[str] = Query(None, pattern="^(success|failure|denied)$"),
    skip: int = Query(0, ge=0),
    limit: int = Query(30, ge=1, le=100),
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(admin_only),
):
    """Read-only, paginated, filterable audit logs (admin only)."""
    q = db.query(models.AuditLog)
    if days is not None:
        q = q.filter(models.AuditLog.created_at >= datetime.utcnow() - timedelta(days=days))
    if date_from:
        try:
            q = q.filter(models.AuditLog.created_at >= datetime.fromisoformat(date_from.strip()))
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid date_from ISO format")
    if date_to:
        try:
            dt_to = datetime.fromisoformat(date_to.strip())
            if len(date_to.strip()) == 10:
                dt_to = dt_to + timedelta(days=1)
            q = q.filter(models.AuditLog.created_at <= dt_to)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid date_to ISO format")
    if action and action.strip():
        q = q.filter(models.AuditLog.action.ilike(f"%{action.strip()}%"))
    if actor_role and actor_role.strip().lower() != "all":
        q = q.filter(models.AuditLog.actor_role == actor_role.strip().lower())
    if actor_id is not None:
        q = q.filter(models.AuditLog.actor_id == actor_id)
    if target_id and target_id.strip():
        t_clean = target_id.strip()
        q = q.filter(
            or_(
                models.AuditLog.resource_id.ilike(f"%{t_clean}%"),
                models.AuditLog.description.ilike(f"%{t_clean}%"),
            )
        )
    if result:
        q = q.filter(models.AuditLog.result == result)

    total = q.count()
    rows = (
        q.order_by(models.AuditLog.created_at.desc(), models.AuditLog.id.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    return {
        "items": [
            {
                "id": row.id,
                "actor_id": row.actor_id,
                "actor_role": row.actor_role,
                "actor_label": row.actor_label or (f"{row.actor_role}#{row.actor_id}" if row.actor_id else "anonymous"),
                "action": row.action,
                "description": row.description,
                "resource_type": row.resource_type,
                "resource_id": row.resource_id,
                "result": row.result,
                "ip_address": row.ip_address,
                "details": row.details,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in rows
        ],
        "total": total,
        "skip": skip,
        "limit": limit,
    }
