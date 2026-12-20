"""R2.1 composite worker matching and R2.3 deterministic new-worker exploration.

This module is pure domain logic (no FastAPI or database session dependencies)
so the exact same implementation powers:
  - GET /workers/smart-match (backend/routers/workers.py)
  - The R2.2 evaluation script (backend/evaluation/evaluate_matching.py)
  - Focused unit tests (backend/tests/test_matching.py)
"""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

# ---------------------------------------------------------------------------
# Central R2.1 matching configuration (weights sum to 1.0)
# ---------------------------------------------------------------------------
MATCH_WEIGHT_SKILL: float = 0.40
MATCH_WEIGHT_DISTANCE: float = 0.25
MATCH_WEIGHT_RATING: float = 0.20
MATCH_WEIGHT_AVAILABILITY: float = 0.15

# Skill relevance scores (0.0 to 1.0)
SKILL_SCORE_EXACT: float = 1.00
SKILL_SCORE_SYNONYM: float = 0.85
SKILL_SCORE_RELATED: float = 0.60
SKILL_SCORE_NONE: float = 0.00

# Distance normalization constants (matches smart-match default radius=10.0)
EARTH_RADIUS_KM: float = 6371.0
DEFAULT_MAX_DISTANCE_KM: float = 10.0

# Bayesian rating smoothing prior constants
RATING_MIN_REVIEW_CONFIDENCE: float = 5.0  # m
RATING_DEFAULT_PRIOR: float = 3.0          # C fallback when population has 0 valid reviews
RATING_MAX_STARS: float = 5.0

# Availability scores (0.0 to 1.0)
AVAILABILITY_SCORE_AVAILABLE: float = 1.00
AVAILABILITY_SCORE_UNCONFIRMED: float = 0.50
AVAILABILITY_SCORE_UNAVAILABLE: float = 0.00

# ---------------------------------------------------------------------------
# Central R2.3 new-worker exploration configuration
# ---------------------------------------------------------------------------
NEW_WORKER_MAX_COMPLETED_JOBS: int = 5
NEW_WORKER_MAX_ACCOUNT_AGE_DAYS: int = 30
EXPLORATION_TOP_K: int = 3
MAX_EXPLORATION_SLOTS: int = 1

# Guard against loading an unbounded number of candidates during ranking
MAX_MATCH_CANDIDATES: int = 500

# Canonical English/Telugu/Hindi trade synonym groups (shared with workers router)
SERVICE_SYNONYM_GROUPS: Tuple[Tuple[str, ...], ...] = (
    ("plumber", "plumbing", "pipe", "tap", "leak", "ప్లంబర్", "ప్లంబెర్", "ప్లంబింగ్", "ప్లంబరింగ్", "నల్లా", "పైపు", "प्लंबर"),
    ("electrician", "electrical", "wiring", "switch", "ఎలక్ట్రీషియన్", "ఎలక్ట్రిషియన్", "ఎలెక్ట్రీషియన్", "ఎలెక్ట్రిషియన్", "ఎలక్ట్రికల్", "కరెంట్", "వైరింగ్", "इलेक्ट्रीशियन"),
    ("carpenter", "carpentry", "కార్పెంటర్", "వడ్రంగి", "కార్పెంటరీ", "बढ़ई"),
    ("painter", "painting", "పెయింటర్", "పెయింటింగ్", "పెయింట్", "రంగు", "पेंटर"),
    ("cleaner", "cleaning", "క్లీనర్", "క్లీనింగ్", "శుభ్రం", "పనిమనిషి", "सफाई"),
    ("gardener", "gardening", "గార్డనర్", "తోటమాలి", "గార్డెనింగ్", "माली"),
    ("mechanic", "mechanical", "మెకానిక్", "మెకానికల్", "బైక్ రిపేర్", "కార్ రిపేర్", "मैकेनिक"),
    ("tailor", "tailoring", "టైలర్", "టైలరింగ్", "కుట్టు", "दर्जी"),
    ("cook", "cooking", "కుక్", "వంట", "వంటమనిషి", "रसोइया"),
    ("ac repair", "ac", "air conditioner", "ఏసీ", "ఏసీ రిపేర్", "ఏసి", "एसी रिपेयर"),
)

# Canonical group key -> closely related canonical group keys (0.60 skill score)
RELATED_SERVICE_MAP: Dict[str, Tuple[str, ...]] = {
    "plumber": ("ac repair", "electrician"),
    "electrician": ("ac repair",),
    "ac repair": ("electrician", "mechanic"),
    "mechanic": ("ac repair",),
    "carpenter": ("painter",),
    "painter": ("carpenter", "cleaner"),
    "cleaner": ("gardener",),
    "gardener": ("cleaner",),
}

DAY_NAMES: Dict[str, str] = {
    "monday": "monday", "mon": "monday",
    "tuesday": "tuesday", "tue": "tuesday", "tues": "tuesday",
    "wednesday": "wednesday", "wed": "wednesday",
    "thursday": "thursday", "thu": "thursday", "thur": "thursday", "thurs": "thursday",
    "friday": "friday", "fri": "friday",
    "saturday": "saturday", "sat": "saturday",
    "sunday": "sunday", "sun": "sunday",
}

_SPLIT_SKILLS_RE = re.compile(r"[,;/|&]+")
_WHITESPACE_RE = re.compile(r"\s+")
_ASCII_TOKEN_RE = re.compile(r"^[a-z0-9 ]+$")


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class AvailabilitySlotInfo:
    available_day: Optional[str]
    start_time: Optional[time]
    end_time: Optional[time]
    is_available: bool = True


@dataclass(frozen=True)
class WorkerCandidate:
    worker_id: int
    skill: Optional[str] = None
    linked_services: Tuple[str, ...] = ()
    distance_km: Optional[float] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    rating_avg: Optional[float] = None
    review_count: int = 0
    availability: Optional[bool] = None
    current_status: Optional[str] = None
    availability_slots: Tuple[AvailabilitySlotInfo, ...] = ()
    completed_jobs: Optional[int] = 0
    created_at: Optional[datetime] = None
    is_active: bool = True


@dataclass(frozen=True)
class ScoredCandidate:
    worker_id: int
    skill_score: float
    distance_score: float
    rating_score: float
    availability_score: float
    match_score: float
    bayesian_rating: float
    distance_km: Optional[float]
    review_count: int
    is_new_worker: bool
    is_exploration_slot: bool = False
    completed_jobs: int = 0


# ---------------------------------------------------------------------------
# Text & canonical service helpers
# ---------------------------------------------------------------------------
def normalize_text(value: Optional[str]) -> str:
    if not value:
        return ""
    return _WHITESPACE_RE.sub(" ", str(value).strip().lower())


def _term_in_text(term: str, normalized_text: str) -> bool:
    """Match a synonym term inside normalized text.

    Short pure-ASCII terms (e.g. 'ac') require word boundaries so unrelated
    words such as 'teacher' or 'place' never false-match. Indic/multi-word
    terms use substring matching so inflected forms still match."""
    if not term or not normalized_text:
        return False
    if _ASCII_TOKEN_RE.match(term) and len(term) <= 3:
        return re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", normalized_text) is not None
    return term in normalized_text


def canonical_service_groups(text: Optional[str]) -> Set[str]:
    """Return canonical service group heads matched by `text`."""
    norm = normalize_text(text)
    if not norm:
        return set()
    matched: Set[str] = set()
    for group in SERVICE_SYNONYM_GROUPS:
        if any(_term_in_text(word, norm) for word in group):
            matched.add(group[0])
    return matched


def primary_canonical_service(text: Optional[str]) -> Optional[str]:
    """Return a single canonical service key for grouping, or normalized text."""
    norm = normalize_text(text)
    if not norm:
        return None
    for group in SERVICE_SYNONYM_GROUPS:
        if any(_term_in_text(word, norm) for word in group):
            return group[0]
    return norm


def _split_service_labels(skill: Optional[str], linked_services: Sequence[str]) -> Tuple[List[str], List[str]]:
    """Return (normalized linked services, normalized worker skill tokens)."""
    linked = [normalize_text(s) for s in linked_services if normalize_text(s)]
    raw_skill = normalize_text(skill)
    skill_tokens = [t.strip() for t in _SPLIT_SKILLS_RE.split(raw_skill) if t.strip()] if raw_skill else []
    if raw_skill and raw_skill not in skill_tokens:
        skill_tokens.insert(0, raw_skill)
    return linked, skill_tokens


def expand_search_terms(term: str) -> List[str]:
    """Expand a search query with its canonical English/Telugu synonyms."""
    norm = normalize_text(term)
    if not norm:
        return []
    terms = [term.strip()]
    seen = {norm}
    for group in SERVICE_SYNONYM_GROUPS:
        if any(_term_in_text(word, norm) for word in group):
            for word in group:
                if word not in seen:
                    seen.add(word)
                    terms.append(word)
    return terms


# ---------------------------------------------------------------------------
# R2.1 component scores
# ---------------------------------------------------------------------------
def compute_skill_score(
    query: Optional[str],
    worker_skill: Optional[str],
    linked_services: Sequence[str] = (),
) -> float:
    """Compute structured skill relevance in [0.0, 1.0].

    When no service query is supplied (default browse), returns 1.0 so every
    eligible worker shares an equal baseline. When a query IS supplied,
    structured `worker_services` mappings are evaluated before `worker.skill`:
      - Exact match: 1.00
      - Recognized equivalent / synonym (incl. Telugu): 0.85
      - Closely related skill: 0.60
      - No meaningful match: 0.00
    """
    q_norm = normalize_text(query)
    if not q_norm:
        return SKILL_SCORE_EXACT

    linked, skill_tokens = _split_service_labels(worker_skill, linked_services)
    all_structured = linked + skill_tokens
    if not all_structured:
        return SKILL_SCORE_NONE

    # 1. Exact match on structured linked service or worker skill token.
    if q_norm in linked or q_norm in skill_tokens:
        return SKILL_SCORE_EXACT

    q_groups = canonical_service_groups(q_norm)

    # Check structured linked services first, then worker skill tokens.
    for labels in (linked, skill_tokens):
        for label in labels:
            if not q_groups:
                # Non-catalog custom service: exact phrase containment in structured
                # service name only (not broad fuzzy matching).
                if len(q_norm) >= 3 and _term_in_text(q_norm, label):
                    return SKILL_SCORE_EXACT if label == q_norm else SKILL_SCORE_SYNONYM
                continue
            label_groups = canonical_service_groups(label)
            if q_groups & label_groups:
                return SKILL_SCORE_SYNONYM

    if not q_groups:
        return SKILL_SCORE_NONE

    # 3. Closely related trade match.
    related_targets: Set[str] = set()
    for g in q_groups:
        related_targets.update(RELATED_SERVICE_MAP.get(g, ()))
    if related_targets:
        for labels in (linked, skill_tokens):
            for label in labels:
                if canonical_service_groups(label) & related_targets:
                    return SKILL_SCORE_RELATED

    return SKILL_SCORE_NONE


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in kilometers using the Haversine formula (R = 6371 km)."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    a = max(0.0, min(1.0, a))
    return 2.0 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def compute_distance_score(
    distance_km: Optional[float],
    max_distance_km: Optional[float] = DEFAULT_MAX_DISTANCE_KM,
) -> float:
    """Normalize geographic distance into [0.0, 1.0]: D = max(0, 1 - d / Rmax).

    Missing distance returns 0.0 (never fabricates proximity)."""
    if distance_km is None or not math.isfinite(distance_km):
        return 0.0
    d = max(0.0, float(distance_km))
    r_max = DEFAULT_MAX_DISTANCE_KM if max_distance_km is None else float(max_distance_km)
    if r_max <= 0.0:
        return 1.0 if d == 0.0 else 0.0
    return max(0.0, min(1.0, 1.0 - (d / r_max)))


def compute_population_rating_mean(candidates: Iterable[WorkerCandidate]) -> float:
    """Compute review-weighted global average rating C across candidates with valid reviews.

    Falls back to RATING_DEFAULT_PRIOR (3.0) when no valid reviews exist."""
    total_count = 0
    total_sum = 0.0
    for c in candidates:
        if c.review_count and c.review_count > 0 and c.rating_avg is not None and math.isfinite(c.rating_avg):
            clamped_avg = max(0.0, min(RATING_MAX_STARS, float(c.rating_avg)))
            total_count += int(c.review_count)
            total_sum += clamped_avg * int(c.review_count)
    if total_count <= 0:
        return RATING_DEFAULT_PRIOR
    return max(0.0, min(RATING_MAX_STARS, total_sum / total_count))


def compute_bayesian_rating(
    rating_avg: Optional[float],
    review_count: int,
    population_mean: float,
    min_review_confidence: float = RATING_MIN_REVIEW_CONFIDENCE,
) -> Tuple[float, float]:
    """Return (bayesian_rating_0_to_5, normalized_rating_score_0_to_1).

    R = (v / (v + m)) * r + (m / (v + m)) * C
    RatingScore = R / 5
    """
    v = max(0, int(review_count or 0))
    m = max(0.0, float(min_review_confidence))
    c_prior = max(0.0, min(RATING_MAX_STARS, float(population_mean)))
    if v == 0 or rating_avg is None or not math.isfinite(rating_avg):
        r_smoothed = c_prior
    else:
        r_actual = max(0.0, min(RATING_MAX_STARS, float(rating_avg)))
        denom = v + m
        r_smoothed = ((v / denom) * r_actual + (m / denom) * c_prior) if denom > 0 else r_actual
    r_smoothed = max(0.0, min(RATING_MAX_STARS, r_smoothed))
    return r_smoothed, r_smoothed / RATING_MAX_STARS


def _canonical_day(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    return DAY_NAMES.get(str(value).strip().lower())


def _slot_covers(slot: AvailabilitySlotInfo, target_day: str, target_time: Optional[time]) -> bool:
    if not slot.is_available:
        return False
    slot_day = _canonical_day(slot.available_day)
    if slot_day != target_day:
        return False
    if target_time is None:
        return True
    if slot.start_time is not None and target_time < slot.start_time:
        return False
    if slot.end_time is not None and target_time > slot.end_time:
        return False
    return True


def compute_availability_score(
    availability: Optional[bool],
    current_status: Optional[str],
    slots: Sequence[AvailabilitySlotInfo] = (),
    requested_date: Optional[date] = None,
    requested_time: Optional[time] = None,
    availability_filter: Optional[str] = None,
    now: Optional[datetime] = None,
) -> float:
    """Evaluate actual worker availability flags and weekly schedule slots.

      - 1.00: clearly available for the requested time / current search
      - 0.50: availability cannot be confirmed
      - 0.00: clearly unavailable for the requested time / current search
    """
    if availability is False:
        return AVAILABILITY_SCORE_UNAVAILABLE

    status = normalize_text(current_status)
    # Offline workers are blocked by booking validation (_validate_worker_bookable).
    if status == "offline":
        return AVAILABILITY_SCORE_UNAVAILABLE

    # Busy right now is unavailable for immediate searches (not necessarily future dates).
    if status == "busy" and requested_date is None:
        return AVAILABILITY_SCORE_UNAVAILABLE

    # Explicit date/time requested by customer -> prioritize weekly schedule slots.
    if requested_date is not None:
        target_day = DAY_NAMES.get(requested_date.strftime("%A").lower())
        if slots:
            if target_day and any(_slot_covers(s, target_day, requested_time) for s in slots):
                return AVAILABILITY_SCORE_AVAILABLE
            return AVAILABILITY_SCORE_UNAVAILABLE
        # No schedule rows configured -> cannot confirm availability for this specific slot.
        return AVAILABILITY_SCORE_UNCONFIRMED

    # Caller explicitly filtered availability=now/today with no specific date.
    if availability_filter in ("now", "today"):
        ref = now or datetime.now()
        today_name = DAY_NAMES.get(ref.strftime("%A").lower())
        check_time = ref.time().replace(microsecond=0) if availability_filter == "now" else None
        if slots:
            if today_name and any(_slot_covers(s, today_name, check_time) for s in slots):
                return AVAILABILITY_SCORE_AVAILABLE
            return AVAILABILITY_SCORE_UNAVAILABLE
        if availability is True and status == "available":
            return AVAILABILITY_SCORE_AVAILABLE
        if availability is True and status == "online":
            return AVAILABILITY_SCORE_UNCONFIRMED
        return AVAILABILITY_SCORE_UNCONFIRMED

    # General search with no specific requested date/time.
    if slots:
        ref = now or datetime.now()
        today_name = DAY_NAMES.get(ref.strftime("%A").lower())
        now_time = ref.time().replace(microsecond=0)
        if not any(s.is_available for s in slots):
            return AVAILABILITY_SCORE_UNAVAILABLE
        if today_name and any(_slot_covers(s, today_name, now_time) for s in slots):
            return AVAILABILITY_SCORE_AVAILABLE
        return AVAILABILITY_SCORE_UNCONFIRMED

    if availability is True and status == "available":
        return AVAILABILITY_SCORE_AVAILABLE
    if availability is True and status == "online":
        return AVAILABILITY_SCORE_UNCONFIRMED
    if availability is True and not status:
        return AVAILABILITY_SCORE_UNCONFIRMED
    return AVAILABILITY_SCORE_UNCONFIRMED


def compute_composite_score(
    skill_score: float,
    distance_score: float,
    rating_score: float,
    availability_score: float,
) -> float:
    """Weighted composite matching score in [0.0, 1.0]."""
    raw = (
        MATCH_WEIGHT_SKILL * max(0.0, min(1.0, skill_score))
        + MATCH_WEIGHT_DISTANCE * max(0.0, min(1.0, distance_score))
        + MATCH_WEIGHT_RATING * max(0.0, min(1.0, rating_score))
        + MATCH_WEIGHT_AVAILABILITY * max(0.0, min(1.0, availability_score))
    )
    return max(0.0, min(1.0, raw))


# ---------------------------------------------------------------------------
# R2.3 new-worker eligibility & deterministic exploration slot
# ---------------------------------------------------------------------------
def is_new_worker(
    completed_jobs: Optional[int],
    created_at: Optional[datetime],
    now: Optional[datetime] = None,
) -> bool:
    """True when a worker has <= 5 completed jobs OR registered within 30 days."""
    jobs = 0 if completed_jobs is None else max(0, int(completed_jobs))
    if jobs <= NEW_WORKER_MAX_COMPLETED_JOBS:
        return True
    if created_at is not None:
        ref = now or datetime.utcnow()
        created_naive = created_at.replace(tzinfo=None) if created_at.tzinfo else created_at
        ref_naive = ref.replace(tzinfo=None) if ref.tzinfo else ref
        if (ref_naive - created_naive) <= timedelta(days=NEW_WORKER_MAX_ACCOUNT_AGE_DAYS):
            return True
    return False


def _deterministic_tie_offset(rotation_key: Optional[str], count: int) -> int:
    if not rotation_key or count <= 1:
        return 0
    digest = hashlib.sha256(rotation_key.encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") % count


def _apply_exploration_slot(
    ranked: List[ScoredCandidate],
    has_query: bool,
    rotation_key: Optional[str] = None,
) -> List[ScoredCandidate]:
    """Reserve at most 1 position within Top-3 for an eligible new worker.

    Eligibility requires:
      - Already passed active status & caller's SQL filters
      - is_new_worker == True
      - Valid matching service/skill (skill_score >= SKILL_SCORE_SYNONYM when q given)
      - Available (availability_score >= AVAILABILITY_SCORE_AVAILABLE)

    If a qualifying new worker is already in the normal Top-3, no reorder is
    performed. Otherwise, the best qualifying new worker by composite score
    (with deterministic tie rotation on equal score and completed jobs) is
    placed at slot #3 (index 2), preserving slots #1 and #2.
    """
    if MAX_EXPLORATION_SLOTS <= 0 or len(ranked) <= EXPLORATION_TOP_K:
        return ranked

    min_skill = SKILL_SCORE_SYNONYM if has_query else SKILL_SCORE_EXACT

    def _qualifies(c: ScoredCandidate) -> bool:
        return (
            c.is_new_worker
            and c.skill_score >= min_skill
            and c.availability_score >= AVAILABILITY_SCORE_AVAILABLE
        )

    top_k = ranked[:EXPLORATION_TOP_K]
    if any(_qualifies(c) for c in top_k):
        return ranked

    rest = ranked[EXPLORATION_TOP_K:]
    eligible_new = [(idx, c) for idx, c in enumerate(rest) if _qualifies(c)]
    if not eligible_new:
        return ranked

    # Choose best matching score first, then fewest completed jobs.
    best_score = max(round(c.match_score, 6) for _, c in eligible_new)
    top_scored = [(idx, c) for idx, c in eligible_new if round(c.match_score, 6) == best_score]
    min_jobs = min(c.completed_jobs for _, c in top_scored)
    tied = sorted(
        [(idx, c) for idx, c in top_scored if c.completed_jobs == min_jobs],
        key=lambda item: item[1].worker_id,
    )
    chosen_rest_idx, chosen = tied[_deterministic_tie_offset(rotation_key, len(tied))]

    promoted = ScoredCandidate(
        worker_id=chosen.worker_id,
        skill_score=chosen.skill_score,
        distance_score=chosen.distance_score,
        rating_score=chosen.rating_score,
        availability_score=chosen.availability_score,
        match_score=chosen.match_score,
        bayesian_rating=chosen.bayesian_rating,
        distance_km=chosen.distance_km,
        review_count=chosen.review_count,
        is_new_worker=chosen.is_new_worker,
        is_exploration_slot=True,
        completed_jobs=chosen.completed_jobs,
    )
    insert_pos = EXPLORATION_TOP_K - 1
    result = list(ranked[:insert_pos])
    result.append(promoted)
    result.append(ranked[insert_pos])
    for idx, c in enumerate(rest):
        if idx != chosen_rest_idx:
            result.append(c)
    return result


# ---------------------------------------------------------------------------
# Public ranking entry point (used by smart_match_workers & evaluator)
# ---------------------------------------------------------------------------
def rank_workers(
    candidates: Sequence[WorkerCandidate],
    query: Optional[str] = None,
    customer_lat: Optional[float] = None,
    customer_lng: Optional[float] = None,
    max_distance_km: Optional[float] = DEFAULT_MAX_DISTANCE_KM,
    requested_date: Optional[date] = None,
    requested_time: Optional[time] = None,
    availability_filter: Optional[str] = None,
    population_rating_mean: Optional[float] = None,
    min_review_confidence: float = RATING_MIN_REVIEW_CONFIDENCE,
    enable_exploration: bool = True,
    rotation_key: Optional[str] = None,
    now: Optional[datetime] = None,
) -> List[ScoredCandidate]:
    """Score and rank active candidate workers using R2.1 + R2.3.

    Inactive workers are always excluded. Missing coordinates, ratings, and
    availability schedules are handled safely without inventing values.
    """
    active_candidates = [c for c in candidates if c.is_active is not False]
    if not active_candidates:
        return []

    has_query = bool(normalize_text(query))
    ref_now = now or datetime.utcnow()
    pop_mean = (
        population_rating_mean
        if population_rating_mean is not None
        else compute_population_rating_mean(active_candidates)
    )

    scored: List[ScoredCandidate] = []
    for c in active_candidates:
        dist = c.distance_km
        if (
            dist is None
            and customer_lat is not None
            and customer_lng is not None
            and c.latitude is not None
            and c.longitude is not None
        ):
            dist = round(max(0.0, haversine_km(customer_lat, customer_lng, c.latitude, c.longitude)), 2)

        s_score = compute_skill_score(query, c.skill, c.linked_services)
        d_score = compute_distance_score(dist, max_distance_km)
        bayes_r, r_score = compute_bayesian_rating(
            c.rating_avg,
            c.review_count,
            pop_mean,
            min_review_confidence=min_review_confidence,
        )
        a_score = compute_availability_score(
            availability=c.availability,
            current_status=c.current_status,
            slots=c.availability_slots,
            requested_date=requested_date,
            requested_time=requested_time,
            availability_filter=availability_filter,
            now=ref_now,
        )
        total = compute_composite_score(s_score, d_score, r_score, a_score)
        jobs = 0 if c.completed_jobs is None else max(0, int(c.completed_jobs))
        new_flag = is_new_worker(c.completed_jobs, c.created_at, now=ref_now)

        scored.append(
            ScoredCandidate(
                worker_id=c.worker_id,
                skill_score=round(s_score, 4),
                distance_score=round(d_score, 4),
                rating_score=round(r_score, 4),
                availability_score=round(a_score, 4),
                match_score=total,
                bayesian_rating=round(bayes_r, 4),
                distance_km=round(max(0.0, float(dist)), 2) if dist is not None else None,
                review_count=max(0, int(c.review_count or 0)),
                is_new_worker=new_flag,
                is_exploration_slot=False,
                completed_jobs=jobs,
            )
        )

    # Descending composite score with deterministic tie-breakers:
    # skill relevance -> rating confidence (review_count) -> distance -> worker_id.
    scored.sort(
        key=lambda sc: (
            -sc.match_score,
            -sc.skill_score,
            -sc.review_count,
            sc.distance_km if sc.distance_km is not None else math.inf,
            sc.worker_id,
        )
    )

    if enable_exploration:
        scored = _apply_exploration_slot(scored, has_query=has_query, rotation_key=rotation_key)

    return scored
