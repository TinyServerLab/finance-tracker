from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from typing import Optional

from dateutil.relativedelta import relativedelta
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_current_user
from app.models import CpiReference, Product, Receipt, ReceiptItem, User
from app.schemas import (
    CpiPoint, GroupInflation, IndexPoint, InflationSummary, ItemHistory, ItemInflation,
    Observation, PricePoint, Shrinkflation, StoreComparison, StoreCount, StorePrice, StoresReport,
)
from app.utils.inflation import (
    CENT, DISPLAY_UNIT, annualised_pct, basket, change_pct, is_shrinkflation,
    median_by, month_key, months_between, unit_price, yoy_pct,
)

router = APIRouter(prefix="/inflation", tags=["inflation"])


def _window(months: int) -> tuple[date, list[str]]:
    """First day of the window and its month keys, ending this month."""
    start = date.today().replace(day=1) - relativedelta(months=months - 1)
    return start, [month_key(start + relativedelta(months=i)) for i in range(months)]


def _observations(db: Session, since: date, product_id: Optional[int] = None) -> dict[Product, list[Observation]]:
    """Every confirmed purchase of each product since `since`, oldest first."""
    q = (
        db.query(Product, Receipt.receipt_date, Receipt.merchant,
                 ReceiptItem.quantity, ReceiptItem.pack_size, ReceiptItem.line_total)
        .join(ReceiptItem, ReceiptItem.product_id == Product.id)
        .join(Receipt, Receipt.id == ReceiptItem.receipt_id)
        .filter(Receipt.status == "confirmed", Receipt.receipt_date >= since, ReceiptItem.line_total > 0)
    )
    if product_id is not None:
        q = q.filter(Product.id == product_id)
    out: dict[Product, list[Observation]] = defaultdict(list)
    for p, d, merchant, qty, pack, total in q.order_by(Receipt.receipt_date, ReceiptItem.id).all():
        out[p].append(Observation(
            date=d, merchant=merchant, price=unit_price(total, qty, pack, p.base_unit),
            quantity=qty, pack_size=pack, line_total=total,
        ))
    return out


def _monthly(obs: list[Observation]) -> dict[str, Decimal]:
    return median_by((month_key(o.date), o.price) for o in obs)


def _basket(by_product: dict[Product, list[Observation]], months: list[str]):
    prices = {p.id: _monthly(obs) for p, obs in by_product.items()}
    weights = {p.id: sum(o.line_total for o in obs) for p, obs in by_product.items()}
    return basket(prices, weights, months)


def cpi_series(db: Session) -> dict[str, Decimal]:
    return {c.month: Decimal(c.value) for c in db.query(CpiReference).all()}


def personal_inflation(db: Session, months: int = 12) -> Optional[Decimal]:
    """The household's annualised basket inflation over the last `months`,
    or None without enough receipt history."""
    since, keys = _window(months)
    return _basket(_observations(db, since), keys)[1]


@router.get("/summary", response_model=InflationSummary)
def summary(
    months: int = Query(12, ge=3, le=36),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    since, keys = _window(months)
    by_product = _observations(db, since)
    points, rate = _basket(by_product, keys)

    cpi = cpi_series(db)
    cpi_base = next((cpi[m] for m in keys if m in cpi), None)
    index = [
        IndexPoint(
            month=m,
            personal=p,
            cpi=(cpi[m] / cpi_base * 100).quantize(CENT) if cpi_base and m in cpi else None,
        )
        for m, p in zip(keys, points)
    ]

    items = []
    for p, obs in by_product.items():
        monthly = _monthly(obs)
        prices = list(monthly.values())
        items.append(ItemInflation(
            product_id=p.id,
            name=p.name,
            product_group=p.product_group,
            unit=DISPLAY_UNIT[p.base_unit],
            first_price=prices[0],
            latest_price=prices[-1],
            change_pct=change_pct(prices[0], prices[-1]) if len(prices) > 1 else None,
            annualised_pct=annualised_pct(prices[0], prices[-1], months_between(min(monthly), max(monthly))),
            purchases=len(obs),
            spend=sum(o.line_total for o in obs),
            monthly=[PricePoint(month=m, price=v) for m, v in monthly.items()],
        ))
    items.sort(key=lambda i: (i.change_pct is None, -(i.change_pct or 0), -i.spend))

    groups = []
    for g in {p.product_group for p in by_product}:
        subset = {p: obs for p, obs in by_product.items() if p.product_group == g}
        g_points, g_rate = _basket(subset, keys)
        groups.append(GroupInflation(
            product_group=g,
            items=len(subset),
            spend=sum(o.line_total for obs in subset.values() for o in obs),
            change_pct=g_points[-1] - 100 if g_points and g_points[-1] is not None else None,
            annualised_pct=g_rate,
        ))
    groups.sort(key=lambda g: -g.spend)

    shrink = []
    for p, obs in by_product.items():
        a, b = obs[0], obs[-1]
        if is_shrinkflation(a.pack_size, a.line_total / a.quantity, b.pack_size, b.line_total / b.quantity):
            shrink.append(Shrinkflation(
                product_id=p.id, name=p.name, base_unit=p.base_unit,
                first_date=a.date, first_pack=a.pack_size, first_pack_price=(a.line_total / a.quantity).quantize(CENT),
                last_date=b.date, last_pack=b.pack_size, last_pack_price=(b.line_total / b.quantity).quantize(CENT),
            ))

    return InflationSummary(
        months=months, personal_rate=rate, cpi_yoy=yoy_pct(cpi),
        index=index, items=items, groups=groups, shrinkflation=shrink,
    )


@router.get("/items/{product_id}", response_model=ItemHistory)
def item_history(
    product_id: int,
    months: int = Query(24, ge=1, le=60),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    p = db.get(Product, product_id)
    if not p:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found")
    since, _keys = _window(months)
    obs = _observations(db, since, product_id).get(p, [])
    return ItemHistory(product_id=p.id, name=p.name, unit=DISPLAY_UNIT[p.base_unit], observations=obs)


@router.get("/stores", response_model=StoresReport)
def store_comparison(
    months: int = Query(6, ge=1, le=36),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """For each item bought at two or more stores: its median price at each,
    cheapest first, and how often each store came out cheapest."""
    since, _keys = _window(months)
    items = []
    wins: Counter = Counter()
    for p, obs in _observations(db, since).items():
        by_store = median_by((o.merchant, o.price) for o in obs)
        if len(by_store) < 2:
            continue
        counts = Counter(o.merchant for o in obs)
        stores = sorted(
            (StorePrice(merchant=m, price=v, purchases=counts[m]) for m, v in by_store.items()),
            key=lambda s: s.price,
        )
        wins[stores[0].merchant] += 1
        items.append(StoreComparison(
            product_id=p.id, name=p.name, unit=DISPLAY_UNIT[p.base_unit], stores=stores,
            saving_pct=(100 - stores[0].price / stores[-1].price * 100).quantize(CENT),
        ))
    items.sort(key=lambda i: -i.saving_pct)
    return StoresReport(items=items, stores=[StoreCount(merchant=m, cheapest_for=n) for m, n in wins.most_common()])


@router.get("/cpi", response_model=list[CpiPoint])
def list_cpi(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return db.query(CpiReference).order_by(CpiReference.month.desc()).all()


@router.put("/cpi", response_model=CpiPoint)
def set_cpi(body: CpiPoint, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    row = db.get(CpiReference, body.month)
    if row:
        row.value = body.value
    else:
        row = CpiReference(month=body.month, value=body.value)
        db.add(row)
    db.commit()
    return row


@router.delete("/cpi/{month}", status_code=status.HTTP_204_NO_CONTENT)
def delete_cpi(month: str, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    db.query(CpiReference).filter(CpiReference.month == month).delete()
    db.commit()
