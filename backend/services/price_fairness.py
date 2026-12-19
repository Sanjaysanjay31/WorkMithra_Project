"""R2.4 area-average price fairness comparison.

Pure domain calculations using Decimal arithmetic so boundary values (exactly
-10% and +10%) are classified deterministically without float drift.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from services.matching import normalize_text, primary_canonical_service

MIN_COMPARABLE_PRICES: int = 3
NEAR_AVERAGE_THRESHOLD_PERCENT: Decimal = Decimal("10")
_TWO_DP = Decimal("0.01")


@dataclass(frozen=True)
class PriceFairnessResult:
    worker_price: Optional[float]
    area_average_price: Optional[float]
    price_difference_percent: Optional[float]
    price_fairness: str  # "below_average" | "near_average" | "above_average" | "insufficient_data"
    comparable_count: int
    price_unit: Optional[str]  # "service" | "hourly" | None

    def to_dict(self) -> Dict[str, object]:
        return {
            "worker_price": self.worker_price,
            "area_average_price": self.area_average_price,
            "price_difference_percent": self.price_difference_percent,
            "price_fairness": self.price_fairness,
            "comparable_count": self.comparable_count,
            "price_unit": self.price_unit,
        }


def to_valid_price(value: object) -> Optional[Decimal]:
    """Parse a positive finite price as Decimal, or return None if invalid."""
    if value is None or isinstance(value, bool):
        return None
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not dec.is_finite() or dec <= Decimal("0"):
        return None
    return dec


def resolve_area_key(pincode: Optional[str], city: Optional[str]) -> Optional[Tuple[str, str]]:
    """Prefer specific area (pincode); fall back to normalized city if pincode is unset.

    Returns None when neither pincode nor city is available so unrelated areas
    are never merged."""
    pin = normalize_text(pincode)
    if pin:
        return ("pincode", pin)
    c = normalize_text(city)
    if c:
        return ("city", c)
    return None


def resolve_service_key(
    service_id: Optional[int],
    skill: Optional[str],
    price_unit: Optional[str],
) -> Optional[Tuple[str, object]]:
    """Return a strict comparison key that never mixes service types or units."""
    if price_unit == "service":
        if service_id is None:
            return None
        return ("service_id", int(service_id))
    if price_unit == "hourly":
        canon = primary_canonical_service(skill)
        if not canon:
            return None
        return ("skill", canon)
    return None


def classify_price_difference(diff_percent: Decimal) -> str:
    """Classify percentage difference against local average:
      - < -10%  : below_average
      - [-10%, +10%] inclusive : near_average
      - > +10%  : above_average
    """
    if diff_percent < -NEAR_AVERAGE_THRESHOLD_PERCENT:
        return "below_average"
    if diff_percent > NEAR_AVERAGE_THRESHOLD_PERCENT:
        return "above_average"
    return "near_average"


def compute_price_fairness(
    worker_price: object,
    comparable_prices: Sequence[object],
    price_unit: Optional[str] = None,
) -> PriceFairnessResult:
    """Compute local price fairness for a worker against comparable prices of the
    SAME service, SAME area, and SAME pricing unit.

    Requires at least MIN_COMPARABLE_PRICES (3) valid positive prices (which
    includes the worker's own valid price, matching the R2.4 formula example).
    """
    w_dec = to_valid_price(worker_price)
    valid_prices: List[Decimal] = []
    for p in comparable_prices:
        dec = to_valid_price(p)
        if dec is not None:
            valid_prices.append(dec)

    count = len(valid_prices)
    w_out = float(w_dec.quantize(_TWO_DP, rounding=ROUND_HALF_UP)) if w_dec is not None else None

    if w_dec is None or count < MIN_COMPARABLE_PRICES:
        return PriceFairnessResult(
            worker_price=w_out,
            area_average_price=None,
            price_difference_percent=None,
            price_fairness="insufficient_data",
            comparable_count=count,
            price_unit=price_unit,
        )

    avg = sum(valid_prices, Decimal("0")) / Decimal(count)
    if avg <= Decimal("0"):
        return PriceFairnessResult(
            worker_price=w_out,
            area_average_price=None,
            price_difference_percent=None,
            price_fairness="insufficient_data",
            comparable_count=count,
            price_unit=price_unit,
        )

    diff_pct = ((w_dec - avg) / avg) * Decimal("100")
    label = classify_price_difference(diff_pct)
    return PriceFairnessResult(
        worker_price=w_out,
        area_average_price=float(avg.quantize(_TWO_DP, rounding=ROUND_HALF_UP)),
        price_difference_percent=float(diff_pct.quantize(_TWO_DP, rounding=ROUND_HALF_UP)),
        price_fairness=label,
        comparable_count=count,
        price_unit=price_unit,
    )


def compute_grouped_price_fairness(
    target_price: object,
    target_unit: Optional[str],
    target_area: Optional[Tuple[str, str]],
    target_service_key: Optional[Tuple[str, object]],
    peer_entries: Iterable[Tuple[Optional[Tuple[str, str]], Optional[Tuple[str, object]], Optional[str], object]],
) -> PriceFairnessResult:
    """Filter `peer_entries` of (area_key, service_key, unit, price) strictly to
    matching area, service, and unit before computing fairness."""
    if target_area is None or target_service_key is None or target_unit not in ("service", "hourly"):
        w_dec = to_valid_price(target_price)
        return PriceFairnessResult(
            worker_price=float(w_dec.quantize(_TWO_DP, rounding=ROUND_HALF_UP)) if w_dec is not None else None,
            area_average_price=None,
            price_difference_percent=None,
            price_fairness="insufficient_data",
            comparable_count=0,
            price_unit=target_unit,
        )

    matching_prices: List[Decimal] = []
    for area_key, service_key, unit, price in peer_entries:
        if area_key != target_area or service_key != target_service_key or unit != target_unit:
            continue
        dec = to_valid_price(price)
        if dec is not None:
            matching_prices.append(dec)

    return compute_price_fairness(target_price, matching_prices, price_unit=target_unit)
