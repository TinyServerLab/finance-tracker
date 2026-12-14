"""Turn OCR'd receipt text (Tesseract, or a PDF's text layer) into the same
fields the vision models return.

Regex heuristics tuned for typical Indian printed bills. Store, date and
total are usually right; item lines are best effort, and the review page is
where a person fixes them. Returns a plain dict shaped like
receipt_ocr.ExtractedReceipt."""
import re
from datetime import date, timedelta
from typing import Optional

# A money amount with exactly two decimals ("1,250.00"). Requiring decimals
# keeps phone numbers, GSTINs and bill numbers out of the amount columns.
MONEY = r"\d[\d,]*\.\d{2}"
ITEM_LINE = re.compile(rf"^(?P<name>.*?[A-Za-z].*?)\s+(?P<nums>(?:[\d,]+(?:\.\d+)?\s+)*{MONEY})\s*$")
SIZE = re.compile(r"(\d+(?:\.\d+)?)\s*(kgs?|gms?|grams?|gr|g|ltrs?|litres?|liters?|lt|l|ml)\b", re.I)
SIZE_UNIT = {"kg": ("g", 1000), "g": ("g", 1), "gm": ("g", 1), "gr": ("g", 1), "gram": ("g", 1),
             "l": ("ml", 1000), "lt": ("ml", 1000), "ltr": ("ml", 1000), "litre": ("ml", 1000),
             "liter": ("ml", 1000), "ml": ("ml", 1)}

# Lines that carry an amount but aren't a product bought.
NOT_AN_ITEM = re.compile(
    r"\b(total|sub\s*total|net|gst|cgst|sgst|igst|cess|vat|tax|round|discount|sav(ed|ing|ings)|change|cash|card|upi|"
    r"paid|tender|balance|amount|payable|bill|invoice|charges?|fee|tip|qty|items?|mrp)\b",
    re.I,
)
# Bill-total labels, most specific first.
TOTAL_LABELS = ["grand total", "net amount", "net payable", "amount payable", "total amount",
                "bill amount", "net total", "to pay", "total"]
NOT_THE_TOTAL = re.compile(r"\b(sub\s*total|qty|quantity|items?|sav(ed|ing|ings)|discount|tax|gst)\b", re.I)
HEADER_NOISE = re.compile(r"\b(tax invoice|invoice|bill|receipt|cash memo|welcome|gstin|fssai|phone|ph|tel|mob)\b", re.I)

MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
DATE_DMY = re.compile(r"\b(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4}|\d{2})\b")
DATE_YMD = re.compile(r"\b(\d{4})[/\-.](\d{1,2})[/\-.](\d{1,2})\b")
DATE_DMONY = re.compile(r"\b(\d{1,2})[\s\-/]*([A-Za-z]{3})[a-z]*[\s\-/,]*(\d{4}|\d{2})\b")


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def _amounts(line: str) -> list[float]:
    return [_num(a) for a in re.findall(MONEY, line)]


def _valid_date(y: int, m: int, d: int, today: date) -> Optional[date]:
    if y < 100:
        y += 2000
    try:
        found = date(y, m, d)
    except ValueError:
        return None
    return found if date(2000, 1, 1) <= found <= today + timedelta(days=1) else None


def find_date(text: str, today: date) -> Optional[date]:
    for line in text.splitlines():
        for y, m, d in DATE_YMD.findall(line):
            if found := _valid_date(int(y), int(m), int(d), today):
                return found
        for d, m, y in DATE_DMY.findall(line):
            # Indian bills are day-first; fall back to month-first if that's the only valid reading.
            if found := _valid_date(int(y), int(m), int(d), today) or _valid_date(int(y), int(d), int(m), today):
                return found
        for d, mon, y in DATE_DMONY.findall(line):
            if mon.lower() in MONTHS and (found := _valid_date(int(y), MONTHS[mon.lower()], int(d), today)):
                return found
    return None


def find_total(lines: list[str]) -> Optional[float]:
    for label in TOTAL_LABELS:
        candidates = [
            amounts[-1]
            for line in lines
            if label in line.lower() and not (label == "total" and NOT_THE_TOTAL.search(line))
            and (amounts := _amounts(line))
        ]
        if candidates:
            return max(candidates)
    return None


def find_merchant(lines: list[str]) -> str:
    for line in lines[:6]:
        cleaned = re.sub(r"[^\w&'.\- ]+", " ", line).strip(" .-")
        if len(re.findall(r"[A-Za-z]", cleaned)) >= 3 and not HEADER_NOISE.search(cleaned) and not re.search(MONEY, cleaned):
            cleaned = " ".join(cleaned.split())
            return cleaned.title() if cleaned.isupper() else cleaned
    return ""


def parse_item(line: str) -> Optional[dict]:
    m = ITEM_LINE.match(line.strip())
    if not m or NOT_AN_ITEM.search(m["name"]):
        return None
    nums = [_num(n) for n in m["nums"].split()]
    line_total = nums[-1]
    quantity = 1.0
    if len(nums) >= 3:                      # qty  rate  amount
        quantity = nums[-3]
    elif len(nums) == 2:                    # qty amount, or rate amount
        first = nums[0]
        # A 2-decimal first column is a rate; weights print with 3 (0.750).
        if re.fullmatch(MONEY, m["nums"].split()[0]) and first > 0 and abs(line_total / first - round(line_total / first)) < 0.01:
            quantity = round(line_total / first) or 1.0
        else:
            quantity = first
    if not 0 < quantity <= 999:
        quantity = 1.0

    raw_name = " ".join(m["name"].split())
    name = re.sub(r"^\d+\s+", "", raw_name)          # serial number / item code
    size = SIZE.search(name)
    if size:
        unit, factor = SIZE_UNIT[size.group(2).lower().rstrip("s")]
        base_unit, pack_size = unit, float(size.group(1)) * factor
        name = (name[:size.start()] + name[size.end():])
    elif quantity != int(quantity):
        # A fractional quantity with no pack size is loose goods sold by the kg.
        base_unit, pack_size, quantity = "g", quantity * 1000, 1.0
    else:
        base_unit, pack_size = "pc", 1.0
    name = " ".join(re.sub(r"[^\w&'\- ]+", " ", name).split()).strip(" -")
    if not name:
        return None
    return {
        "raw_name": raw_name,
        "product_name": name.title() if name.isupper() else name,
        "product_group": "Other",
        "base_unit": base_unit,
        "pack_size": pack_size,
        "quantity": quantity,
        "line_total": line_total,
    }


def parse_receipt_text(text: str, today: date) -> dict:
    lines = [l for l in (l.strip() for l in text.splitlines()) if l]
    items = []
    for line in lines:
        lowered = line.lower()
        if items and any(label in lowered for label in TOTAL_LABELS):
            break  # everything after the bill total is taxes, payment and footer
        if item := parse_item(line):
            items.append(item)
    total = find_total(lines)
    if total is None:
        total = sum(i["line_total"] for i in items) or max((a for l in lines for a in _amounts(l)), default=0.0)
    found_date = find_date(text, today)
    return {
        "merchant": find_merchant(lines),
        "receipt_date": found_date.isoformat() if found_date else None,
        "total": total,
        "category": None,
        "items": items,
    }
