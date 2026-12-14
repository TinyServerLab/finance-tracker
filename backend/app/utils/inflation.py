"""Price-per-unit and inflation maths for scanned receipt items.

Pure functions (no database) so they can be unit-tested; routers/inflation.py
feeds them query rows. Months are "YYYY-MM" strings throughout."""
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from statistics import median
from typing import Hashable, Iterable, Optional

# Prices are compared per kg / litre / piece rather than per pack, so a pack
# shrinking from 500 g to 450 g at the same price shows up as an 11% rise.
DISPLAY_SCALE = {"g": Decimal(1000), "ml": Decimal(1000), "pc": Decimal(1)}
DISPLAY_UNIT = {"g": "kg", "ml": "L", "pc": "pc"}

# Annualising a change seen over a few weeks gives absurd yearly figures.
MIN_MONTHS_TO_ANNUALISE = 3

CENT = Decimal("0.01")
# Unit prices keep 4 places: rounding ₹33.333/kg to cents first would skew
# percentage changes on cheap-per-unit items.
PRICE_Q = Decimal("0.0001")


def unit_price(line_total: Decimal, quantity: Decimal, pack_size: Decimal, base_unit: str) -> Decimal:
    """Price per kg / L / piece."""
    return (Decimal(line_total) / (Decimal(quantity) * Decimal(pack_size)) * DISPLAY_SCALE[base_unit]).quantize(PRICE_Q, ROUND_HALF_UP)


def month_key(d: date) -> str:
    return d.strftime("%Y-%m")


def months_between(a: str, b: str) -> int:
    ya, ma = map(int, a.split("-"))
    yb, mb = map(int, b.split("-"))
    return (yb - ya) * 12 + (mb - ma)


def median_by(pairs: Iterable[tuple[Hashable, Decimal]]) -> dict:
    """Median value per key, keys in sorted order. Medians, so one offer or
    bulk deal doesn't swing a month (or a store)."""
    grouped: dict = defaultdict(list)
    for key, value in pairs:
        grouped[key].append(Decimal(value))
    return {k: Decimal(median(v)).quantize(PRICE_Q, ROUND_HALF_UP) for k, v in sorted(grouped.items())}


def change_pct(first: Decimal, last: Decimal) -> Optional[Decimal]:
    if first <= 0:
        return None
    return ((last / first - 1) * 100).quantize(CENT, ROUND_HALF_UP)


def annualised_pct(first: Decimal, last: Decimal, months: int) -> Optional[Decimal]:
    """Compound yearly rate for a move from `first` to `last` over `months`."""
    if months < MIN_MONTHS_TO_ANNUALISE or first <= 0 or last <= 0:
        return None
    rate = (float(last / first) ** (12 / months) - 1) * 100
    return Decimal(str(rate)).quantize(CENT, ROUND_HALF_UP)


def yoy_pct(series: dict[str, Decimal]) -> Optional[Decimal]:
    """Latest month against the same month a year earlier (e.g. CPI)."""
    if not series:
        return None
    latest = max(series)
    y, m = map(int, latest.split("-"))
    year_ago = f"{y - 1:04d}-{m:02d}"
    if year_ago not in series:
        return None
    return change_pct(series[year_ago], series[latest])


def basket(
    prices: dict[Hashable, dict[str, Decimal]],
    weights: dict[Hashable, Decimal],
    months: list[str],
) -> tuple[list[Optional[Decimal]], Optional[Decimal]]:
    """The household's own price index over `months`, and its yearly rate.

    `prices` maps each item to its monthly median price ({month: price},
    sorted); `weights` is what was spent on each item. Each month the index
    is the spend-weighted average of every item's price relative to its first
    observed price (a fixed-basket / Laspeyres index), 100 = no change.

    Only items seen in at least two months carry a price signal, so the rest
    are left out. A month with no purchase of an item carries its last price
    forward; months before an item was first bought use that first price, so
    it adds no change until it is seen.

    The rate is annualised over the span the basket was actually observed,
    not the whole window, so a household that started scanning recently
    isn't shown a diluted figure."""
    items = {k: ps for k, ps in prices.items() if len(ps) >= 2 and weights.get(k, 0) > 0}
    if not items:
        return [None] * len(months), None

    total_weight = sum(Decimal(weights[k]) for k in items)
    first = {k: next(iter(ps.values())) for k, ps in items.items()}
    last = dict(first)
    points: list[Optional[Decimal]] = []
    for m in months:
        for k, ps in items.items():
            if m in ps:
                last[k] = ps[m]
        index = sum(Decimal(weights[k]) * last[k] / first[k] for k in items) / total_weight * 100
        points.append(index.quantize(CENT, ROUND_HALF_UP))

    span = months_between(min(next(iter(ps)) for ps in items.values()), max(max(ps) for ps in items.values()))
    rate = annualised_pct(Decimal(100), points[-1], span) if points else None
    return points, rate


def is_shrinkflation(first_pack: Decimal, first_pack_price: Decimal, last_pack: Decimal, last_pack_price: Decimal) -> bool:
    """Smaller pack for about the same (or more) money. Loose goods bought by
    weight change size every time, but their price moves with the weight, so
    the price condition keeps them out."""
    return last_pack < first_pack and last_pack_price >= first_pack_price * Decimal("0.95")
