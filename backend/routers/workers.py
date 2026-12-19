import math
from fastapi import APIRouter, Depends, HTTPException, Query
from typing import List, Optional, Dict, Any
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_, desc, asc, func, case
from sqlalchemy.exc import IntegrityError
import database, models, schemas
from auth import get_current_user
from booking_status import ACTIVE_STATUSES, normalize_status

router = APIRouter()


def _is_own_worker(worker_id: int, current: Dict[str, Any]) -> bool:
    return current.get("role") == "worker" and str(worker_id) == str(current.get("sub"))


def _escape_like(term: str) -> str:
    """Escape LIKE wildcards so a search for "50%off" or "c_" matches
    literally (and '%%%' can't force a degenerate full-scan pattern)."""
    return (
        term.replace("\\", r"\\")
        .replace("%", r"\%")
        .replace("_", r"\_")
    )



def _shares_booking_with_worker(db: Session, worker_id: int, current: Dict[str, Any]) -> bool:
    if current.get("role", "user") != "user":
        return False
    try:
        caller_id = int(current["sub"])
    except (KeyError, ValueError, TypeError):
        return False
    rows = (
        db.query(models.Booking.status)
        .filter(
            models.Booking.worker_id == worker_id,
            models.Booking.user_id == caller_id,
        )
        .all()
    )
    allowed = ACTIVE_STATUSES | {"completed"}
    return any(normalize_status(s) in allowed for (s,) in rows)


def _round_distance_km(dist: Optional[float]) -> Optional[float]:
    if dist is None:
        return None
    return round(max(0.0, float(dist)), 2)


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    acos_arg = (
        math.sin(math.radians(lat1)) * math.sin(math.radians(lat2))
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.cos(math.radians(lng2) - math.radians(lng1))
    )
    clamped = max(-1.0, min(1.0, acos_arg))
    return math.acos(clamped) * 6371.0


_SERVICE_SYNONYM_GROUPS = (
    ("plumber", "plumbing", "ప్లంబర్", "ప్లంబింగ్", "నల్లా", "పైపు"),
    ("electrician", "electrical", "ఎలక్ట్రీషియన్", "ఎలక్ట్రికల్", "కరెంట్", "వైరింగ్"),
    ("carpenter", "carpentry", "కార్పెంటర్", "వడ్రంగి", "కార్పెంటరీ"),
    ("painter", "painting", "పెయింటర్", "పెయింటింగ్", "రంగు"),
    ("cleaner", "cleaning", "క్లీనర్", "క్లీనింగ్", "శుభ్రం", "పనిమనిషి"),
    ("gardener", "gardening", "గార్డనర్", "తోటమాలి", "గార్డెనింగ్"),
    ("mechanic", "mechanical", "మెకానిక్", "మెకానికల్", "బైక్ రిపేర్", "కార్ రిపేర్"),
    ("tailor", "tailoring", "టైలర్", "టైలరింగ్", "కుట్టు"),
    ("cook", "cooking", "కుక్", "వంట", "వంటమనిషి"),
    ("ac repair", "ac", "air conditioner", "ఏసీ", "ఏసీ రిపేర్", "ఏసి"),
)


def _search_patterns(term: str) -> List[str]:
    """Expand common worker-role/service word pairs (e.g. 'Plumber' <-> 'Plumbing')
    so searches match actual database records deterministically."""
    lower = term.lower()
    terms = [term]
    for group in _SERVICE_SYNONYM_GROUPS:
        if any(word in lower for word in group):
            for word in group:
                if word not in (t.lower() for t in terms):
                    terms.append(word)
    return [f"%{_escape_like(t)}%" for t in terms]


def _worker_rating_stats(db: Session, worker_ids: List[int]) -> Dict[int, tuple]:
    """Batch-fetch (count, avg) of client-written reviews received by each worker."""
    if not worker_ids:
        return {}
    rows = (
        db.query(
            models.RatingReview.worker_id,
            func.count(models.RatingReview.id),
            func.avg(models.RatingReview.rating),
        )
        .filter(
            models.RatingReview.worker_id.in_(worker_ids),
            models.RatingReview.rating.isnot(None),
            or_(
                models.RatingReview.reviewer_role == "user",
                models.RatingReview.reviewer_role.is_(None),
            ),
        )
        .group_by(models.RatingReview.worker_id)
        .all()
    )
    return {
        wid: (int(cnt or 0), float(avg) if avg is not None else 0.0)
        for wid, cnt, avg in rows
    }


def _worker_view(
    worker: models.Worker,
    include_email: bool,
    include_phone: bool = False,
    include_coords: bool = False,
    distance_km: Optional[float] = None,
    service_price: Optional[float] = None,
    rating_override: Optional[float] = None,
    review_count: Optional[int] = None,
) -> Dict[str, Any]:
    """Serialize a worker while protecting private contact/coordinate data.
    Email is self-only. Phone/alternate_phone/exact coordinates are returned
    only to the worker themself or a client who shares an active/completed
    booking with that worker."""
    return {
        "id": worker.id,
        "full_name": worker.full_name,
        "phone": worker.phone if include_phone else None,
        "email": worker.email if include_email else None,
        "age": worker.age,
        "alternate_phone": worker.alternate_phone if include_phone else None,
        "skill": worker.skill,
        "experience_years": worker.experience_years,
        "bio": worker.bio,
        "timings": worker.timings,
        "hourly_rate": float(worker.hourly_rate) if worker.hourly_rate is not None else None,
        "availability": worker.availability,
        "current_status": worker.current_status,
        "profile_image": worker.profile_image,
        "city": worker.city,
        "pincode": worker.pincode,
        "location": worker.location,
        "latitude": worker.latitude if include_coords else None,
        "longitude": worker.longitude if include_coords else None,
        "rating": rating_override if rating_override is not None else worker.rating,
        "review_count": review_count,
        "total_jobs": worker.total_jobs,
        "completed_jobs": worker.completed_jobs,
        "aadhaar_verified": worker.aadhaar_verified,
        "distance_km": distance_km,
        "service_price": service_price,
        "created_at": worker.created_at,
        "preferred_language": worker.preferred_language,
    }


@router.get("", response_model=List[schemas.WorkerResponse])
def list_workers(
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Return a paginated list of active workers (authenticated users only)."""
    workers = (
        db.query(models.Worker)
        .filter(models.Worker.is_active.isnot(False))
        .order_by(models.Worker.id.asc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    return [_worker_view(w, include_email=False, include_phone=False, include_coords=False) for w in workers]


def _smart_sort_criteria(sort_by: Optional[str], haversine):
    """Build ORDER BY criteria from sort_by — a single key OR a
    comma-separated priority list like "rating,wage_asc" (the app's filter
    sheet is multi-select and numbers the picks 1., 2., …).

    Unknown keys are skipped so one bad token can't break the rest. The
    caller always appends id-asc afterwards for deterministic pagination.
    `haversine` is the distance expression when the caller supplied lat/lng;
    'location' without a reference point is skipped."""
    if not sort_by:
        return []
    criteria = []
    for key in (k.strip() for k in sort_by.split(",")):
        if key == "location" and haversine is not None:
            criteria.append(asc(haversine).nulls_last())
        elif key == "wage_asc":
            # nulls_last: workers without a rate shouldn't top "cheapest first"
            criteria.append(asc(models.Worker.hourly_rate).nulls_last())
        elif key == "wage_desc":
            criteria.append(desc(models.Worker.hourly_rate).nulls_last())
        elif key == "experience":
            criteria.append(desc(models.Worker.experience_years).nulls_last())
        elif key == "rating":
            criteria.append(desc(models.Worker.rating).nulls_last())
        elif key == "jobs":
            criteria.append(desc(models.Worker.completed_jobs).nulls_last())
    return criteria


@router.get("/smart-match", response_model=List[schemas.WorkerResponse])
def smart_match_workers(
    q: Optional[str] = None,
    min_wage: Optional[float] = None,
    max_wage: Optional[float] = None,
    min_experience: Optional[float] = None,
    min_rating: Optional[float] = None,
    min_jobs: Optional[int] = None,
    verified_only: Optional[bool] = False,
    availability: Optional[str] = None,
    sort_by: Optional[str] = None,
    lat: Optional[float] = Query(None, ge=-90, le=90),
    lng: Optional[float] = Query(None, ge=-180, le=180),
    radius: Optional[float] = Query(10.0, ge=0, le=100),
    filter_by_radius: bool = Query(True),
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    query = db.query(models.Worker).filter(models.Worker.is_active.isnot(False))

    q_term = q.strip() if q else ""
    patterns: List[str] = []
    if q_term:
        patterns = _search_patterns(q_term)
        service_match_exists = (
            db.query(models.WorkerService.id)
            .join(models.Service, models.WorkerService.service_id == models.Service.id)
            .filter(
                models.WorkerService.worker_id == models.Worker.id,
                or_(*(models.Service.service_name.ilike(p, escape="\\") for p in patterns)),
            )
            .exists()
        )
        text_clauses = [service_match_exists]
        for p in patterns:
            text_clauses.append(models.Worker.skill.ilike(p, escape="\\"))
            text_clauses.append(models.Worker.full_name.ilike(p, escape="\\"))
            text_clauses.append(models.Worker.city.ilike(p, escape="\\"))
        query = query.filter(or_(*text_clauses))
    
    # Distance expression, set only when the caller supplied a reference
    # point — used both for the radius filter and 'location' sorting.
    haversine = None
    if lat is not None and lng is not None:
        # Haversine formula in KM. Guard NULL coords and clamp acos to [-1, 1]
        # with CASE (portable across Postgres and SQLite): float rounding can
        # push acos past 1.0 for near-identical coordinates, and Postgres raises
        # "input value is out of range" instead of returning 0.
        acos_arg = (
            func.sin(func.radians(lat)) * func.sin(func.radians(models.Worker.latitude)) +
            func.cos(func.radians(lat)) * func.cos(func.radians(models.Worker.latitude)) *
            func.cos(func.radians(models.Worker.longitude) - func.radians(lng))
        )
        clamped = case((acos_arg > 1.0, 1.0), (acos_arg < -1.0, -1.0), else_=acos_arg)
        haversine = case(
            (
                and_(models.Worker.latitude.isnot(None), models.Worker.longitude.isnot(None)),
                func.acos(clamped) * 6371,
            ),
            else_=None,
        )
        if filter_by_radius:
            # Strict nearby mode (search / explicit distance filter): drop
            # workers without coordinates or outside radius.
            query = query.filter(
                models.Worker.latitude.isnot(None),
                models.Worker.longitude.isnot(None),
            )
            eff_radius = 10.0 if radius is None else min(max(radius, 0.0), 100.0)
            query = query.filter(haversine <= eff_radius)

    if min_wage is not None:
        query = query.filter(models.Worker.hourly_rate >= min_wage)
    if max_wage is not None:
        query = query.filter(models.Worker.hourly_rate <= max_wage)
    if min_experience is not None:
        query = query.filter(models.Worker.experience_years >= min_experience)
    if min_rating is not None:
        query = query.filter(models.Worker.rating >= min_rating)
    if min_jobs is not None:
        query = query.filter(or_(models.Worker.completed_jobs >= min_jobs, models.Worker.total_jobs >= min_jobs))
    if verified_only:
        query = query.filter(models.Worker.aadhaar_verified == True)
        
    if availability == 'now':
        query = query.filter(or_(models.Worker.availability == True, models.Worker.current_status == 'available'))
    elif availability == 'today':
        query = query.filter(models.Worker.current_status != 'offline')

    # Single key or comma-separated priority list; id-asc as the final
    # tiebreaker keeps skip/limit pagination deterministic. (Note: calling
    # order_by() twice REPLACES the criteria in SQLAlchemy, so everything
    # must be applied in one call — a previous version applied the location
    # sort first and then silently overwrote it here.)
    criteria = _smart_sort_criteria(sort_by, haversine)
    query = query.order_by(*criteria, models.Worker.id.asc())

    if haversine is not None:
        rows = query.add_columns(haversine.label("distance_km")).offset(skip).limit(limit).all()
        workers_with_dist = [(w, _round_distance_km(dist)) for w, dist in rows]
    else:
        workers_with_dist = [(w, None) for w in query.offset(skip).limit(limit).all()]

    service_price_by_worker: Dict[int, float] = {}
    worker_ids = [w.id for w, _ in workers_with_dist]
    rating_stats = _worker_rating_stats(db, worker_ids)
    if q_term and worker_ids:
        ws_rows = (
            db.query(
                models.WorkerService.worker_id,
                models.WorkerService.service_price,
                models.Service.base_price,
            )
            .join(models.Service, models.WorkerService.service_id == models.Service.id)
            .filter(
                models.WorkerService.worker_id.in_(worker_ids),
                or_(*(models.Service.service_name.ilike(p, escape="\\") for p in patterns)),
            )
            .order_by(
                case((models.WorkerService.service_price.isnot(None), 0), else_=1),
                models.WorkerService.id.asc(),
            )
            .all()
        )
        for wid, ws_price, base_price in ws_rows:
            if wid in service_price_by_worker:
                continue
            chosen = ws_price if ws_price is not None else base_price
            if chosen is not None:
                service_price_by_worker[wid] = float(chosen)

    results = []
    for w, dist in workers_with_dist:
        rev_count, rev_avg = rating_stats.get(w.id, (0, 0.0))
        results.append(
            _worker_view(
                w,
                include_email=False,
                include_phone=False,
                include_coords=False,
                distance_km=dist,
                service_price=service_price_by_worker.get(w.id),
                rating_override=rev_avg if rev_count > 0 else None,
                review_count=rev_count,
            )
        )
    return results


@router.get("/{worker_id}", response_model=schemas.WorkerResponse)
def get_worker(
    worker_id: int,
    lat: Optional[float] = Query(None, ge=-90, le=90),
    lng: Optional[float] = Query(None, ge=-180, le=180),
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Get a specific worker by ID (authenticated).
    Email is self-only. Phone, alternate phone, and exact GPS coordinates are
    exposed only to the worker themself or a client sharing an active or
    completed booking with that worker. When lat/lng are provided, distance_km
    is computed server-side without exposing exact coordinates."""
    worker = db.query(models.Worker).filter(models.Worker.id == worker_id).first()
    if not worker or worker.is_active is False:
        raise HTTPException(status_code=404, detail="Worker not found")
    is_self = _is_own_worker(worker_id, current)
    has_booking = _shares_booking_with_worker(db, worker_id, current)
    distance_km = None
    if (
        lat is not None
        and lng is not None
        and worker.latitude is not None
        and worker.longitude is not None
    ):
        distance_km = _round_distance_km(
            _haversine_km(lat, lng, worker.latitude, worker.longitude)
        )
    return _worker_view(
        worker,
        include_email=is_self,
        include_phone=(is_self or has_booking),
        include_coords=(is_self or has_booking),
        distance_km=distance_km,
    )

@router.put("/{worker_id}", response_model=schemas.WorkerResponse)
def update_worker(
    worker_id: int,
    worker_update: schemas.WorkerUpdate,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Update a worker's profile. Only the worker themselves may do this, and
    only editable fields are accepted (rating/counters are server-managed)."""
    if current.get("role") != "worker" or str(worker_id) != str(current.get("sub")):
        raise HTTPException(status_code=403, detail="You can only update your own worker profile")

    worker = db.query(models.Worker).filter(models.Worker.id == worker_id).first()
    if not worker:
        raise HTTPException(status_code=404, detail="Worker not found")

    data = worker_update.model_dump(exclude_unset=True)

    # Login identity cannot be rewritten from an authenticated session: email
    # gates the OTP password-reset flow, so a hijacked session that could
    # silently swap it would own the account forever. Changing it requires
    # re-verification of the new address (not built yet), so it is rejected
    # outright. Unchanged echoes from profile forms are allowed through.
    for field in ("email", "phone"):
        new_value = data.get(field)
        if new_value:
            current_value = getattr(worker, field, None)
            changed = (
                str(current_value or "").strip().lower() != str(new_value).strip().lower()
            )
            if changed:
                raise HTTPException(
                    status_code=400,
                    detail=f"{field.capitalize()} cannot be changed here — it requires verifying the new value first",
                )

    for key, value in data.items():
        if value is None:
            continue
        if hasattr(worker, key):
            setattr(worker, key, value)

    try:
        db.commit()
    except IntegrityError:
        # email/phone already taken by another worker — surface a clean 409
        # instead of an unhandled 500 on the unique constraint.
        db.rollback()
        raise HTTPException(status_code=409, detail="Email or phone is already in use by another account")
    db.refresh(worker)
    return worker
