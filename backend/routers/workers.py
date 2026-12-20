from datetime import date, time
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from typing import List, Optional, Dict, Any, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_, desc, asc, func, case
from sqlalchemy.exc import IntegrityError
import database, models, schemas
from auth import get_current_user
from booking_status import ACTIVE_STATUSES, normalize_status
from services.matching import (
    AvailabilitySlotInfo,
    DEFAULT_MAX_DISTANCE_KM,
    MAX_MATCH_CANDIDATES,
    RATING_DEFAULT_PRIOR,
    SERVICE_SYNONYM_GROUPS,
    WorkerCandidate,
    canonical_service_groups,
    compute_population_rating_mean,
    compute_skill_score,
    expand_search_terms,
    haversine_km,
    is_new_worker,
    normalize_text,
    primary_canonical_service,
    rank_workers,
)
from services.price_fairness import (
    compute_price_fairness,
    resolve_area_key,
    resolve_service_key,
    to_valid_price,
)
from rate_limit import limiter
from services.audit import record_audit_log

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
    # Only expose phone & exact GPS while a booking is ACTIVE — never after
    # completion/cancellation/terminal states.
    return any(normalize_status(s) in ACTIVE_STATUSES for (s,) in rows)


def _round_distance_km(dist: Optional[float]) -> Optional[float]:
    if dist is None:
        return None
    return round(max(0.0, float(dist)), 2)


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    return haversine_km(lat1, lng1, lat2, lng2)


# Kept as module alias for callers importing _SERVICE_SYNONYM_GROUPS directly.
_SERVICE_SYNONYM_GROUPS = SERVICE_SYNONYM_GROUPS


def _search_patterns(term: str) -> List[str]:
    """Expand common worker-role/service word pairs (e.g. 'Plumber' <-> 'Plumbing')
    so searches match actual database records deterministically."""
    return [f"%{_escape_like(t)}%" for t in expand_search_terms(term)]


def _worker_availability_map(
    db: Session,
    worker_ids: List[int],
) -> Dict[int, Tuple[AvailabilitySlotInfo, ...]]:
    """Batch-fetch weekly availability slots for all candidate workers (1 query)."""
    if not worker_ids:
        return {}
    rows = (
        db.query(
            models.WorkerAvailability.worker_id,
            models.WorkerAvailability.available_day,
            models.WorkerAvailability.start_time,
            models.WorkerAvailability.end_time,
            models.WorkerAvailability.is_available,
        )
        .filter(models.WorkerAvailability.worker_id.in_(worker_ids))
        .all()
    )
    grouped: Dict[int, List[AvailabilitySlotInfo]] = {}
    for wid, day, start_t, end_t, is_avail in rows:
        grouped.setdefault(wid, []).append(
            AvailabilitySlotInfo(
                available_day=day,
                start_time=start_t,
                end_time=end_t,
                is_available=bool(is_avail) if is_avail is not None else True,
            )
        )
    return {wid: tuple(slots) for wid, slots in grouped.items()}


def _worker_services_info(
    db: Session,
    worker_ids: List[int],
    q_term: str,
) -> Tuple[Dict[int, Tuple[str, ...]], Dict[int, Tuple[Optional[float], Optional[float], int]]]:
    """Batch-fetch linked services and query-matched pricing (1 joined query).

    Returns:
      - linked_names: {worker_id: (service_name, ...)} for structured skill matching
      - matched_price: {worker_id: (explicit_ws_price, catalog_base_price, service_id)}
        for the best service row matching `q_term` (explicit service_price first).
    """
    if not worker_ids:
        return {}, {}
    rows = (
        db.query(
            models.WorkerService.worker_id,
            models.WorkerService.service_id,
            models.WorkerService.service_price,
            models.Service.service_name,
            models.Service.base_price,
        )
        .join(models.Service, models.WorkerService.service_id == models.Service.id)
        .filter(models.WorkerService.worker_id.in_(worker_ids))
        .order_by(
            case((models.WorkerService.service_price.isnot(None), 0), else_=1),
            models.WorkerService.id.asc(),
        )
        .all()
    )
    linked_names: Dict[int, List[str]] = {}
    matched_price: Dict[int, Tuple[Optional[float], Optional[float], int]] = {}
    q_norm = normalize_text(q_term)
    for wid, sid, ws_price, svc_name, base_price in rows:
        if svc_name:
            linked_names.setdefault(wid, []).append(svc_name)
        if q_norm and wid not in matched_price and svc_name:
            if compute_skill_score(q_norm, None, (svc_name,)) > 0.0:
                ws_f = float(ws_price) if ws_price is not None else None
                base_f = float(base_price) if base_price is not None else None
                matched_price[wid] = (ws_f, base_f, int(sid))
    return {wid: tuple(names) for wid, names in linked_names.items()}, matched_price


def _global_rating_mean(db: Session) -> float:
    """Scalar fallback average rating across active workers with valid reviews."""
    avg = (
        db.query(func.avg(models.RatingReview.rating))
        .join(models.Worker, models.Worker.id == models.RatingReview.worker_id)
        .filter(
            models.Worker.is_active.isnot(False),
            models.RatingReview.rating.isnot(None),
            or_(
                models.RatingReview.reviewer_role == "user",
                models.RatingReview.reviewer_role.is_(None),
            ),
        )
        .scalar()
    )
    if avg is None:
        return RATING_DEFAULT_PRIOR
    return max(0.0, min(5.0, float(avg)))


def _area_matches(target_area: Tuple[str, str], peer_pincode: Optional[str], peer_city: Optional[str]) -> bool:
    kind, value = target_area
    if kind == "pincode":
        return normalize_text(peer_pincode) == value
    return normalize_text(peer_city) == value


def _compute_price_fairness_batch(
    db: Session,
    workers: List[models.Worker],
    matched_service_info: Dict[int, Tuple[Optional[float], Optional[float], int]],
) -> Dict[int, Dict[str, Any]]:
    """Compute R2.4 price fairness for a page of workers in at most 2 SQL queries.

    Strict invariants:
      - Fixed `worker_services.service_price` is compared ONLY against explicit
        `worker_services.service_price` for the SAME `service_id` in the same area.
      - General `workers.hourly_rate` is compared ONLY against `workers.hourly_rate`
        for the SAME canonical skill in the same area.
      - Catalog `services.base_price` alone is never treated as a peer average.
      - At least 3 valid positive comparable prices are required; otherwise
        `price_fairness = "insufficient_data"`.
    """
    if not workers:
        return {}

    target_specs: Dict[int, Tuple[Optional[float], Optional[str], Optional[Tuple[str, object]], Optional[Tuple[str, str]]]] = {}
    need_hourly_pins: set = set()
    need_hourly_cities: set = set()
    need_service_ids: set = set()
    need_service_pins: set = set()
    need_service_cities: set = set()

    for w in workers:
        area_key = resolve_area_key(w.pincode, w.city)
        svc_info = matched_service_info.get(w.id)
        if svc_info is not None:
            ws_price, base_price, svc_id = svc_info
            if to_valid_price(ws_price) is not None:
                svc_key = resolve_service_key(svc_id, w.skill, "service")
                target_specs[w.id] = (ws_price, "service", svc_key, area_key)
                if area_key is not None and svc_key is not None:
                    need_service_ids.add(svc_id)
                    if area_key[0] == "pincode":
                        need_service_pins.add(area_key[1])
                    else:
                        need_service_cities.add(area_key[1])
                continue
            if base_price is not None:
                # Worker card displays catalog base_price (not worker-set quote or hourly_rate).
                target_specs[w.id] = (base_price, "service", None, area_key)
                continue

        hr_val = float(w.hourly_rate) if w.hourly_rate is not None else None
        svc_key = resolve_service_key(None, w.skill, "hourly")
        target_specs[w.id] = (hr_val, "hourly", svc_key, area_key)
        if to_valid_price(hr_val) is not None and area_key is not None and svc_key is not None:
            if area_key[0] == "pincode":
                need_hourly_pins.add(area_key[1])
            else:
                need_hourly_cities.add(area_key[1])

    hourly_peers: List[Tuple[Optional[str], Optional[str], Optional[str], Any]] = []
    if need_hourly_pins or need_hourly_cities:
        area_clauses = []
        if need_hourly_pins:
            area_clauses.append(func.lower(func.trim(models.Worker.pincode)).in_(need_hourly_pins))
        if need_hourly_cities:
            area_clauses.append(func.lower(func.trim(models.Worker.city)).in_(need_hourly_cities))
        rows = (
            db.query(
                models.Worker.pincode,
                models.Worker.city,
                models.Worker.skill,
                models.Worker.hourly_rate,
            )
            .filter(
                models.Worker.is_active.isnot(False),
                models.Worker.hourly_rate.isnot(None),
                models.Worker.hourly_rate > 0,
                or_(*area_clauses),
            )
            .all()
        )
        for pin, city, skill, rate in rows:
            hourly_peers.append((pin, city, primary_canonical_service(skill), rate))

    service_peers: List[Tuple[Optional[str], Optional[str], int, Any]] = []
    if need_service_ids and (need_service_pins or need_service_cities):
        area_clauses = []
        if need_service_pins:
            area_clauses.append(func.lower(func.trim(models.Worker.pincode)).in_(need_service_pins))
        if need_service_cities:
            area_clauses.append(func.lower(func.trim(models.Worker.city)).in_(need_service_cities))
        rows = (
            db.query(
                models.Worker.pincode,
                models.Worker.city,
                models.WorkerService.service_id,
                models.WorkerService.service_price,
            )
            .join(models.Worker, models.Worker.id == models.WorkerService.worker_id)
            .filter(
                models.Worker.is_active.isnot(False),
                models.WorkerService.service_id.in_(need_service_ids),
                models.WorkerService.service_price.isnot(None),
                models.WorkerService.service_price > 0,
                or_(*area_clauses),
            )
            .all()
        )
        for pin, city, sid, price in rows:
            service_peers.append((pin, city, int(sid), price))

    out: Dict[int, Dict[str, Any]] = {}
    for w in workers:
        t_price, t_unit, t_svc_key, t_area = target_specs[w.id]
        if t_area is None or t_svc_key is None or to_valid_price(t_price) is None:
            out[w.id] = compute_price_fairness(t_price, [], price_unit=t_unit).to_dict()
            continue

        if t_unit == "service":
            target_sid = t_svc_key[1]
            comps = [
                price
                for pin, city, sid, price in service_peers
                if sid == target_sid and _area_matches(t_area, pin, city)
            ]
        else:
            target_canon = t_svc_key[1]
            comps = [
                rate
                for pin, city, canon, rate in hourly_peers
                if canon == target_canon and _area_matches(t_area, pin, city)
            ]
        out[w.id] = compute_price_fairness(t_price, comps, price_unit=t_unit).to_dict()
    return out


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
    match_score: Optional[float] = None,
    is_new_worker_flag: Optional[bool] = None,
    is_exploration_slot: Optional[bool] = None,
    price_fairness: Optional[Dict[str, Any]] = None,
    include_private: bool = False,
) -> Dict[str, Any]:
    """Serialize a worker while protecting private contact/coordinate data.
    Email is self-only. Phone/alternate_phone/exact coordinates/age/pincode/
    street location are returned only to the worker themself, an admin, or a
    client who shares an active booking with that worker."""
    return {
        "id": worker.id,
        "full_name": worker.full_name,
        "phone": worker.phone if include_phone else None,
        "email": worker.email if include_email else None,
        "age": worker.age if include_private else None,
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
        "pincode": worker.pincode if include_private else None,
        "location": worker.location if include_private else None,
        "latitude": worker.latitude if include_coords else None,
        "longitude": worker.longitude if include_coords else None,
        "rating": rating_override if rating_override is not None else worker.rating,
        "review_count": review_count,
        "total_jobs": worker.total_jobs,
        "completed_jobs": worker.completed_jobs,
        "aadhaar_verified": worker.aadhaar_verified,
        "distance_km": distance_km,
        "service_price": service_price,
        "match_score": round(match_score, 4) if match_score is not None else None,
        "is_new_worker": is_new_worker_flag,
        "is_exploration_slot": is_exploration_slot,
        "price_fairness": price_fairness,
        "verified": worker.verified,
        "practical_passed": worker.practical_passed if include_email else None,
        "created_at": worker.created_at,
        "preferred_language": worker.preferred_language,
    }


@router.get("", response_model=List[schemas.WorkerResponse])
@limiter.limit("60/minute")
def list_workers(
    request: Request,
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
@limiter.limit("60/minute")
def smart_match_workers(
    request: Request,
    q: Optional[str] = Query(None, max_length=100),
    min_wage: Optional[float] = Query(None, ge=0, le=10_000_000),
    max_wage: Optional[float] = Query(None, ge=0, le=10_000_000),
    min_experience: Optional[float] = Query(None, ge=0, le=80),
    min_rating: Optional[float] = Query(None, ge=0, le=5),
    min_jobs: Optional[int] = Query(None, ge=0),
    verified_only: Optional[bool] = False,
    availability: Optional[str] = Query(None, max_length=20),
    requested_date: Optional[date] = None,
    requested_time: Optional[time] = None,
    sort_by: Optional[str] = Query(None, max_length=120),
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
    q_groups = canonical_service_groups(q_term) if q_term else set()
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
            if not q_groups:
                # Preserve name/city lookup for non-service queries while preventing
                # service searches (e.g. "Plumber") from returning unrelated trades.
                text_clauses.append(models.Worker.full_name.ilike(p, escape="\\"))
                text_clauses.append(models.Worker.city.ilike(p, escape="\\"))
        query = query.filter(or_(*text_clauses))

    # Distance expression, set only when the caller supplied a reference
    # point — used for radius filtering, distance display, R2.1 scoring,
    # and explicit 'location' sorting.
    haversine = None
    eff_radius = DEFAULT_MAX_DISTANCE_KM if radius is None else min(max(float(radius), 0.0), 100.0)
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
        query = query.filter(models.Worker.aadhaar_verified.is_(True), models.Worker.practical_passed)

    if availability == 'now':
        query = query.filter(or_(models.Worker.availability == True, models.Worker.current_status == 'available'))
    elif availability == 'today':
        query = query.filter(models.Worker.current_status != 'offline')

    # Preserve explicit user-selected sorting; otherwise apply R2.1 composite
    # matching + R2.3 deterministic new-worker exploration.
    criteria = _smart_sort_criteria(sort_by, haversine)
    explicit_sort = len(criteria) > 0

    if explicit_sort:
        query = query.order_by(*criteria, models.Worker.id.asc())
        if haversine is not None:
            rows = query.add_columns(haversine.label("distance_km")).offset(skip).limit(limit).all()
            workers_with_dist = [(w, _round_distance_km(dist)) for w, dist in rows]
        else:
            workers_with_dist = [(w, None) for w in query.offset(skip).limit(limit).all()]

        worker_ids = [w.id for w, _ in workers_with_dist]
        rating_stats = _worker_rating_stats(db, worker_ids)
        availability_map = _worker_availability_map(db, worker_ids)
        linked_services_map, matched_service_info = _worker_services_info(db, worker_ids, q_term)

        candidate_objs = [
            WorkerCandidate(
                worker_id=w.id,
                skill=w.skill,
                linked_services=linked_services_map.get(w.id, ()),
                distance_km=dist,
                rating_avg=rating_stats.get(w.id, (0, 0.0))[1] if rating_stats.get(w.id, (0, 0.0))[0] > 0 else None,
                review_count=rating_stats.get(w.id, (0, 0.0))[0],
                availability=w.availability,
                current_status=w.current_status,
                availability_slots=availability_map.get(w.id, ()),
                completed_jobs=w.completed_jobs,
                created_at=w.created_at,
                is_active=w.is_active is not False,
            )
            for w, dist in workers_with_dist
        ]
        pop_mean = (
            compute_population_rating_mean(candidate_objs)
            if any(c.review_count > 0 for c in candidate_objs)
            else _global_rating_mean(db)
        )
        scored_by_id = {
            sc.worker_id: sc
            for sc in rank_workers(
                candidate_objs,
                query=q_term or None,
                max_distance_km=eff_radius,
                requested_date=requested_date,
                requested_time=requested_time,
                availability_filter=availability,
                population_rating_mean=pop_mean,
                enable_exploration=False,
            )
        }
        page_pairs = [
            (w, dist, scored_by_id.get(w.id))
            for w, dist in workers_with_dist
            if not q_groups or compute_skill_score(q_term, w.skill, linked_services_map.get(w.id, ())) > 0.0
        ]
    else:
        pre_order = []
        if haversine is not None:
            pre_order.append(asc(haversine).nulls_last())
        pre_order.append(desc(models.Worker.rating).nulls_last())
        # Break pool-cutoff ties by immediate availability before arbitrary IDs.
        # Future requests depend on schedule rows, not the current busy flag.
        if requested_date is None and requested_time is None:
            ready = and_(models.Worker.availability.is_(True), models.Worker.current_status == "available")
            pre_order.append(case((ready, 0), else_=1))
        pre_order.append(models.Worker.id.asc())
        query = query.order_by(*pre_order)

        if haversine is not None:
            rows = query.add_columns(haversine.label("distance_km")).limit(MAX_MATCH_CANDIDATES).all()
            pool_with_dist = [(w, _round_distance_km(dist)) for w, dist in rows]
        else:
            pool_with_dist = [(w, None) for w in query.limit(MAX_MATCH_CANDIDATES).all()]

        pool_ids = [w.id for w, _ in pool_with_dist]
        rating_stats = _worker_rating_stats(db, pool_ids)
        availability_map = _worker_availability_map(db, pool_ids)
        linked_services_map, matched_service_info = _worker_services_info(db, pool_ids, q_term)

        worker_by_id: Dict[int, models.Worker] = {}
        dist_by_id: Dict[int, Optional[float]] = {}
        candidate_objs: List[WorkerCandidate] = []
        for w, dist in pool_with_dist:
            linked = linked_services_map.get(w.id, ())
            if q_groups and compute_skill_score(q_term, w.skill, linked) <= 0.0:
                # Filter out rare SQL substring false positives (e.g. short tokens like 'ac').
                continue
            worker_by_id[w.id] = w
            dist_by_id[w.id] = dist
            cnt, avg = rating_stats.get(w.id, (0, 0.0))
            candidate_objs.append(
                WorkerCandidate(
                    worker_id=w.id,
                    skill=w.skill,
                    linked_services=linked,
                    distance_km=dist,
                    rating_avg=avg if cnt > 0 else None,
                    review_count=cnt,
                    availability=w.availability,
                    current_status=w.current_status,
                    availability_slots=availability_map.get(w.id, ()),
                    completed_jobs=w.completed_jobs,
                    created_at=w.created_at,
                    is_active=w.is_active is not False,
                )
            )

        pop_mean = (
            compute_population_rating_mean(candidate_objs)
            if any(c.review_count > 0 for c in candidate_objs)
            else _global_rating_mean(db)
        )
        rotation_key = f"{current.get('role', 'user')}:{current.get('sub', '')}:{normalize_text(q_term)}"
        ranked = rank_workers(
            candidate_objs,
            query=q_term or None,
            max_distance_km=eff_radius,
            requested_date=requested_date,
            requested_time=requested_time,
            availability_filter=availability,
            population_rating_mean=pop_mean,
            enable_exploration=True,
            rotation_key=rotation_key,
        )
        sliced = ranked[skip : skip + limit]
        page_pairs = [(worker_by_id[sc.worker_id], dist_by_id[sc.worker_id], sc) for sc in sliced]

    page_workers = [w for w, _, _ in page_pairs]
    fairness_map = _compute_price_fairness_batch(db, page_workers, matched_service_info)

    results = []
    for w, dist, sc in page_pairs:
        rev_count, rev_avg = rating_stats.get(w.id, (0, 0.0))
        svc_price: Optional[float] = None
        svc_info = matched_service_info.get(w.id)
        if svc_info is not None:
            ws_p, base_p, _ = svc_info
            chosen = ws_p if ws_p is not None else base_p
            if chosen is not None:
                svc_price = float(chosen)
        results.append(
            _worker_view(
                w,
                include_email=False,
                include_phone=False,
                include_coords=False,
                distance_km=dist,
                service_price=svc_price,
                rating_override=rev_avg if rev_count > 0 else None,
                review_count=rev_count,
                match_score=sc.match_score if sc is not None else None,
                is_new_worker_flag=sc.is_new_worker if sc is not None else is_new_worker(w.completed_jobs, w.created_at),
                is_exploration_slot=sc.is_exploration_slot if sc is not None else False,
                price_fairness=fairness_map.get(w.id),
            )
        )
    return results


@router.get("/{worker_id}", response_model=schemas.WorkerResponse)
@limiter.limit("60/minute")
def get_worker(
    request: Request,
    worker_id: int,
    lat: Optional[float] = Query(None, ge=-90, le=90),
    lng: Optional[float] = Query(None, ge=-180, le=180),
    q: Optional[str] = None,
    db: Session = Depends(database.get_db),
    current: Dict[str, Any] = Depends(get_current_user),
):
    """Get a specific worker by ID (authenticated).
    Email is self-only. Phone, alternate phone, and exact GPS coordinates are
    exposed only to the worker themself or a client sharing an active booking."""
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
    q_term = q.strip() if q else ""
    rating_stats = _worker_rating_stats(db, [worker.id])
    rev_count, rev_avg = rating_stats.get(worker.id, (0, 0.0))
    _, matched_service_info = _worker_services_info(db, [worker.id], q_term)
    fairness_map = _compute_price_fairness_batch(db, [worker], matched_service_info)
    svc_price: Optional[float] = None
    svc_info = matched_service_info.get(worker.id)
    if svc_info is not None:
        ws_p, base_p, _ = svc_info
        chosen = ws_p if ws_p is not None else base_p
        if chosen is not None:
            svc_price = float(chosen)
    is_admin = current.get("role") == "admin"
    return _worker_view(
        worker,
        include_email=is_self,
        include_phone=(is_self or has_booking),
        include_coords=(is_self or has_booking),
        distance_km=distance_km,
        service_price=svc_price,
        rating_override=rev_avg if rev_count > 0 else None,
        review_count=rev_count,
        is_new_worker_flag=is_new_worker(worker.completed_jobs, worker.created_at),
        price_fairness=fairness_map.get(worker.id),
        include_private=(is_self or has_booking or is_admin),
    )

@router.put("/{worker_id}", response_model=schemas.WorkerResponse)
@limiter.limit("15/minute")
def update_worker(
    request: Request,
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

    record_audit_log(
        db,
        action="worker.profile_update",
        actor_id=worker.id,
        actor_role="worker",
        description=f"Worker updated profile (ID: WKR{worker.id:03d})",
        resource_type="worker",
        resource_id=worker.id,
        result="success",
        request=request,
        details={"fields": sorted(data.keys())},
    )
    try:
        db.commit()
    except IntegrityError:
        # email/phone already taken by another worker — surface a clean 409
        # instead of an unhandled 500 on the unique constraint.
        db.rollback()
        raise HTTPException(status_code=409, detail="Email or phone is already in use by another account")
    db.refresh(worker)
    return _worker_view(
        worker,
        include_email=True,
        include_phone=True,
        include_coords=True,
        include_private=True,
    )
