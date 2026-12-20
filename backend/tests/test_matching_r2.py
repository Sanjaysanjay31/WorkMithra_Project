"""Comprehensive tests for R2.1 (matching), R2.2 (evaluation), R2.3 (exploration),
and R2.4 (price fairness), both unit-level and integrated through GET /workers/smart-match."""

from __future__ import annotations

import json
import math
import os
import sys
import uuid
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import database
import models
from conftest import issue_verify_token
from evaluation.evaluate_matching import DEFAULT_DATASET_PATH, evaluate_dataset
from main import app
from services.matching import (
    AvailabilitySlotInfo,
    MATCH_WEIGHT_AVAILABILITY,
    MATCH_WEIGHT_DISTANCE,
    MATCH_WEIGHT_RATING,
    MATCH_WEIGHT_SKILL,
    RATING_DEFAULT_PRIOR,
    SKILL_SCORE_EXACT,
    SKILL_SCORE_NONE,
    SKILL_SCORE_RELATED,
    SKILL_SCORE_SYNONYM,
    WorkerCandidate,
    compute_availability_score,
    compute_bayesian_rating,
    compute_composite_score,
    compute_distance_score,
    compute_skill_score,
    haversine_km,
    is_new_worker,
    rank_workers,
)
from services.price_fairness import (
    classify_price_difference,
    compute_grouped_price_fairness,
    compute_price_fairness,
)

client = TestClient(app)


def _uniq() -> str:
    return uuid.uuid4().hex[:10]


def _auth(token: str):
    return {"Authorization": f"Bearer {token}"}


def _register_and_login(role: str):
    tag = _uniq()
    email = f"r2-{role}-{tag}@example.com"
    payload = {
        "full_name": f"{role.title()} {tag}",
        "phone": f"+91{uuid.uuid4().int % 10**10:010d}",
        "email": email,
        "password": "strongpass123",
        "role": role,
    }
    r = client.post("/register", json=payload, params={"verify_token": issue_verify_token(email)})
    assert r.status_code == 200, r.text
    account_id = r.json()["id"]
    lr = client.post("/login", json={"identifier": email, "password": "strongpass123", "role": role})
    assert lr.status_code == 200, lr.text
    return account_id, lr.json()["access_token"]


def _seed_worker(
    *,
    full_name: str = None,
    skill: str = "Plumber",
    hourly_rate: float = None,
    lat: float = None,
    lng: float = None,
    city: str = None,
    pincode: str = None,
    availability: bool = True,
    current_status: str = "available",
    completed_jobs: int = 20,
    created_at_days_ago: int = 120,
    verified: bool = True,
    is_active: bool = True,
    stored_rating: float = 0.0,
) -> int:
    wid, _ = _register_and_login("worker")
    db = database.SessionLocal()
    try:
        w = db.query(models.Worker).filter(models.Worker.id == wid).first()
        if full_name is not None:
            w.full_name = full_name
        w.skill = skill
        w.hourly_rate = hourly_rate
        w.latitude = lat
        w.longitude = lng
        w.city = city
        w.pincode = pincode
        w.availability = availability
        w.current_status = current_status
        w.completed_jobs = completed_jobs
        w.total_jobs = completed_jobs
        w.created_at = datetime.utcnow() - timedelta(days=created_at_days_ago)
        w.aadhaar_verified = verified
        w.is_active = is_active
        w.rating = stored_rating
        db.commit()
    finally:
        db.close()
    return wid


def _add_reviews(worker_id: int, user_id: int, ratings: list[float]):
    db = database.SessionLocal()
    try:
        for val in ratings:
            db.add(models.RatingReview(worker_id=worker_id, user_id=user_id, reviewer_role="user", rating=val))
        w = db.query(models.Worker).filter(models.Worker.id == worker_id).first()
        w.rating = sum(ratings) / len(ratings) if ratings else 0.0
        db.commit()
    finally:
        db.close()


def _add_slot(worker_id: int, day: str, start_h: int, end_h: int, is_available: bool = True):
    db = database.SessionLocal()
    try:
        db.add(
            models.WorkerAvailability(
                worker_id=worker_id,
                available_day=day,
                start_time=time(start_h, 0),
                end_time=time(end_h, 0),
                is_available=is_available,
            )
        )
        db.commit()
    finally:
        db.close()


# ---------------------------------------------------------------------------
# R2.1 — Matching & Composite Scoring
# ---------------------------------------------------------------------------
def test_r2_1_weights_sum_to_one():
    total = MATCH_WEIGHT_SKILL + MATCH_WEIGHT_DISTANCE + MATCH_WEIGHT_RATING + MATCH_WEIGHT_AVAILABILITY
    assert math.isclose(total, 1.0, rel_tol=1e-9)
    assert (MATCH_WEIGHT_SKILL, MATCH_WEIGHT_DISTANCE, MATCH_WEIGHT_RATING, MATCH_WEIGHT_AVAILABILITY) == (
        0.40,
        0.25,
        0.20,
        0.15,
    )


def test_r2_1_skill_relevance_scores():
    assert compute_skill_score("Plumber", "Plumber") == SKILL_SCORE_EXACT
    assert compute_skill_score("Plumber", "Plumbing") == SKILL_SCORE_SYNONYM
    assert compute_skill_score("ప్లంబెర్", "Plumbing") == SKILL_SCORE_SYNONYM
    assert compute_skill_score("pipe leak", "Plumbing") == SKILL_SCORE_SYNONYM
    assert compute_skill_score("నాకు ఎలక్ట్రీషియన్ కావాలి", "Electrician") == SKILL_SCORE_SYNONYM
    assert compute_skill_score("ఎలక్ట్రిషియన్", "Electrician") == SKILL_SCORE_SYNONYM
    assert compute_skill_score("AC Repair", "Technician", ("AC Repair",)) == SKILL_SCORE_EXACT
    assert compute_skill_score("AC Repair", "Electrician") == SKILL_SCORE_RELATED
    assert compute_skill_score("Plumber", "Tailor") == SKILL_SCORE_NONE
    # Short token 'ac' must not false-match inside unrelated words.
    assert compute_skill_score("AC", "Teacher") == SKILL_SCORE_NONE
    assert compute_skill_score("AC", "AC Repair") == SKILL_SCORE_SYNONYM


def test_r2_1_distance_score_and_haversine():
    assert haversine_km(17.385, 78.4867, 17.385, 78.4867) == pytest.approx(0.0, abs=1e-6)
    assert compute_distance_score(0.0, 10.0) == pytest.approx(1.0)
    assert compute_distance_score(5.0, 10.0) == pytest.approx(0.5)
    assert compute_distance_score(10.0, 10.0) == pytest.approx(0.0)
    assert compute_distance_score(15.0, 10.0) == pytest.approx(0.0)
    assert compute_distance_score(None, 10.0) == 0.0
    assert compute_distance_score(0.0, 0.0) == 1.0
    assert compute_distance_score(0.1, 0.0) == 0.0


def test_r2_1_bayesian_rating_smoothing():
    # Low review count (1 x 5.0) should score LOWER than strong confidence (20 x 4.8).
    low_r, low_score = compute_bayesian_rating(5.0, 1, population_mean=4.0, min_review_confidence=5.0)
    high_r, high_score = compute_bayesian_rating(4.8, 20, population_mean=4.0, min_review_confidence=5.0)
    assert low_r == pytest.approx((1 / 6) * 5.0 + (5 / 6) * 4.0)
    assert high_r == pytest.approx((20 / 25) * 4.8 + (5 / 25) * 4.0)
    assert high_score > low_score

    # Unrated worker must never be treated as a perfect 5.0.
    unrated_r, unrated_score = compute_bayesian_rating(None, 0, population_mean=RATING_DEFAULT_PRIOR)
    assert unrated_r == pytest.approx(RATING_DEFAULT_PRIOR)
    assert unrated_score == pytest.approx(RATING_DEFAULT_PRIOR / 5.0)
    assert unrated_score < 1.0


def test_r2_1_availability_uses_actual_flags_and_weekly_slots():
    monday = date(2026, 12, 21)
    sunday = date(2026, 12, 20)
    slot_mon = (AvailabilitySlotInfo("monday", time(9, 0), time(18, 0), True),)

    assert compute_availability_score(False, "available", slot_mon, monday, time(10, 0)) == 0.0
    assert compute_availability_score(True, "offline", slot_mon, monday, time(10, 0)) == 0.0
    assert compute_availability_score(True, "busy", (), None, None) == 0.0
    assert compute_availability_score(True, "available", slot_mon, monday, time(10, 0)) == 1.0
    assert compute_availability_score(True, "available", slot_mon, monday, time(20, 0)) == 0.0
    assert compute_availability_score(True, "available", slot_mon, sunday, time(10, 0)) == 0.0
    # Specific date with no schedule rows -> unconfirmed (0.50), not assumed available.
    assert compute_availability_score(True, "available", (), monday, time(10, 0)) == 0.5
    # Merely active/None flags -> unconfirmed (0.50).
    assert compute_availability_score(None, None, (), None, None) == 0.5
    # Explicitly available with no schedule rows on general search -> 1.0.
    assert compute_availability_score(True, "available", (), None, None) == 1.0


def test_r2_1_composite_score_formula():
    score = compute_composite_score(1.0, 0.5, 0.8, 1.0)
    expected = (0.40 * 1.0) + (0.25 * 0.5) + (0.20 * 0.8) + (0.15 * 1.0)
    assert score == pytest.approx(expected)


def test_r2_1_smart_match_default_composite_ranking_and_explicit_sort():
    cid, ctok = _register_and_login("user")
    unique_skill = f"TileFix{_uniq()}"

    # Worker A: near, confirmed available, 10 good reviews -> should lead default ranking.
    w_best = _seed_worker(
        skill=unique_skill, hourly_rate=700, lat=17.3860, lng=78.4867,
        availability=True, current_status="available", completed_jobs=30,
    )
    _add_reviews(w_best, cid, [4.8] * 10)

    # Worker B: farther, cheaper, offline, poor ratings -> should trail default ranking,
    # yet lead explicit sort_by=wage_asc.
    w_cheap_bad = _seed_worker(
        skill=unique_skill, hourly_rate=200, lat=17.4400, lng=78.5100,
        availability=True, current_status="offline", completed_jobs=20,
    )
    _add_reviews(w_cheap_bad, cid, [2.0] * 10)

    # Worker C: mid-distance, stale seeded rating 4.9 with ZERO real reviews.
    w_unrated = _seed_worker(
        skill=unique_skill, hourly_rate=500, lat=17.3920, lng=78.4867,
        availability=True, current_status="available", completed_jobs=25, stored_rating=4.9,
    )

    mine = {w_best, w_cheap_bad, w_unrated}
    r = client.get(
        "/workers/smart-match",
        params={"q": unique_skill, "lat": 17.3850, "lng": 78.4867, "radius": 20, "limit": 100},
        headers=_auth(ctok),
    )
    assert r.status_code == 200, r.text
    rows = [w for w in r.json() if w["id"] in mine]
    assert [w["id"] for w in rows] == [w_best, w_unrated, w_cheap_bad]
    assert rows[0]["match_score"] > rows[1]["match_score"] > rows[2]["match_score"]
    # Exact worker coordinates must never leak.
    assert all(w["latitude"] is None and w["longitude"] is None for w in rows)

    # Explicit sort_by=wage_asc must override composite ranking.
    r_wage = client.get(
        "/workers/smart-match",
        params={"q": unique_skill, "lat": 17.3850, "lng": 78.4867, "radius": 20, "sort_by": "wage_asc", "limit": 100},
        headers=_auth(ctok),
    )
    assert r_wage.status_code == 200, r_wage.text
    wage_rows = [w for w in r_wage.json() if w["id"] in mine]
    assert [w["id"] for w in wage_rows] == [w_cheap_bad, w_unrated, w_best]


def test_r2_1_service_search_excludes_unrelated_name_match_and_ac_substring():
    _, ctok = _register_and_login("user")
    w_real_plumber = _seed_worker(full_name="Arjun Rao", skill="Plumber", lat=17.3880, lng=78.4867)
    w_named_plumber_but_tailor = _seed_worker(full_name="Plumber Bob", skill="Tailor", lat=17.3860, lng=78.4867)
    w_teacher = _seed_worker(full_name="AC Teacher", skill="Teacher", lat=17.3860, lng=78.4867)
    w_ac = _seed_worker(full_name="Kiran Tech", skill="AC Repair", lat=17.3890, lng=78.4867)

    r_p = client.get(
        "/workers/smart-match",
        params={"q": "Plumber", "lat": 17.3850, "lng": 78.4867, "limit": 100},
        headers=_auth(ctok),
    )
    p_ids = {w["id"] for w in r_p.json()}
    assert w_real_plumber in p_ids
    assert w_named_plumber_but_tailor not in p_ids

    r_ac = client.get(
        "/workers/smart-match",
        params={"q": "AC", "lat": 17.3850, "lng": 78.4867, "limit": 100},
        headers=_auth(ctok),
    )
    ac_ids = {w["id"] for w in r_ac.json()}
    assert w_ac in ac_ids
    assert w_teacher not in ac_ids


# ---------------------------------------------------------------------------
# R2.2 — 30-Case Evaluation Verification
# ---------------------------------------------------------------------------
def test_r2_2_dataset_has_30_labelled_cases_and_reproducible_eval():
    raw = json.loads(Path(DEFAULT_DATASET_PATH).read_text(encoding="utf-8"))
    cases = raw["cases"]
    assert len(cases) == 30
    assert len({c["case_id"] for c in cases}) == 30
    for c in cases:
        assert c["requested_service"]
        assert len(c["relevant_worker_ids"]) >= 1
        assert len(c["relevance_explanation"]) >= 10

    run1 = evaluate_dataset()
    run2 = evaluate_dataset()
    assert run1 == run2
    assert run1["total_cases"] == 30

    # Verify metrics are genuinely derived from per-case outputs (not hardcoded).
    recomputed_hits = sum(1 for c in run1["cases"] if set(c["top3_ids"]) & set(c["relevant_ids"]))
    recomputed_rel = sum(len(set(c["top3_ids"]) & set(c["relevant_ids"])) for c in run1["cases"])
    recomputed_ret = sum(len(c["top3_ids"]) for c in run1["cases"])
    assert run1["top3_hits"] == recomputed_hits
    assert run1["top3_accuracy_percent"] == round((recomputed_hits / 30.0) * 100.0, 2)
    assert run1["total_relevant_in_top3"] == recomputed_rel
    assert run1["total_returned_top3_positions"] == recomputed_ret
    assert run1["precision_at_3"] == round(recomputed_rel / recomputed_ret, 4)

    # Fewer-than-3 candidate cases must use their actual returned count in denominator.
    assert recomputed_ret < 90
    case29 = next(c for c in run1["cases"] if c["case_id"] == "CASE-29")
    case30 = next(c for c in run1["cases"] if c["case_id"] == "CASE-30")
    assert case29["returned_top3_count"] == 2
    assert case30["returned_top3_count"] == 1


# ---------------------------------------------------------------------------
# R2.3 — Fair Exploration Opportunity for New Workers
# ---------------------------------------------------------------------------
def test_r2_3_exploration_slot_promotes_qualified_new_worker_and_caps_at_one():
    now = datetime(2026, 12, 21, 10, 0, 0)
    vets = [
        WorkerCandidate(worker_id=i, skill="Plumber", distance_km=1.0, rating_avg=4.9, review_count=25,
                        availability=True, current_status="available", completed_jobs=50,
                        created_at=now - timedelta(days=300), is_active=True)
        for i in (1, 2, 3)
    ]
    new_1 = WorkerCandidate(worker_id=4, skill="Plumber", distance_km=1.2, rating_avg=None, review_count=0,
                            availability=True, current_status="available", completed_jobs=1,
                            created_at=now - timedelta(days=10), is_active=True)
    new_2 = WorkerCandidate(worker_id=5, skill="Plumber", distance_km=1.2, rating_avg=None, review_count=0,
                            availability=True, current_status="available", completed_jobs=2,
                            created_at=now - timedelta(days=12), is_active=True)
    inactive_new = WorkerCandidate(worker_id=6, skill="Plumber", distance_km=0.1, rating_avg=None, review_count=0,
                                   availability=True, current_status="available", completed_jobs=0,
                                   created_at=now - timedelta(days=2), is_active=False)
    unrelated_new = WorkerCandidate(worker_id=7, skill="Tailor", distance_km=0.1, rating_avg=None, review_count=0,
                                    availability=True, current_status="available", completed_jobs=0,
                                    created_at=now - timedelta(days=2), is_active=True)
    offline_new = WorkerCandidate(worker_id=8, skill="Plumber", distance_km=0.1, rating_avg=None, review_count=0,
                                  availability=True, current_status="offline", completed_jobs=0,
                                  created_at=now - timedelta(days=2), is_active=True)

    ranked = rank_workers(
        vets + [new_1, new_2, inactive_new, unrelated_new, offline_new],
        query="Plumber",
        max_distance_km=10.0,
        enable_exploration=True,
        rotation_key="user:42:plumber",
        now=now,
    )
    top3 = ranked[:3]
    assert [c.worker_id for c in top3] == [1, 2, 4]  # new_1 beats new_2 (fewer jobs)
    assert sum(1 for c in top3 if c.is_exploration_slot) == 1
    assert top3[2].is_new_worker is True
    assert top3[2].is_exploration_slot is True
    assert 6 not in [c.worker_id for c in ranked]

    # Same inputs + rotation key must be 100% deterministic.
    ranked_repeat = rank_workers(
        vets + [new_1, new_2, inactive_new, unrelated_new, offline_new],
        query="Plumber",
        max_distance_km=10.0,
        enable_exploration=True,
        rotation_key="user:42:plumber",
        now=now,
    )
    assert [c.worker_id for c in ranked_repeat] == [c.worker_id for c in ranked]


def test_r2_3_no_eligible_new_worker_keeps_normal_ranking():
    now = datetime(2026, 12, 21, 10, 0, 0)
    vets = [
        WorkerCandidate(worker_id=1, skill="Plumber", distance_km=1.0, rating_avg=4.9, review_count=20,
                        availability=True, current_status="available", completed_jobs=40,
                        created_at=now - timedelta(days=300)),
        WorkerCandidate(worker_id=2, skill="Plumber", distance_km=1.5, rating_avg=4.8, review_count=20,
                        availability=True, current_status="available", completed_jobs=35,
                        created_at=now - timedelta(days=250)),
        WorkerCandidate(worker_id=3, skill="Plumber", distance_km=2.0, rating_avg=4.7, review_count=20,
                        availability=True, current_status="available", completed_jobs=30,
                        created_at=now - timedelta(days=200)),
        WorkerCandidate(worker_id=4, skill="Plumber", distance_km=2.5, rating_avg=4.6, review_count=20,
                        availability=True, current_status="available", completed_jobs=25,
                        created_at=now - timedelta(days=180)),
    ]
    ranked = rank_workers(vets, query="Plumber", enable_exploration=True, now=now)
    assert [c.worker_id for c in ranked] == [1, 2, 3, 4]
    assert all(not c.is_exploration_slot for c in ranked)
    assert is_new_worker(completed_jobs=5, created_at=now - timedelta(days=90), now=now) is True
    assert is_new_worker(completed_jobs=12, created_at=now - timedelta(days=15), now=now) is True
    assert is_new_worker(completed_jobs=12, created_at=now - timedelta(days=90), now=now) is False


def test_r2_3_deterministic_rotation_across_tied_new_workers():
    now = datetime(2026, 12, 21, 10, 0, 0)
    vets = [
        WorkerCandidate(worker_id=i, skill="Plumber", distance_km=1.0, rating_avg=4.9, review_count=30,
                        availability=True, current_status="available", completed_jobs=50,
                        created_at=now - timedelta(days=300))
        for i in (1, 2, 3)
    ]
    tied_news = [
        WorkerCandidate(worker_id=10 + i, skill="Plumber", distance_km=2.0, rating_avg=None, review_count=0,
                        availability=True, current_status="available", completed_jobs=0,
                        created_at=now - timedelta(days=5))
        for i in range(4)
    ]
    picks = set()
    for user_idx in range(40):
        ranked = rank_workers(
            vets + tied_news,
            query="Plumber",
            enable_exploration=True,
            rotation_key=f"user:{user_idx}:plumber",
            now=now,
        )
        picks.add(ranked[2].worker_id)
    assert len(picks) > 1


# ---------------------------------------------------------------------------
# R2.4 — Area-Average Price Fairness
# ---------------------------------------------------------------------------
def test_r2_4_worked_example_and_exact_thresholds():
    prices = [300, 350, 400, 350, 500]  # avg = 380

    res_high = compute_price_fairness(500, prices, price_unit="hourly")
    assert res_high.area_average_price == 380.0
    assert res_high.price_difference_percent == 31.58
    assert res_high.price_fairness == "above_average"
    assert res_high.comparable_count == 5

    res_mid = compute_price_fairness(350, prices, price_unit="hourly")
    assert res_mid.area_average_price == 380.0
    assert res_mid.price_difference_percent == -7.89
    assert res_mid.price_fairness == "near_average"

    res_low = compute_price_fairness(300, prices, price_unit="hourly")
    assert res_low.area_average_price == 380.0
    assert res_low.price_difference_percent == -21.05
    assert res_low.price_fairness == "below_average"

    # Exactly ±10% MUST be classified as near_average.
    assert classify_price_difference(Decimal("10")) == "near_average"
    assert classify_price_difference(Decimal("-10")) == "near_average"
    assert classify_price_difference(Decimal("10.01")) == "above_average"
    assert classify_price_difference(Decimal("-10.01")) == "below_average"
    assert compute_price_fairness(110, [110, 100, 90], "hourly").price_fairness == "near_average"
    assert compute_price_fairness(90, [110, 100, 90], "hourly").price_fairness == "near_average"


def test_r2_4_insufficient_data_and_invalid_prices():
    res = compute_price_fairness(400, [400, 420], price_unit="hourly")
    assert res.price_fairness == "insufficient_data"
    assert res.area_average_price is None
    assert res.price_difference_percent is None
    assert res.comparable_count == 2

    bad = compute_price_fairness(None, [300, 400, 500], price_unit="hourly")
    assert bad.price_fairness == "insufficient_data"
    assert bad.worker_price is None

    # Zero, negative, NaN, inf values are ignored.
    cleaned = compute_price_fairness(300, [300, 0, -50, float("nan"), float("inf"), 300], price_unit="hourly")
    assert cleaned.price_fairness == "insufficient_data"
    assert cleaned.comparable_count == 2


def test_r2_4_does_not_mix_services_units_or_areas():
    peers = [
        (("pincode", "500081"), ("skill", "plumber"), "hourly", 300),
        (("pincode", "500081"), ("skill", "plumber"), "hourly", 350),
        (("pincode", "500081"), ("skill", "plumber"), "hourly", 400),
        # Different unit (must be excluded)
        (("pincode", "500081"), ("skill", "plumber"), "service", 900),
        # Different service (must be excluded)
        (("pincode", "500081"), ("skill", "electrician"), "hourly", 900),
        # Different pincode (must be excluded)
        (("pincode", "500001"), ("skill", "plumber"), "hourly", 900),
    ]
    res = compute_grouped_price_fairness(
        target_price=350,
        target_unit="hourly",
        target_area=("pincode", "500081"),
        target_service_key=("skill", "plumber"),
        peer_entries=peers,
    )
    assert res.comparable_count == 3
    assert res.area_average_price == 350.0
    assert res.price_fairness == "near_average"


def test_r2_4_smart_match_endpoint_price_fairness_and_service_isolation():
    _, ctok = _register_and_login("user")
    pin = f"5{uuid.uuid4().int % 89999 + 10000}"  # unique 6-digit pincode
    tag = _uniq()
    skill = f"PipePro{tag}"

    w1 = _seed_worker(skill=skill, hourly_rate=300, pincode=pin, city="Hyderabad", lat=17.386, lng=78.4867)
    w2 = _seed_worker(skill=skill, hourly_rate=350, pincode=pin, city="Hyderabad", lat=17.387, lng=78.4867)
    w3 = _seed_worker(skill=skill, hourly_rate=400, pincode=pin, city="Hyderabad", lat=17.388, lng=78.4867)
    w4 = _seed_worker(skill=skill, hourly_rate=350, pincode=pin, city="Hyderabad", lat=17.389, lng=78.4867)
    w5 = _seed_worker(skill=skill, hourly_rate=500, pincode=pin, city="Hyderabad", lat=17.390, lng=78.4867)
    # Different pincode (must not contaminate average)
    _seed_worker(skill=skill, hourly_rate=5000, pincode="999999", city="Mumbai", lat=17.391, lng=78.4867)
    # Different skill in same pincode (must not contaminate average)
    _seed_worker(skill=f"Other{tag}", hourly_rate=9000, pincode=pin, city="Hyderabad", lat=17.391, lng=78.4867)

    # Also test service-unit isolation with linked fixed service_price.
    db = database.SessionLocal()
    try:
        svc = models.Service(service_name=f"FixedSvc{tag}", base_price=700)
        db.add(svc)
        db.flush()
        db.add(models.WorkerService(worker_id=w1, service_id=svc.id, service_price=1200))
        db.add(models.WorkerService(worker_id=w2, service_id=svc.id, service_price=None))  # catalog base_price fallback
        db.commit()
        svc_name = svc.service_name
    finally:
        db.close()

    r = client.get(
        "/workers/smart-match",
        params={"q": skill, "lat": 17.385, "lng": 78.4867, "radius": 20, "limit": 100},
        headers=_auth(ctok),
    )
    assert r.status_code == 200, r.text
    by_id = {w["id"]: w for w in r.json()}

    pf5 = by_id[w5]["price_fairness"]
    assert pf5["area_average_price"] == 380.0
    assert pf5["price_difference_percent"] == 31.58
    assert pf5["price_fairness"] == "above_average"
    assert pf5["comparable_count"] == 5
    assert pf5["price_unit"] == "hourly"

    pf2 = by_id[w2]["price_fairness"]
    assert pf2["price_fairness"] == "near_average"
    assert pf2["price_difference_percent"] == -7.89

    pf1 = by_id[w1]["price_fairness"]
    assert pf1["price_fairness"] == "below_average"
    assert pf1["price_difference_percent"] == -21.05

    # Searching the fixed service compares only explicit service_price (count=1 -> insufficient_data)
    # and never mixes with hourly_rate!
    r_svc = client.get(
        "/workers/smart-match",
        params={"q": svc_name, "lat": 17.385, "lng": 78.4867, "radius": 20, "limit": 100},
        headers=_auth(ctok),
    )
    assert r_svc.status_code == 200, r_svc.text
    svc_by_id = {w["id"]: w for w in r_svc.json()}
    assert svc_by_id[w1]["service_price"] == 1200.0
    assert svc_by_id[w1]["price_fairness"]["price_unit"] == "service"
    assert svc_by_id[w1]["price_fairness"]["price_fairness"] == "insufficient_data"
    assert svc_by_id[w1]["price_fairness"]["comparable_count"] == 1
    assert svc_by_id[w2]["service_price"] == 700.0
    assert svc_by_id[w2]["price_fairness"]["price_unit"] == "service"
    assert svc_by_id[w2]["price_fairness"]["price_fairness"] == "insufficient_data"


def test_pool_cutoff_prefers_immediately_available_worker(monkeypatch):
    import routers.workers as workers
    monkeypatch.setattr(workers, "MAX_MATCH_CANDIDATES", 1)
    _, token = _register_and_login("user")
    _seed_worker(skill="AC Repair", availability=False, current_status="busy", stored_rating=5)
    ready = _seed_worker(skill="AC Repair", stored_rating=5)
    response = client.get("/workers/smart-match", params={"q": "एसी रिपेयर"}, headers=_auth(token))
    assert response.status_code == 200
    assert response.json()[0]["id"] == ready
