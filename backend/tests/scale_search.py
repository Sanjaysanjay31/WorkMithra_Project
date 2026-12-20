"""Opt-in concurrent search experiment. Run through python test.py --scale."""
import json
import math
import statistics
import time
from threading import BoundedSemaphore
from concurrent.futures import ThreadPoolExecutor

import database
from models import Worker
from test_matching_r2 import _auth, _register_and_login, client


def test_scale():
    _, token = _register_and_login("user")
    headers = _auth(token)

    # Include queue time while bounding open SQLite connections below its pool limit.
    slots = BoundedSemaphore(8)

    def request(_):
        start = time.perf_counter()
        with slots:
            response = client.get("/workers/smart-match", params={"q": "Plumber", "limit": 3},
                                  headers=headers)
        elapsed = 1000 * (time.perf_counter() - start)
        response.raise_for_status()
        rows = response.json()
        assert len(rows) == 3 and all(r["skill"] == "Plumber" for r in rows)
        return elapsed, any(row["full_name"] == "Available expert" for row in rows)

    previous = 0
    with database.SessionLocal() as db:
        assert db.query(Worker).count() == 0
        for size, concurrency in [(100, 1), (1000, 10), (10000, 50), (50000, 100)]:
            # Equal stored ratings. A late-ID available worker competes with busy peers.
            db.bulk_insert_mappings(Worker, [
                dict(full_name=f"Sample {i}", skill="Plumber" if i % 4 == 0 else "Cleaner",
                     hourly_rate=300, availability=False, current_status="busy",
                     completed_jobs=30, is_active=True, rating=4.0)
                for i in range(previous, size - 1)])
            expert = Worker(full_name="Available expert", skill="Plumber", hourly_rate=300,
                            availability=True, current_status="available", completed_jobs=30,
                            is_active=True, rating=4.0)
            db.add(expert)
            db.commit()
            with ThreadPoolExecutor(max_workers=concurrency) as pool:
                results = list(pool.map(request, range(max(10, concurrency))))
            assert all(hit for _, hit in results), "Available expert dropped at the candidate cutoff"
            elapsed = sorted(t for t, _ in results)
            print(json.dumps(dict(workers=size, clients=concurrency, max_inflight=min(8, concurrency), samples=len(results),
                median_ms=round(statistics.median(elapsed), 1),
                p95_ms=round(elapsed[math.ceil(.95 * len(results)) - 1], 1),
                max_ms=round(max(elapsed), 1), expert_hits=sum(hit for _, hit in results))), flush=True)
            db.delete(expert)
            db.commit()
            previous = size - 1
