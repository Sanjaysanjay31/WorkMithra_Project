"""Live demand from booking requests. Never select addresses or job notes."""
import re
import unicodedata
from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import func

from booking_status import normalize_status
from services.demand_places import CENTRES, ZONES, NAMES, locate, city_at
from services.matching import canonical_service_groups
from models import Booking, Service, User, Worker

# Match common occupation labels to service catalog labels.
ALIASES = {"plumber": "plumbing", "electrician": "electrical",
           "carpenter": "carpentry", "painter": "painting", "mechanic": "mechanics", "cleaner": "cleaning"}


def clean(value):
    value = " ".join((value or "").split())
    if not value or len(value) > 60 or not any(c.isalpha() for c in value):
        return ""
    if any(unicodedata.category(c)[0] not in ("L", "M") and c not in " .&'()-" for c in value):
        return ""
    return value.casefold()


def skill_key(value):
    key = clean(value)
    return ALIASES.get(key, key)


def point(lat, lon):
    if lat is not None and lon is not None and -85 <= lat <= 85 and -180 <= lon <= 180 and (lat or lon):
        return lat, lon
    return None


def grid(coords):
    return f"Zone {coords[0]:.1f}, {coords[1]:.1f}" if coords else ""


def profession(domain):
    return {"electrical": "Electrician", "plumbing": "Plumber", "carpentry": "Carpenter",
            "painting": "Painter", "mechanics": "Mechanic"}.get(skill_key(domain), domain)


def level(count):
    return "Very High" if count >= 15 else "High" if count >= 10 else "Moderate" if count >= 5 else "Low"


def worker_skills(worker):
    own = {skill_key(s) for s in re.split(r"[,;/|&]+", worker.skill or "")}
    own.add(skill_key(worker.skill))
    own.update(skill_key(link.service.service_name) for link in worker.services)
    return own - {""}


def worker_area(worker):
    home = clean(worker.city)
    worker_point = point(worker.latitude, worker.longitude)
    locality = NAMES.get(clean(worker.location))
    return NAMES.get(home) or home.title() or locality or city_at(worker_point) or grid(worker_point)


def demand(db, worker, days=90, city=None):
    own = worker_skills(worker)
    local = worker_area(worker)
    now = datetime.utcnow()
    rows = (db.query(Booking.user_id, Service.service_name, Worker.skill, User.city, Worker.city,
                     Booking.latitude, Booking.longitude, User.latitude, User.longitude,
                     Worker.latitude, Worker.longitude, User.location, Booking.status, Booking.final_price)
            .join(User, User.id == Booking.user_id)
            .outerjoin(Worker, Worker.id == Booking.worker_id)
            .outerjoin(Service, Service.id == Booking.service_id)
            .filter(Booking.created_at.between(now - timedelta(days=days), now),
                    func.lower(func.coalesce(Booking.status, "pending")).notin_(["cancelled", "canceled"]))
            .yield_per(500))
    groups = defaultdict(lambda: defaultdict(list))
    for uid, service, primary, user_city, provider_city, lat, lon, ulat, ulon, wlat, wlon, locality, status, price in rows:
        skill = skill_key(service or re.split(r"[,;/|]+", primary or "")[0])
        job, customer, provider = point(lat, lon), point(ulat, ulon), point(wlat, wlon)
        name, place = locate(job, customer, clean(user_city), provider, clean(provider_city), clean(locality))
        if not skill or (city and city != name):
            continue
        coords = job or customer
        area = place if city else name or clean(user_city).title() or grid(coords) or clean(provider_city).title() or grid(provider)
        if not area:
            continue
        state = normalize_status(status)
        booked = state not in (None, "pending", "rejected")
        paid = state in ("payment_completed", "rated", "completed") and price and price > 0
        groups[area, skill][uid].append((coords, booked, float(price) if paid else None))

    areas = []
    for (area, skill), customers in groups.items():
        if len(customers) < 3:
            continue
        visits = [v for group in customers.values() for v in group]
        count = len(visits)
        center = ZONES[city].get(area, CENTRES[city]) if city else CENTRES.get(area)
        points = {v[0] for v in visits if v[0]}
        if not center and len(points) >= 3 and sum(any(v[0] for v in g) for g in customers.values()) >= 3:
            center = [round(sum(axis) / len(points), 1) for axis in zip(*points)]
        prices = [v[2] for v in visits if v[2]]
        if sum(any(v[2] for v in g) for g in customers.values()) < 3:
            prices = []
        nearby = bool(local and (city or area) == local)
        areas.append(dict(area=area, skill=skill.title(), count=count, level=level(count),
                          bookings=sum(v[1] for v in visits), prices=prices,
                          average_price=round(sum(prices) / len(prices), 2) if prices else None,
                          center=center, nearby=nearby, gap=nearby and skill not in own))
    areas.sort(key=lambda a: (-a["count"], a["skill"], a["area"]))
    return dict(location=city or local, areas=areas)


def trade_for(key, catalog, supported):
    """Prefer the published course domain, then the matching service vocabulary."""
    domains = {profession(l.domain.name) for l in catalog if skill_key(l.skill) == key}
    trades = domains.intersection(supported)
    if not trades:
        trades = {profession(key), *(group.title() for group in canonical_service_groups(key))}
        words = set(key.split())
        for trade, terms in {
            "Electrician": {"switchboard", "fan", "electrical"},
            "Plumber": {"leakage", "plumbing"},
            "Painter": {"paint", "painting"},
            "Carpenter": {"woodwork", "wooden", "carpentry"},
            "Mechanic": {"motorcycle", "engine", "mechanics"},
        }.items():
            if words & terms:
                trades.add(trade)
        trades.intersection_update(supported)
    if not trades:
        for lesson in catalog:
            trade = profession(lesson.domain.name)
            if trade in supported and matches_lesson(key, lesson, trade):
                trades.add(trade)
    return next(iter(trades)) if len(trades) == 1 else None


def skill_terms(key, trade):
    # Generic trade labels and verbs alone cannot identify a particular lesson.
    return set(key.split()) - {trade.casefold(), skill_key(trade), "and", "work", "service", "services",
                               "repair", "installation", "basic", "advanced", "maintenance"}


def matches_lesson(key, lesson, trade):
    terms = skill_terms(key, trade)
    return bool(terms and terms <= skill_terms(skill_key(lesson.skill), trade))


def recommendations(worker, rows, catalog, earned, supported):
    if not worker_area(worker):
        return [], "location"
    own = worker_skills(worker)
    trades = {trade_for(key, catalog, supported) for key in own} - {None}
    if not trades:
        return [], "profession"
    known = own | {skill_key(c.skill) for c in earned}
    completed = {c.lesson_id for c in earned}
    suggestions = []
    has_evidence = False
    for row in rows:
        trade = row["profession"]
        if not row["nearby"] or trade not in trades or row["count"] < 5:
            continue
        key = skill_key(row["skill"])
        terms = skill_terms(key, trade)
        if not terms:
            continue
        has_evidence = True
        if key in known or any(terms == skill_terms(k, trade) for k in known):
            continue
        lessons = [l for l in catalog if profession(l.domain.name) == trade]
        matches = [l for l in lessons if skill_key(l.skill) == key]
        if not matches:
            matches = [l for l in lessons if matches_lesson(key, l, trade)]
        if any(l.id in completed or skill_key(l.skill) in known for l in matches):
            continue
        suggestions.append(dict(row, lesson_ids=[l.id for l in matches],
                                level="High" if row["count"] >= 10 else "Medium"))
    if suggestions:
        return suggestions, "ready"
    return [], "covered" if has_evidence else "limited"


def summarize(rows):
    zones, skills = defaultdict(int), defaultdict(int)
    prices = []
    for row in rows:
        zones[row["area"]] += row["count"]
        skills[row["skill"]] += row["count"]
        prices.extend(row.pop("prices", []))
    return dict(requests=sum(zones.values()), bookings=sum(r["bookings"] for r in rows),
                top_area=max(zones, key=zones.get, default=None),
                top_skill=max(skills, key=skills.get, default=None),
                average_price=round(sum(prices) / len(prices), 2) if prices else None,
                levels={zone: level(n) for zone, n in zones.items()})
