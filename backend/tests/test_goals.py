from datetime import date
from decimal import Decimal as D

from app.utils.goals import finish_month, needed_per_month

TODAY = date(2026, 12, 24)


def test_finish_counts_from_start_month():
    assert finish_month(D("270895"), D("33910"), date(2027, 4, 1), TODAY) == date(2027, 11, 1)


def test_finish_defaults_to_next_month():
    assert finish_month(D("100"), D("100"), None, TODAY) == date(2027, 1, 1)
    assert finish_month(D("101"), D("100"), None, TODAY) == date(2027, 2, 1)


def test_past_start_is_ignored():
    assert finish_month(D("100"), D("100"), date(2020, 1, 1), TODAY) == date(2027, 1, 1)


def test_no_finish_when_full_or_unplanned():
    assert finish_month(D("0"), D("100"), None, TODAY) is None
    assert finish_month(D("100"), D("0"), None, TODAY) is None


def test_needed_per_month():
    assert needed_per_month(D("1200"), date(2027, 12, 5), None, TODAY) == D("100.00")
    assert needed_per_month(D("1200"), date(2026, 12, 30), None, TODAY) == D("1200.00")
    assert needed_per_month(D("1200"), None, None, TODAY) is None
