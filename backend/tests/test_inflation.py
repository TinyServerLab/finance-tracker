"""Run from backend/: python -m pytest tests"""
from datetime import date
from decimal import Decimal as D

from app.utils.inflation import (
    annualised_pct, basket, change_pct, is_shrinkflation, median_by,
    month_key, months_between, unit_price, yoy_pct,
)


def test_unit_price_per_kg_litre_piece():
    assert unit_price(D("30"), D("1"), D("500"), "ml") == D("60.00")   # 500 ml for 30 -> 60/L
    assert unit_price(D("90"), D("2"), D("250"), "g") == D("180.00")   # 2 x 250 g for 90 -> 180/kg
    assert unit_price(D("50"), D("5"), D("1"), "pc") == D("10.00")


def test_shrinkflation_shows_as_unit_price_rise():
    before = unit_price(D("50"), D("1"), D("500"), "g")
    after = unit_price(D("50"), D("1"), D("450"), "g")
    assert change_pct(before, after) == D("11.11")
    assert is_shrinkflation(D("500"), D("50"), D("450"), D("50"))
    # 30 for 1 kg -> 30 for 900 g: must be 11.11%, not skewed by rounding 33.33/kg.
    assert change_pct(unit_price(D("30"), D("1"), D("1000"), "g"), unit_price(D("30"), D("1"), D("900"), "g")) == D("11.11")
    # Loose tomatoes: less weight, proportionally less money -> not shrinkflation.
    assert not is_shrinkflation(D("1000"), D("40"), D("800"), D("32"))


def test_median_by_ignores_one_off_offer():
    m = median_by([("2026-01", D("60")), ("2026-01", D("62")), ("2026-01", D("30")), ("2026-02", D("64"))])
    assert m == {"2026-01": D("60.00"), "2026-02": D("64.00")}
    assert list(m) == ["2026-01", "2026-02"]


def test_months_and_keys():
    assert month_key(date(2026, 3, 9)) == "2026-03"
    assert months_between("2025-11", "2026-02") == 3


def test_annualised_needs_enough_history():
    assert annualised_pct(D("100"), D("110"), 2) is None
    assert annualised_pct(D("100"), D("110"), 12) == D("10.00")
    assert annualised_pct(D("100"), D("105"), 6) == D("10.25")


def test_yoy():
    assert yoy_pct({"2025-06": D("190"), "2026-06": D("199.5")}) == D("5.00")
    assert yoy_pct({"2026-05": D("190"), "2026-06": D("199.5")}) is None
    assert yoy_pct({}) is None


def test_basket_index_weights_by_spend_and_carries_prices_forward():
    months = ["2026-01", "2026-02", "2026-03", "2026-04"]
    prices = {
        "milk": {"2026-01": D("60"), "2026-04": D("66")},   # +10%, spend 300
        "rice": {"2026-01": D("50"), "2026-02": D("50")},   # flat, spend 100
        "once": {"2026-03": D("999")},                      # one month only: no signal
    }
    weights = {"milk": D("300"), "rice": D("100"), "once": D("999")}
    points, rate = basket(prices, weights, months)
    assert points == [D("100.00"), D("100.00"), D("100.00"), D("107.50")]
    # 7.5% over the 3 months observed, compounded to a year.
    assert rate == annualised_pct(D("100"), D("107.50"), 3)


def test_basket_empty_and_short_history():
    assert basket({}, {}, ["2026-01"]) == ([None], None)
    points, rate = basket({"a": {"2026-01": D("10"), "2026-02": D("11")}}, {"a": D("5")}, ["2026-01", "2026-02"])
    assert points == [D("100.00"), D("110.00")]
    assert rate is None  # one month apart is too short to annualise
