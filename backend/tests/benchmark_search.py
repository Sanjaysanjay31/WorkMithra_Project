"""Measure the real matching API in a fresh pytest process with isolated SQLite."""
import json
import math
import statistics
import time

from sqlalchemy import event

import database
from models import Worker
from test_matching_r2 import _register_and_login, _auth, client

WORKERS = 100
CYCLES = 6
LIMIT_MS = 2000


def test_search_benchmark():
    _, token = _register_and_login("user")
    skills = ["Plumber", "Electrician", "Cleaner", "AC repair"]
    with database.SessionLocal() as session:
        assert session.query(Worker).count() == 0, "Run benchmark_search.py in its own pytest process"
        session.add_all([
            Worker(full_name=f"Sample {i}", skill=skills[i % 4], hourly_rate=200 + i,
                   latitude=17.38, longitude=78.48, availability=True, current_status="available",
                   city="Hyderabad", completed_jobs=20, is_active=True)
            for i in range(WORKERS)
        ])
        session.commit()
    cases = [({"q": skill}, skill) for skill in skills] + [
        ({"q": "ప్లంబర్"}, "Plumber"),
        ({"q": "ఎలక్ట్రీషియన్"}, "Electrician"),
        ({"q": "Plumber", "max_wage": 270}, "Plumber"),
        ({"q": "Cleaner", "sort_by": "wage_asc"}, "Cleaner"),
    ]
    sql = []

    def before(conn, cursor, statement, params, context, many):
        context.started = time.perf_counter()

    def after(conn, cursor, statement, params, context, many):
        sql.append((time.perf_counter() - context.started) * 1000)

    event.listen(database.engine, "before_cursor_execute", before)
    event.listen(database.engine, "after_cursor_execute", after)
    times, db_times, errors = [], [], []
    try:
        for cycle in range(CYCLES):
            for query, expected in cases:
                sql.clear()
                start = time.perf_counter()
                response = client.get("/workers/smart-match", params=query, headers=_auth(token))
                times.append((time.perf_counter() - start) * 1000)
                db_times.append(sum(sql))
                rows = response.json() if response.status_code == 200 else []
                wages = [row["hourly_rate"] for row in rows]
                if (not rows or rows[0]["skill"] != expected
                        or ("max_wage" in query and max(wages) > query["max_wage"])
                        or ("sort_by" in query and wages != sorted(wages))):
                    errors.append((cycle, query, response.status_code))
    finally:
        event.remove(database.engine, "before_cursor_execute", before)
        event.remove(database.engine, "after_cursor_execute", after)
    warm = times[len(cases):]
    print(json.dumps(dict(workers=WORKERS, samples=len(times), first_ms=times[0],
                          warm_n=len(warm), median_ms=statistics.median(warm),
                          p95_ms=sorted(warm)[math.ceil(.95 * len(warm)) - 1],
                          max_ms=max(times), error_rate=len(errors) / len(times),
                          sql_median_ms=statistics.median(db_times), first_cycle_ms=times[:len(cases)])))
    assert not errors, errors
    assert max(times) < LIMIT_MS, "At least one search reached the two-second limit"
