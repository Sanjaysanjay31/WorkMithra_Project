"""Fixed synthetic challenge. Labels are acceptance criteria, independent of ranking."""
import math
import random
import statistics
from datetime import datetime
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.matching import WorkerCandidate, rank_workers

NOW = datetime(2026, 12, 19, 10)
TRADES = [("Plumber", "ప్లంబర్", "प्लंबर"), ("Electrician", "ఎలక్ట్రీషియన్", "इलेक्ट्रीशियन"),
          ("Cleaner", "క్లీనర్", "सफाई"), ("Painter", "పెయింటర్", "पेंटर")]


def case(seed):
    rng = random.Random(seed)
    trade, te, hi = TRADES[seed % len(TRADES)]
    query = [trade, "నాకు " + te + " కావాలి", hi + " चाहिए", trade + " కావాలి"][seed // 4 % 4]
    radius = rng.choice([3, 5, 7])
    minimum = rng.choice([3.5, 4, 4.5])
    workers, relevant = [], set()
    for i in range(rng.randint(12, 40)):
        # One guaranteed acceptable option and one qualified newcomer per query.
        distance = round(rng.uniform(.1, radius if i == 0 else 10), 2)
        rating = round(rng.uniform(minimum if i == 0 else 2.5, 5), 1)
        free = i < 2 or rng.random() > .25
        wid = seed * 100 + i
        workers.append(WorkerCandidate(wid, skill=trade, distance_km=distance,
            rating_avg=rating, review_count=rng.randint(5, 80), availability=free,
            current_status="available" if free else "busy", completed_jobs=2 if i == 1 else 40))
        if free and distance <= radius and rating >= minimum:
            relevant.add(wid)
    rng.shuffle(workers)
    return query, workers, relevant


def metrics(ids, relevant):
    hits = [int(w in relevant) for w in ids]
    dcg = sum(h / math.log2(i + 2) for i, h in enumerate(hits[:3]))
    ideal = sum(1 / math.log2(i + 2) for i in range(min(3, len(relevant))))
    return [hits[0], max(hits[:3]), sum(hits[:3])/3, sum(hits[:3])/len(relevant),
            1/(hits.index(1)+1), dcg/ideal]


def evaluate(seeds):
    results = {k: [] for k in ("shuffled", "nearest", "rating", "standard", "explore")}
    promotions = 0
    for seed in seeds:
        query, workers, relevant = case(seed)
        orders = dict(shuffled=workers, nearest=sorted(workers, key=lambda w: w.distance_km),
                      rating=sorted(workers, key=lambda w: -w.rating_avg))
        for mode in ("standard", "explore"):
            orders[mode] = rank_workers(workers, query=query, now=NOW, max_distance_km=10,
                                        enable_exploration=mode == "explore", rotation_key=str(seed))
        promotions += int(orders["explore"][2].is_exploration_slot)
        for mode, rows in orders.items():
            results[mode].append(metrics([r.worker_id for r in rows], relevant))
    return {k: [round(100 * statistics.mean(col), 2) for col in zip(*rows)]
            for k, rows in results.items()}, promotions


if __name__ == "__main__":
    for split, seeds in [("development", range(80)), ("holdout", range(1000, 1040))]:
        scores, promoted = evaluate(seeds)
        print(split, len(seeds), "queries | slot 3 promotions", promoted)
        print("method       Top1  Hit@3  P@3   R@3   MRR   NDCG@3 (%)")
        for mode, row in scores.items():
            print(f"{mode:10}", *[f"{x:6.2f}" for x in row])
