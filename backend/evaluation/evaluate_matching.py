"""Reproducible R2.2 matching evaluation runner.

Loads the 30-case labelled synthetic dataset and evaluates the ACTUAL
matching implementation (`services.matching.rank_workers`) used by
GET /workers/smart-match.

Metrics reported separately:
  - Top-3 Accuracy: (queries with at least one relevant worker in Top-3 / total queries) * 100
  - Precision@3:    (total relevant workers in Top-3 / total returned Top-3 positions)
"""

from __future__ import annotations

import json
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from services.matching import (  # noqa: E402
    AvailabilitySlotInfo,
    DEFAULT_MAX_DISTANCE_KM,
    WorkerCandidate,
    compute_skill_score,
    haversine_km,
    rank_workers,
)

DEFAULT_DATASET_PATH = Path(__file__).resolve().parent / "matching_eval_dataset.json"
TOP_K = 3
TOP_3_ACCURACY_TARGET_PERCENT = 80.0


def _parse_time(value: Optional[str]) -> Optional[time]:
    if not value:
        return None
    parts = str(value).strip().split(":")
    return time(int(parts[0]), int(parts[1]))


def _parse_date(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    return date.fromisoformat(str(value).strip())


def _build_candidates(
    case: Dict[str, Any],
    ref_now: datetime,
) -> List[WorkerCandidate]:
    cust_lat = case.get("customer_lat")
    cust_lng = case.get("customer_lng")
    max_dist = float(case.get("max_distance_km") or DEFAULT_MAX_DISTANCE_KM)
    filter_by_radius = bool(case.get("filter_by_radius", True))
    query = case.get("requested_service")

    candidates: List[WorkerCandidate] = []
    for raw in case.get("candidates", []):
        if raw.get("is_active") is False:
            continue

        w_lat = raw.get("latitude")
        w_lng = raw.get("longitude")
        dist: Optional[float] = None
        if cust_lat is not None and cust_lng is not None and w_lat is not None and w_lng is not None:
            dist = round(max(0.0, haversine_km(float(cust_lat), float(cust_lng), float(w_lat), float(w_lng))), 2)

        if filter_by_radius and cust_lat is not None and cust_lng is not None:
            if dist is None or dist > max_dist:
                continue

        linked = tuple(str(s) for s in raw.get("linked_services", []))
        if query and compute_skill_score(query, raw.get("skill"), linked) <= 0.0:
            continue

        slots = tuple(
            AvailabilitySlotInfo(
                available_day=s.get("available_day"),
                start_time=_parse_time(s.get("start_time")),
                end_time=_parse_time(s.get("end_time")),
                is_available=bool(s.get("is_available", True)),
            )
            for s in raw.get("weekly_slots", [])
        )
        days_ago = raw.get("created_at_days_ago")
        created_at = ref_now - timedelta(days=int(days_ago)) if days_ago is not None else None

        candidates.append(
            WorkerCandidate(
                worker_id=int(raw["id"]),
                skill=raw.get("skill"),
                linked_services=linked,
                distance_km=dist,
                latitude=float(w_lat) if w_lat is not None else None,
                longitude=float(w_lng) if w_lng is not None else None,
                rating_avg=raw.get("rating_avg"),
                review_count=int(raw.get("review_count", 0)),
                availability=raw.get("availability"),
                current_status=raw.get("current_status"),
                availability_slots=slots,
                completed_jobs=raw.get("completed_jobs", 0),
                created_at=created_at,
                is_active=True,
            )
        )
    return candidates


def evaluate_dataset(dataset_path: Path = DEFAULT_DATASET_PATH) -> Dict[str, Any]:
    data = json.loads(Path(dataset_path).read_text(encoding="utf-8"))
    ref_now = datetime.fromisoformat(data["reference_now"])
    cases = data.get("cases", [])

    per_case: List[Dict[str, Any]] = []
    total_hits = 0
    total_relevant_in_top3 = 0
    total_returned_top3 = 0

    for case in cases:
        relevant_ids = {int(wid) for wid in case.get("relevant_worker_ids", [])}
        candidates = _build_candidates(case, ref_now)

        ranked = rank_workers(
            candidates,
            query=case.get("requested_service"),
            customer_lat=case.get("customer_lat"),
            customer_lng=case.get("customer_lng"),
            max_distance_km=float(case.get("max_distance_km") or DEFAULT_MAX_DISTANCE_KM),
            requested_date=_parse_date(case.get("requested_date")),
            requested_time=_parse_time(case.get("requested_time")),
            enable_exploration=True,
            rotation_key=f"eval:{case['case_id']}",
            now=ref_now,
        )

        top3 = ranked[:TOP_K]
        top3_ids = [sc.worker_id for sc in top3]
        matched_ids = [wid for wid in top3_ids if wid in relevant_ids]
        hit = 1 if len(matched_ids) > 0 else 0
        returned_count = len(top3)

        total_hits += hit
        total_relevant_in_top3 += len(matched_ids)
        total_returned_top3 += returned_count

        case_precision = (len(matched_ids) / returned_count) if returned_count > 0 else 0.0
        per_case.append(
            {
                "case_id": case["case_id"],
                "scenario": case.get("scenario", ""),
                "requested_service": case.get("requested_service", ""),
                "eligible_count": len(candidates),
                "returned_top3_count": returned_count,
                "top3_ids": top3_ids,
                "top3_scores": [
                    {
                        "id": sc.worker_id,
                        "match_score": round(sc.match_score, 4),
                        "S": sc.skill_score,
                        "D": sc.distance_score,
                        "R": sc.rating_score,
                        "A": sc.availability_score,
                        "new": sc.is_new_worker,
                        "exp_slot": sc.is_exploration_slot,
                    }
                    for sc in top3
                ],
                "relevant_ids": sorted(relevant_ids),
                "matched_in_top3": matched_ids,
                "top3_hit": hit,
                "case_precision_at_3": round(case_precision, 4),
                "relevance_explanation": case.get("relevance_explanation", ""),
            }
        )

    total_cases = len(cases)
    top3_accuracy_pct = (total_hits / total_cases) * 100.0 if total_cases > 0 else 0.0
    precision_at_3 = (total_relevant_in_top3 / total_returned_top3) if total_returned_top3 > 0 else 0.0

    return {
        "dataset_path": str(dataset_path),
        "reference_now": data["reference_now"],
        "total_cases": total_cases,
        "top3_hits": total_hits,
        "top3_misses": total_cases - total_hits,
        "top3_accuracy_percent": round(top3_accuracy_pct, 2),
        "target_met": top3_accuracy_pct >= TOP_3_ACCURACY_TARGET_PERCENT,
        "total_relevant_in_top3": total_relevant_in_top3,
        "total_returned_top3_positions": total_returned_top3,
        "precision_at_3": round(precision_at_3, 4),
        "cases": per_case,
    }


def main() -> int:
    report = evaluate_dataset()
    print("=== WorkMithra R2.2 Matching Evaluation ===")
    print(f"Dataset:        {report['dataset_path']}")
    print(f"Reference time: {report['reference_now']}")
    print(f"Total cases:    {report['total_cases']}")
    print("-" * 92)
    for c in report["cases"]:
        status = "HIT " if c["top3_hit"] == 1 else "MISS"
        print(
            f"[{status}] {c['case_id']} ({c['scenario']:<24}) "
            f"q={c['requested_service']!r:<26} "
            f"ret={c['returned_top3_count']}/3 "
            f"top3={c['top3_ids']} rel={c['relevant_ids']} "
            f"p@3={c['case_precision_at_3']:.2f}"
        )
        if c["top3_hit"] == 0:
            print(f"       Reason: {c['relevance_explanation']}")
            print(f"       Scored: {c['top3_scores']}")
    print("-" * 92)
    print(
        f"Top-3 Accuracy: {report['top3_hits']}/{report['total_cases']} "
        f"= {report['top3_accuracy_percent']:.2f}% "
        f"(target >= {TOP_3_ACCURACY_TARGET_PERCENT:.0f}% -> {'PASS' if report['target_met'] else 'FAIL'})"
    )
    print(
        f"Precision@3:    {report['total_relevant_in_top3']}/{report['total_returned_top3_positions']} "
        f"= {report['precision_at_3']:.4f} ({report['precision_at_3'] * 100:.2f}%)"
    )
    return 0 if report["target_met"] else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
