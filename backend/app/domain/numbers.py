"""Parsing of raw numbers, currency units, periods and dates as printed in Indian offer documents.

Rules:
- Raw strings are always preserved by callers; these functions only interpret them.
- "[●]" placeholders (unfilled RHP values), "-", "nil" and "NA" are not numbers -> None.
- Parenthesised values are negative: "(1,234.00)" -> -1234.00.
- Indian digit grouping ("1,23,456.78") is handled by removing separators.
- A currency unit is only applied when it is stated; it is never assumed.
"""

import re
from datetime import date
from decimal import Decimal, InvalidOperation

PLACEHOLDER = re.compile(r"\[\s*[●•\u25cf\u2022]\s*\]|^[\s●•\u25cf]+$")
NIL = {"", "-", "–", "—", "nil", "na", "n.a.", "n.a", "n/a", "none", "not applicable"}

_NUM = re.compile(r"^\d+(\.\d+)?$")


def is_placeholder(raw: str) -> bool:
    return bool(PLACEHOLDER.search(raw or ""))


def parse_number(raw: str | None) -> Decimal | None:
    if raw is None:
        return None
    s = str(raw).strip()
    if not s or is_placeholder(s):
        return None
    s = s.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")
    s = re.sub(r"(?i)^(₹|rs\.?|inr)\s*", "", s).strip()
    s = re.sub(r"(?<=\d)\s*\(\d{1,2}\)$", "", s)  # footnote "(1)" after a number
    s = s.rstrip("*#†%").strip()
    if s.lower() in NIL:
        return None
    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative, s = True, s[1:-1].strip()
    if s.startswith("-"):
        negative, s = True, s[1:].strip()
    s = s.replace(",", "").replace(" ", "")
    if not _NUM.match(s):
        return None
    try:
        value = Decimal(s)
    except InvalidOperation:
        return None
    return -value if negative else value


# ---------------------------------------------------------------- currency units

# multiplier converting the stated unit into rupees crore
CURRENCY_UNITS: list[tuple[str, re.Pattern, Decimal]] = [
    ("₹ million", re.compile(r"(₹|rs\.?|inr|rupees)\s*(in\s+)?(million|mn)\b|\bin\s+(₹|rs\.?|inr)?\s*(million|mn)\b", re.I), Decimal("0.1")),
    ("₹ lakh", re.compile(r"(₹|rs\.?|inr|rupees)\s*(in\s+)?(lakhs?|lacs?)\b|\bin\s+(₹|rs\.?|inr)?\s*(lakhs?|lacs?)\b", re.I), Decimal("0.01")),
    ("₹ crore", re.compile(r"(₹|rs\.?|inr|rupees)\s*(in\s+)?(crores?|cr)\b|\bin\s+(₹|rs\.?|inr)?\s*(crores?)\b", re.I), Decimal("1")),
    ("₹ billion", re.compile(r"(₹|rs\.?|inr|rupees)\s*(in\s+)?(billion|bn)\b", re.I), Decimal("100")),
    ("₹ thousand", re.compile(r"(₹|rs\.?|inr|rupees)\s*(in\s+)?(thousands?|'000)\b", re.I), Decimal("0.0001")),
]
WORD_MULTIPLIER = {
    "million": Decimal("0.1"), "mn": Decimal("0.1"), "lakh": Decimal("0.01"), "lakhs": Decimal("0.01"),
    "lac": Decimal("0.01"), "lacs": Decimal("0.01"), "crore": Decimal("1"), "crores": Decimal("1"),
    "cr": Decimal("1"), "billion": Decimal("100"), "bn": Decimal("100"),
}


def detect_currency_units(text: str) -> list[tuple[str, Decimal]]:
    """All distinct currency units stated in the text, in order of first appearance."""
    found: list[tuple[int, str, Decimal]] = []
    for label, pattern, mult in CURRENCY_UNITS:
        m = pattern.search(text or "")
        if m:
            found.append((m.start(), label, mult))
    found.sort()
    return [(label, mult) for _, label, mult in found]


def to_crore(value: Decimal, unit_word: str) -> Decimal | None:
    mult = WORD_MULTIPLIER.get(unit_word.lower().rstrip("."))
    return None if mult is None else value * mult


# ---------------------------------------------------------------- periods

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_MONTH_RE = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_N_MONTHS = {"three": 3, "six": 6, "nine": 9, "3": 3, "6": 6, "9": 9}


def _fy_label(year: int) -> str:
    return f"FY{year}"


def _year(y: str) -> int:
    n = int(y)
    return n + 2000 if n < 100 else n


def _period_end(month: int, year: int, months: int | None) -> str:
    """Fiscal year ends in March. A March end without a stub length is a full fiscal year."""
    if months is None and month == 3:
        return _fy_label(year)
    if months is None:
        months = {6: 3, 9: 6, 12: 9}.get(month, 0)
        if not months:
            return f"{month:02d}-{year}"
    return f"{months}M-{year}-{month:02d}"


def parse_period(text: str) -> str | None:
    """Normalise column headers: 'Fiscal 2026', 'FY 2025-26', 'March 31, 2026' -> FY2026;
    'Three months ended June 30, 2026' -> 3M-2026-06."""
    t = re.sub(r"\s+", " ", (text or "").lower().replace("\n", " ")).strip()
    if not t or len(t) > 120:
        return None

    stub = re.search(r"\b(three|six|nine|3|6|9)[\s-]*months?\b.*?" + _MONTH_RE + r"\s*(\d{1,2})?(?:st|nd|rd|th)?,?\s*(\d{4})", t)
    if stub:
        return _period_end(MONTHS[stub.group(2)[:3]], int(stub.group(4)), _N_MONTHS[stub.group(1)])

    m = re.search(r"\b(?:fiscal|financial year|fy)\s*(?:year\s*)?'?(\d{4}|\d{2})\s*[-–/]\s*'?(\d{2,4})\b", t)
    if m:
        return _fy_label(_year(m.group(2)) if len(m.group(2)) == 4 else _year(m.group(1)) + 1)
    m = re.search(r"\b(?:fiscal|fy)\s*(?:year\s*)?'?(\d{4}|\d{2})\b", t)
    if m:
        return _fy_label(_year(m.group(1)))
    m = re.search(r"\b(\d{4})\s*[-–]\s*(\d{2})\b", t)  # "2025-26"
    if m and int(m.group(2)) == (int(m.group(1)) + 1) % 100:
        return _fy_label(int(m.group(1)) + 1)

    m = re.search(_MONTH_RE + r"\s*(\d{1,2})(?:st|nd|rd|th)?,?\s*(\d{4})", t)  # March 31, 2026
    if m:
        return _period_end(MONTHS[m.group(1)[:3]], int(m.group(3)), None)
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s*" + _MONTH_RE + r",?\s*(\d{4})", t)  # 31 March 2026
    if m:
        return _period_end(MONTHS[m.group(2)[:3]], int(m.group(3)), None)
    m = re.search(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b", t)  # 31.03.2026
    if m:
        return _period_end(int(m.group(2)), int(m.group(3)), None)
    # "Mar-26" or "Mar'26" only. "March 31" is a day of the month, not the year 2031.
    m = re.search(r"\b" + _MONTH_RE + r"\s*['’\-]\s*(\d{2})\b(?![,\s]*\d{4})", t)
    if m:
        return _period_end(MONTHS[m.group(1)[:3]], _year(m.group(2)), None)
    return None


def period_sort_key(period: str) -> tuple[int, int]:
    m = re.match(r"FY(\d{4})$", period)
    if m:
        return (int(m.group(1)) * 100 + 3, 1)
    m = re.match(r"(\d+)M-(\d{4})-(\d{2})$", period)
    if m:
        return (int(m.group(2)) * 100 + int(m.group(3)), 0)
    return (0, 0)


def is_fiscal_year(period: str) -> bool:
    return bool(re.fullmatch(r"FY\d{4}", period or ""))


def period_label(period: str) -> str:
    m = re.match(r"(\d+)M-(\d{4})-(\d{2})$", period or "")
    if m:
        month = [k for k, v in MONTHS.items() if v == int(m.group(3))][0].title()
        return f"{m.group(1)}M {month} {m.group(2)}"
    return period or "—"


# ---------------------------------------------------------------- dates

def parse_date(text: str) -> date | None:
    t = re.sub(r"\s+", " ", (text or "").lower())
    for pattern, order in (
        (_MONTH_RE + r"\s*(\d{1,2})(?:st|nd|rd|th)?,?\s*(\d{4})", "mdy"),
        (r"(\d{1,2})(?:st|nd|rd|th)?\s*" + _MONTH_RE + r",?\s*(\d{4})", "dmy"),
        (r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b", "dmy_num"),
    ):
        m = re.search(pattern, t)
        if not m:
            continue
        try:
            if order == "mdy":
                return date(int(m.group(3)), MONTHS[m.group(1)[:3]], int(m.group(2)))
            if order == "dmy":
                return date(int(m.group(3)), MONTHS[m.group(2)[:3]], int(m.group(1)))
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    return None


# ---------------------------------------------------------------- formatting

def indian_group(value: Decimal, places: int = 2) -> str:
    q = Decimal(1).scaleb(-places) if places else Decimal(1)
    v = value.quantize(q)
    sign = "-" if v < 0 else ""
    whole, _, frac = f"{abs(v):f}".partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return sign + whole + (f".{frac}" if frac else "")


def format_value(value: Decimal | None, unit: str) -> str:
    if value is None:
        return "—"
    if unit == "inr_cr":
        return f"₹{indian_group(value)} cr"
    if unit == "inr":
        return f"₹{indian_group(value)}"
    if unit in ("shares", "count"):
        return indian_group(value, 0)
    if unit == "pct":
        return f"{value.quantize(Decimal('0.01'))}%"
    if unit == "x":
        return f"{value.quantize(Decimal('0.01'))}x"
    return str(value)
