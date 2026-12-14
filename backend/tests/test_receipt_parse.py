"""Run from backend/: python -m pytest tests"""
from datetime import date

from app.utils.receipt_parse import find_date, parse_item, parse_receipt_text

TODAY = date(2026, 12, 14)

SUPERMARKET = """\
    D MART
AVENUE SUPERMARTS LTD
GSTIN: 27AACCA8432H1ZQ   Ph: 022-33400500
TAX INVOICE
Bill No: 4521  Date: 05/10/2026 18:42
Particulars           Qty   Rate    Value
AMUL TAAZA 500ML        2   30.00   60.00
TATA SALT 1KG           1   28.00   28.00
TOMATO LOOSE        1.250   40.00   50.00
8901234567890 SURF EXCEL 1 KG   1  140.00  140.00
Total Qty: 5.25
Sub Total                          278.00
CGST 2.5%                            3.10
SGST 2.5%                            3.10
Grand Total                     ₹ 284.20
Cash                               300.00
Change                              15.80
Thank you! Visit again
"""

RESTAURANT = """\
Hotel Saravana Bhavan
Chennai
Date: 12-Nov-26   Table 7
Paneer Butter Masala   1  240.00
Butter Naan            3   60.00  180.00
Service Charge                24.00
Net Amount                   444.00
"""


def test_supermarket_bill():
    r = parse_receipt_text(SUPERMARKET, TODAY)
    assert r["merchant"] == "D Mart"
    assert r["receipt_date"] == "2026-10-05"
    assert r["total"] == 284.20
    names = [(i["product_name"], i["base_unit"], i["pack_size"], i["quantity"], i["line_total"]) for i in r["items"]]
    assert names == [
        ("Amul Taaza", "ml", 500.0, 2.0, 60.0),
        ("Tata Salt", "g", 1000.0, 1.0, 28.0),
        ("Tomato Loose", "g", 1250.0, 1.0, 50.0),   # sold by weight
        ("Surf Excel", "g", 1000.0, 1.0, 140.0),    # item code stripped
    ]
    assert r["items"][0]["raw_name"] == "AMUL TAAZA 500ML"


def test_restaurant_bill():
    r = parse_receipt_text(RESTAURANT, TODAY)
    assert r["merchant"] == "Hotel Saravana Bhavan"
    assert r["receipt_date"] == "2026-11-12"
    assert r["total"] == 444.00
    assert [(i["product_name"], i["base_unit"], i["quantity"], i["line_total"]) for i in r["items"]] == [
        ("Paneer Butter Masala", "pc", 1.0, 240.0),
        ("Butter Naan", "pc", 3.0, 180.0),
    ]  # service charge is not an item


def test_item_line_variants():
    assert parse_item("MILK 30.00 60.00")["quantity"] == 2.0       # rate, amount
    assert parse_item("Phone: 9876543210") is None                  # no money amount
    assert parse_item("Round off 0.20") is None
    assert parse_item("ONION 0.750 26.25")["pack_size"] == 750.0


def test_dates():
    assert find_date("Dt 2026-03-09", TODAY) == date(2026, 3, 9)
    assert find_date("10/25/2026", TODAY) == date(2026, 10, 25)      # month-first only valid reading
    assert find_date("31/12/2026", TODAY) is None                     # in the future
    assert find_date("no date here 12.50", TODAY) is None


def test_empty_text():
    r = parse_receipt_text("", TODAY)
    assert r == {"merchant": "", "receipt_date": None, "total": 0.0, "category": None, "items": []}
