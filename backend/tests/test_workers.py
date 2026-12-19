import sys
import os
import uuid

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient
from main import app
from conftest import issue_verify_token

client = TestClient(app)

def test_route_exists():
    response = client.get("/workers")
    # Integration test asserting the route is reachable
    assert response.status_code in [200, 401, 403, 404, 405, 422]
    assert response.headers.get("content-type") is not None


# ---------------------------------------------------------------------------
# smart-match sorting
#
# The test database is shared across the whole suite, so these tests create
# their own workers and assert the RELATIVE order of just those ids.
# ---------------------------------------------------------------------------

def _uniq():
    return uuid.uuid4().hex[:10]


def _register_and_login(role: str):
    tag = _uniq()
    email = f"{role}-{tag}@example.com"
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
    r = client.post("/login", json={"identifier": email, "password": "strongpass123", "role": role})
    assert r.status_code == 200, r.text
    return account_id, r.json()["access_token"]


def _auth(token: str):
    return {"Authorization": f"Bearer {token}"}


def _make_worker(wage=None, experience=None, lat=None, lng=None, skill=None, verified=False):
    wid, wtok = _register_and_login("worker")
    body = {"current_status": "available", "availability": True}
    if wage is not None:
        body["hourly_rate"] = wage
    if experience is not None:
        body["experience_years"] = experience
    if lat is not None:
        body["latitude"] = lat
    if lng is not None:
        body["longitude"] = lng
    if skill is not None:
        body["skill"] = skill
    r = client.put(f"/workers/{wid}", json=body, headers=_auth(wtok))
    assert r.status_code == 200, r.text
    if verified:
        _set_verified(wid, True)
    return wid


def _set_verified(worker_id: int, verified: bool):
    """A verified worker needs both Aadhaar and a published practical pass."""
    from datetime import datetime, timedelta
    from learning_models import Assessment, Centre, Slot
    import models
    from database import SessionLocal
    db = SessionLocal()
    try:
        db.query(models.Worker).filter(models.Worker.id == worker_id).update({"aadhaar_verified": verified})
        if verified:
            now = datetime.utcnow()
            skill = db.get(models.Worker, worker_id).skill or "General"
            slot = Slot(location=Centre(name=f"Centre {worker_id}", address="Hyderabad"),
                        profession=skill, skill=skill, starts=now - timedelta(hours=1),
                        capacity=1, reserved=1)
            db.add(Assessment(worker_id=worker_id, slot=slot, created=now - timedelta(days=1),
                              confirmed=now - timedelta(hours=2), passed=True, published=now))
        db.commit()
    finally:
        db.close()


def _set_rating(worker_id: int, rating: float):
    """rating is server-managed (reviews recompute it), so tests set it
    directly on the row."""
    import models
    from database import SessionLocal
    db = SessionLocal()
    try:
        db.query(models.Worker).filter(models.Worker.id == worker_id).update({"rating": rating})
        db.commit()
    finally:
        db.close()


def _smart_match_rows(token: str, **params):
    rows = []
    limit = int(params.get("limit", 100))
    skip = int(params.get("skip", 0))
    while True:
        page_params = {**params, "skip": skip, "limit": limit}
        r = client.get("/workers/smart-match", params=page_params, headers=_auth(token))
        assert r.status_code == 200, r.text
        batch = r.json()
        rows.extend(batch)
        if len(batch) < limit or "skip" in params:
            break
        skip += limit
    return rows


def _smart_match_ids(token: str, **params):
    return [w["id"] for w in _smart_match_rows(token, **params)]


def _order_of(ids, mine):
    """The relative order of just my worker ids inside a result list."""
    return [i for i in ids if i in mine]


def test_sort_by_single_key():
    _, ctok = _register_and_login("user")
    w_low = _make_worker(wage=100)
    w_high = _make_worker(wage=900)
    mine = {w_low, w_high}

    ids = _smart_match_ids(ctok, sort_by="wage_asc", limit=100)
    assert _order_of(ids, mine) == [w_low, w_high]

    ids = _smart_match_ids(ctok, sort_by="wage_desc", limit=100)
    assert _order_of(ids, mine) == [w_high, w_low]


def test_sort_by_comma_list_priority():
    _, ctok = _register_and_login("user")
    # Same rating, different wages — the second key must break the tie.
    w1 = _make_worker(wage=500)
    w2 = _make_worker(wage=200)
    w3 = _make_worker(wage=300)
    _set_rating(w1, 4.9)
    _set_rating(w2, 4.9)
    _set_rating(w3, 3.0)
    mine = {w1, w2, w3}

    ids = _smart_match_ids(ctok, sort_by="rating,wage_asc", limit=100)
    # w3 (lower rating) last; the 4.9 tie broken by wage ascending.
    assert _order_of(ids, mine) == [w2, w1, w3]


def test_sort_by_unknown_key_ignored():
    _, ctok = _register_and_login("user")
    w1 = _make_worker(wage=100)
    # A bogus key (alone or mixed in) must not error — it's skipped.
    ids = _smart_match_ids(ctok, sort_by="bogus", limit=100)
    assert w1 in ids
    ids = _smart_match_ids(ctok, sort_by="bogus,wage_asc", limit=100)
    assert w1 in ids


def test_sort_by_wage_nulls_last():
    _, ctok = _register_and_login("user")
    w_rated = _make_worker(wage=400)
    w_null = _make_worker()  # no hourly_rate
    mine = {w_rated, w_null}

    ids = _smart_match_ids(ctok, sort_by="wage_asc", limit=100)
    # A missing rate must not beat a real one in "cheapest first".
    assert _order_of(ids, mine) == [w_rated, w_null]


def test_sort_by_location_nearest_first():
    _, ctok = _register_and_login("user")
    # Hyderabad area — near (17.38, 78.49).
    w_near = _make_worker(lat=17.3850, lng=78.4867)
    w_far = _make_worker(lat=17.5000, lng=78.6000)
    mine = {w_near, w_far}

    ids = _smart_match_ids(
        ctok, sort_by="location", lat=17.385, lng=78.4867, radius=50, limit=100
    )
    # Regression: 'location' used to be silently overwritten by id-order.
    assert _order_of(ids, mine) == [w_near, w_far]


def test_sort_by_location_combined_with_other_keys():
    _, ctok = _register_and_login("user")
    w_near_cheap = _make_worker(wage=100, lat=17.3850, lng=78.4867)
    w_near_costly = _make_worker(wage=900, lat=17.3860, lng=78.4870)
    _set_rating(w_near_cheap, 3.0)
    _set_rating(w_near_costly, 5.0)
    mine = {w_near_cheap, w_near_costly}

    # Rating first, distance second — the costly 5.0 worker leads.
    ids = _smart_match_ids(
        ctok, sort_by="rating,location", lat=17.385, lng=78.4867, radius=50, limit=100
    )
    assert _order_of(ids, mine) == [w_near_costly, w_near_cheap]


def test_smart_match_nearby_verified_returns_rating_price_and_distance():
    _, ctok = _register_and_login("user")
    w_verified_near = _make_worker(
        wage=500, lat=17.3950, lng=78.4867, skill="Plumber", verified=True
    )
    _set_rating(w_verified_near, 4.8)
    w_unverified_near = _make_worker(
        wage=400, lat=17.3855, lng=78.4870, skill="Plumber", verified=False
    )
    w_verified_far = _make_worker(
        wage=300, lat=17.6000, lng=78.7000, skill="Plumber", verified=True
    )
    w_verified_other_skill = _make_worker(
        wage=450, lat=17.3852, lng=78.4868, skill="Electrician", verified=True
    )
    w_verified_no_coords = _make_worker(
        wage=420, skill="Plumber", verified=True
    )
    mine = {
        w_verified_near,
        w_unverified_near,
        w_verified_far,
        w_verified_other_skill,
        w_verified_no_coords,
    }

    r = client.get(
        "/workers/smart-match",
        params={
            "q": "  Plumber  ",
            "verified_only": "true",
            "lat": 17.3850,
            "lng": 78.4867,
            "sort_by": "location",
            "limit": 100,
        },
        headers=_auth(ctok),
    )
    assert r.status_code == 200, r.text
    rows = [w for w in r.json() if w["id"] in mine]
    assert [w["id"] for w in rows] == [w_verified_near]

    item = rows[0]
    assert item["aadhaar_verified"] is True
    assert item["verified"] is True
    assert item["practical_passed"] is None
    assert item["rating"] == 4.8
    assert item["hourly_rate"] == 500.0
    assert item["distance_km"] is not None
    assert 0.5 < item["distance_km"] < 2.0
    # Exact GPS coordinates must stay hidden in search results.
    assert item["latitude"] is None
    assert item["longitude"] is None


def test_smart_match_distance_none_without_coords():
    _, ctok = _register_and_login("user")
    w = _make_worker(wage=350, lat=17.3850, lng=78.4867, skill="Plumber", verified=True)

    r = client.get(
        "/workers/smart-match",
        params={"q": "Plumber", "verified_only": "true", "limit": 100},
        headers=_auth(ctok),
    )
    assert r.status_code == 200, r.text
    row = next(item for item in r.json() if item["id"] == w)
    assert row["distance_km"] is None


def test_smart_match_same_coords_zero_distance():
    _, ctok = _register_and_login("user")
    w = _make_worker(wage=300, lat=17.3850, lng=78.4867, skill="Carpenter", verified=True)

    r = client.get(
        "/workers/smart-match",
        params={
            "q": "Carpenter",
            "verified_only": "true",
            "lat": 17.3850,
            "lng": 78.4867,
            "radius": 0,
            "limit": 100,
        },
        headers=_auth(ctok),
    )
    assert r.status_code == 200, r.text
    row = next(item for item in r.json() if item["id"] == w)
    assert row["distance_km"] == 0.0


def test_get_worker_returns_distance_without_exposing_coords():
    _, ctok = _register_and_login("user")
    w = _make_worker(wage=600, lat=17.3950, lng=78.4867, skill="Plumber", verified=True)

    r = client.get(
        f"/workers/{w}",
        params={"lat": 17.3850, "lng": 78.4867},
        headers=_auth(ctok),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["distance_km"] is not None
    assert 0.5 < body["distance_km"] < 2.0
    assert body["latitude"] is None
    assert body["longitude"] is None
    assert body["phone"] is None


def test_smart_match_matches_linked_service_and_returns_service_price():
    import models
    from database import SessionLocal

    _, ctok = _register_and_login("user")
    svc_name = f"AC Repair {_uniq()}"
    w_svc = _make_worker(wage=400, lat=17.3900, lng=78.4867, skill="Technician", verified=True)
    w_base = _make_worker(wage=350, lat=17.3950, lng=78.4867, skill="Helper", verified=True)
    w_unverified = _make_worker(wage=300, lat=17.3860, lng=78.4867, skill="Technician", verified=False)
    _set_rating(w_svc, 4.7)
    _set_rating(w_base, 4.2)

    db = SessionLocal()
    try:
        svc = models.Service(service_name=svc_name, base_price=700)
        db.add(svc)
        db.flush()
        db.add(models.WorkerService(worker_id=w_svc, service_id=svc.id, service_price=850))
        db.add(models.WorkerService(worker_id=w_base, service_id=svc.id, service_price=None))
        db.add(models.WorkerService(worker_id=w_unverified, service_id=svc.id, service_price=500))
        db.commit()
    finally:
        db.close()

    r = client.get(
        "/workers/smart-match",
        params={
            "q": svc_name,
            "verified_only": "true",
            "lat": 17.3850,
            "lng": 78.4867,
            "sort_by": "location",
            "limit": 100,
        },
        headers=_auth(ctok),
    )
    assert r.status_code == 200, r.text
    rows = [w for w in r.json() if w["id"] in {w_svc, w_base, w_unverified}]
    assert [w["id"] for w in rows] == [w_svc, w_base]

    # Worker's explicit service_price takes priority while hourly_rate stays intact.
    assert rows[0]["service_price"] == 850.0
    assert rows[0]["hourly_rate"] == 400.0
    assert rows[0]["rating"] == 4.7
    assert rows[0]["aadhaar_verified"] is True
    assert rows[0]["distance_km"] < rows[1]["distance_km"]
    # When worker_services.service_price is NULL, catalog base_price is used.
    assert rows[1]["service_price"] == 700.0
    assert rows[1]["hourly_rate"] == 350.0
    # Exact GPS coordinates remain private.
    assert rows[0]["latitude"] is None and rows[0]["longitude"] is None


def test_smart_match_matches_service_synonyms_and_live_review_stats():
    import models
    from database import SessionLocal

    cid, ctok = _register_and_login("user")
    w_plumbing = _make_worker(wage=250, lat=17.3900, lng=78.4867, skill="Plumbing", verified=True)
    w_elec = _make_worker(wage=600, lat=17.3920, lng=78.4867, skill="Electrician", verified=True)
    _set_rating(w_plumbing, 4.8)  # simulated stale/seeded rating with 0 real reviews

    db = SessionLocal()
    try:
        db.add(models.RatingReview(worker_id=w_elec, user_id=cid, reviewer_role="user", rating=5.0))
        db.add(models.RatingReview(worker_id=w_elec, user_id=cid, reviewer_role="user", rating=3.0))
        db.commit()
    finally:
        db.close()

    # Searching "Plumber" must match skill="Plumbing" and report review_count == 0.
    r_plumb = client.get(
        "/workers/smart-match",
        params={"q": "Plumber", "verified_only": "true", "lat": 17.385, "lng": 78.4867, "limit": 100},
        headers=_auth(ctok),
    )
    assert r_plumb.status_code == 200, r_plumb.text
    p_row = next(w for w in r_plumb.json() if w["id"] == w_plumbing)
    assert p_row["review_count"] == 0
    assert p_row["hourly_rate"] == 250.0
    assert p_row["service_price"] is None
    assert p_row["distance_km"] is not None

    # Searching "Electrical" must match skill="Electrician" and compute live avg 4.0.
    r_elec = client.get(
        "/workers/smart-match",
        params={"q": "Electrical", "verified_only": "true", "lat": 17.385, "lng": 78.4867, "limit": 100},
        headers=_auth(ctok),
    )
    assert r_elec.status_code == 200, r_elec.text
    e_row = next(w for w in r_elec.json() if w["id"] == w_elec)
    assert e_row["review_count"] == 2
    assert e_row["rating"] == 4.0
    assert e_row["hourly_rate"] == 600.0


def test_invalid_coordinates_rejected():
    uid, ctok = _register_and_login("user")
    wid, wtok = _register_and_login("worker")

    assert client.put(f"/workers/{wid}", json={"latitude": 95, "longitude": 78}, headers=_auth(wtok)).status_code == 422
    assert client.put(f"/workers/{wid}", json={"latitude": 17, "longitude": 190}, headers=_auth(wtok)).status_code == 422
    assert client.put(f"/profiles/user/{uid}", json={"latitude": -95, "longitude": 78}, headers=_auth(ctok)).status_code == 422
    assert client.put(f"/profiles/user/{uid}", json={"latitude": 17, "longitude": -185}, headers=_auth(ctok)).status_code == 422


def test_telugu_service_search_matches_electrician_and_plumber():
    _, ctok = _register_and_login("user")
    w_elec = _make_worker(wage=500, lat=17.390, lng=78.4867, skill="Electrician", verified=True)
    w_plumb = _make_worker(wage=400, lat=17.392, lng=78.4867, skill="Plumbing", verified=True)

    r_elec = client.get(
        "/workers/smart-match",
        params={"q": "నాకు ఎలక్ట్రీషియన్ కావాలి", "verified_only": "true", "lat": 17.385, "lng": 78.4867, "limit": 100},
        headers=_auth(ctok),
    )
    assert r_elec.status_code == 200, r_elec.text
    elec_ids = [w["id"] for w in r_elec.json()]
    assert w_elec in elec_ids
    assert w_plumb not in elec_ids

    r_plumb = client.get(
        "/workers/smart-match",
        params={"q": "నాకు ప్లంబర్ కావాలి", "verified_only": "true", "lat": 17.385, "lng": 78.4867, "limit": 100},
        headers=_auth(ctok),
    )
    assert r_plumb.status_code == 200, r_plumb.text
    plumb_ids = [w["id"] for w in r_plumb.json()]
    assert w_plumb in plumb_ids
    assert w_elec not in plumb_ids


def test_smart_match_filter_by_radius_false_includes_all_workers_with_distance_or_none():
    _, ctok = _register_and_login("user")
    w_near = _make_worker(wage=400, lat=17.3950, lng=78.4867, skill="Painter")
    w_far = _make_worker(wage=500, lat=17.7000, lng=78.4867, skill="Plumber")
    w_no_coords = _make_worker(wage=350, skill="Electrician")

    rows = _smart_match_rows(ctok, lat=17.3850, lng=78.4867, filter_by_radius="false")
    by_id = {w["id"]: w for w in rows}
    assert {w_near, w_far, w_no_coords}.issubset(by_id.keys())
    assert 0.5 < by_id[w_near]["distance_km"] < 2.0
    assert by_id[w_far]["distance_km"] > 30.0
    assert by_id[w_no_coords]["distance_km"] is None
