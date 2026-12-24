"""When a savings goal or yearly-bill pot will be full."""
from datetime import date
from decimal import Decimal, ROUND_CEILING
from typing import Optional

from dateutil.relativedelta import relativedelta


def _month(d: date) -> date:
    return d.replace(day=1)


def first_month(starts_on: Optional[date], today: date) -> date:
    """Month of the next planned contribution: next month, or later if the
    plan starts later."""
    upcoming = _month(today) + relativedelta(months=1)
    return max(upcoming, _month(starts_on)) if starts_on else upcoming


def finish_month(remaining: Decimal, monthly: Decimal, starts_on: Optional[date], today: date) -> Optional[date]:
    """First day of the month the target is reached. None if already full or
    nothing is planned."""
    if remaining <= 0 or monthly <= 0:
        return None
    n = int((remaining / monthly).to_integral_value(ROUND_CEILING))
    if n > 1200:
        return None
    return first_month(starts_on, today) + relativedelta(months=n - 1)


def needed_per_month(remaining: Decimal, due: Optional[date], starts_on: Optional[date], today: date) -> Optional[Decimal]:
    """Contribution that fills the pot by the due month. The full remaining
    amount when no contribution month is left; None without a due date."""
    if due is None or remaining <= 0:
        return None
    first = first_month(starts_on, today)
    months = (due.year - first.year) * 12 + due.month - first.month + 1
    return (remaining / max(months, 1)).quantize(Decimal("0.01"), ROUND_CEILING)
