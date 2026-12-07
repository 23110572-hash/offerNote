"""Field extraction with page-level citations.

Three extractors, all producing candidates with a source page, excerpt and confidence:
1. Tables (deterministic): financial statement rows matched to the field dictionary,
   period columns parsed from headers, currency unit taken from the table or page.
2. Text rules (deterministic): issue terms such as face value, price band and dates.
3. LLM (optional, OpenRouter): proposals are accepted only if the quoted text is found
   on the cited page and the number appears in the quote; otherwise they need review.

Nothing is fabricated: when a unit or value cannot be determined the candidate is kept
with no numeric value and marked for review, or not created at all.
"""

import re
from dataclasses import dataclass
from decimal import Decimal

from app.domain import fields as fd
from app.domain import sections as sec
from app.domain.numbers import (
    detect_currency_units,
    is_placeholder,
    parse_date,
    parse_number,
    parse_period,
    to_crore,
)
from database.models import Document, DocumentPage, DocumentType, FactMethod

REVIEW_THRESHOLD = 0.8


@dataclass
class Candidate:
    field_key: str
    raw_value: str
    page: int | None
    excerpt: str
    method: FactMethod
    confidence: float
    period: str = ""
    basis: str = "na"
    unit: str = ""
    value_num: Decimal | None = None
    value_text: str | None = None
    value_json: list | dict | None = None
    raw_unit: str | None = None
    note: str | None = None


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def detect_basis(page_text: str) -> str:
    t = (page_text or "").lower()
    if "restated consolidated" in t:
        return "restated_consolidated"
    if "restated standalone" in t:
        return "restated_standalone"
    has_c, has_s = "consolidated" in t, "standalone" in t
    if has_c and not has_s:
        return "consolidated"
    if has_s and not has_c:
        return "standalone"
    return "unspecified"


# ---------------------------------------------------------------- 1. tables


_BARE_YEAR = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")


def _period_columns(rows: list[list[str]]) -> tuple[dict[int, str], int]:
    """Map value columns to reporting periods.

    - A header that is only a year ("2025") counts as that fiscal year when other columns
      of the same table are fiscal years.
    - When a period appears in more than one column (an issuer compared with a peer, or a
      standalone block next to a consolidated block), only the first column is used.
    """
    best: tuple[dict[int, str], int] = ({}, 0)
    width = max((len(r) for r in rows), default=0)
    for depth in (1, 2, 3):
        if depth >= len(rows):
            break
        found: dict[int, str] = {}
        bare: dict[int, str] = {}
        for c in range(1, width):
            header = " ".join((rows[r][c] if c < len(rows[r]) else "") or "" for r in range(depth))
            p = parse_period(header)
            if p:
                found[c] = p
            else:
                years = _BARE_YEAR.findall(header)
                if len(years) == 1:
                    bare[c] = f"FY{years[0]}"
        if any(p.startswith("FY") for p in found.values()):
            for c, period in bare.items():
                header = " ".join((rows[r][c] if c < len(rows[r]) else "") or "" for r in range(depth)).lower()
                # Only a header that is just a year is a fiscal year ("2025", "Fiscal 2025");
                # "period ended December 2025" is a part-year and must not become FY2025.
                if not re.search(r"[a-z]{3,}", re.sub(r"\b(fiscal|fy|year|financial|ended|for|the|as at|as of)\b", "", header)):
                    found[c] = period
        cols, seen = {}, set()
        for c in sorted(found):
            if found[c] not in seen:
                cols[c] = found[c]
                seen.add(found[c])
        if len(cols) > len(best[0]):
            best = (cols, depth)
    return best


def _row_label(row: list[str]) -> str:
    """First cell with real words; a cell holding only an enumerator such as "c)" is skipped."""
    for c in row:
        t = (c or "").strip()
        if t and re.search(r"[A-Za-z]{3,}", t):
            return t
    return ""


# Component rows used when a statement prints the parts but no total.
LONG_BORROW = re.compile(r"^(long[- ]term|non[- ]current) borrowings?\b")
SHORT_BORROW = re.compile(r"^(short[- ]term|current) borrowings?\b")
SHARE_CAPITAL = re.compile(r"^(equity )?share capital\b")
RESERVES = re.compile(r"^(reserves and surplus|other equity)\b")


def _derived(rows, depth, cols) -> list[tuple[str, str, dict[int, str]]]:
    """(field, description, {col: raw}) for totals the table implies but does not print."""
    labels = [(fd.normalise_label(_row_label(r)), r) for r in rows[depth:]]
    has = {f.key for lbl, _ in labels if (f := fd.match_table_field(lbl))}
    out = []
    for field, parts, desc in (("total_borrowings", (LONG_BORROW, SHORT_BORROW), "long-term + short-term borrowings"),
                               ("net_worth", (SHARE_CAPITAL, RESERVES), "share capital + reserves")):
        if field in has:
            continue
        found = [next((r for lbl, r in labels if p.search(lbl)), None) for p in parts]
        if all(r is not None for r in found):
            out.append((field, desc, {c: " + ".join((r[c] if c < len(r) else "") or "-" for r in found) for c in cols}))
    return out


def _sum_raw(raw: str):
    total, any_value = Decimal(0), False
    for part in raw.split(" + "):
        v = parse_number(part)
        if v is not None:
            total += v
            any_value = True
        elif not re.fullmatch(r"\s*[-–—‐‑−]?\s*", part):
            return None  # an unreadable part: do not guess
    return total if any_value else None


def extract_tables(doc: Document, page: DocumentPage, section: str | None = None) -> list[Candidate]:
    """section: the page's label from the section map (None when no map is available)."""
    if section is None:
        section = sec.statement_kind(page.text or "")
    out: list[Candidate] = []
    if not page.tables:
        return out
    page_units = detect_currency_units(page.text)
    basis = detect_basis(page.text)
    for table in page.tables:
        rows = table.get("rows") or []
        if len(rows) < 2:
            continue
        cols, depth = _period_columns(rows)
        if not cols:
            continue
        table_text = " ".join(" ".join(r) for r in rows[: depth + 1])
        table_units = detect_currency_units(table_text)
        if len(table_units) == 1:
            unit_label, mult, unit_from = table_units[0][0], table_units[0][1], "table"
        elif not table_units and len(page_units) == 1:
            unit_label, mult, unit_from = page_units[0][0], page_units[0][1], "page"
        else:
            unit_label, mult, unit_from = None, None, "ambiguous" if (table_units or page_units) else "missing"
        header = " | ".join(" ".join(rows[r][c] for r in range(depth)) for c in cols)
        # Figures from the restated statements are the primary evidence; the same figures
        # quoted in summaries, ratio tables or the MD&A are supporting evidence.
        base_conf = 0.94 if section in sec.PRIMARY else 0.88
        is_balance_sheet = section == "balance_sheet"

        items = []
        for row in rows[depth:]:
            label = _row_label(row)
            norm = fd.normalise_label(label)
            f = fd.match_table_field(label)
            if f is None and norm == "total" and is_balance_sheet:
                f = fd.BY_KEY["total_assets"]  # a balance sheet's grand total equals total assets
            if f is not None and sec.field_allowed(f.key, section):
                items.append((f, label, {c: (row[c] if c < len(row) else "") for c in cols}, None))
        for key, desc, raws in _derived(rows, depth, cols):
            if section == "balance_sheet":  # parts are summed only on the balance sheet itself
                items.append((fd.BY_KEY[key], desc, raws, desc))

        seen_fields: set[tuple[str, str]] = set()
        for f, label, raws, derived in items:
            for c, period in cols.items():
                raw = raws.get(c) or ""
                value = _sum_raw(raw) if derived else parse_number(raw)
                if value is None or (f.key, period) in seen_fields:
                    continue  # the first matching row in a table wins (later rows repeat sub-totals)
                seen_fields.add((f.key, period))
                cand = Candidate(
                    field_key=f.key, raw_value=raw.strip(), page=page.page_number, method=FactMethod.table,
                    excerpt=_clean(f"{label} | {period} | {raw}  [columns: {header}]")[:500],
                    confidence=base_conf - (0.04 if derived else 0), period=period, basis=basis, unit=f.unit,
                    note=f"Calculated as {derived}" if derived else None,
                )
                if f.unit == "inr_cr":
                    if mult is None:
                        cand.confidence, cand.raw_unit = 0.4, None
                        cand.note = f"Currency unit {unit_from} on this page; value not normalised"
                    else:
                        cand.value_num, cand.raw_unit = value * mult, unit_label
                        if unit_from == "page":
                            cand.confidence -= 0.05
                else:
                    cand.value_num, cand.raw_unit = value, "₹ per share" if f.unit == "inr" else None
                if basis == "unspecified":
                    cand.confidence -= 0.07
                out.append(cand)
    return out


# ---------------------------------------------------------------- 2. text rules

_CUR = r"(?:₹|rs\.?|inr)\s*"
_NUMBER = r"([\d,]+(?:\.\d+)?)"
TEXT_RULES: list[tuple[str, re.Pattern, str]] = [
    ("face_value", re.compile(r"face value of\s*" + _CUR + r"([\d.]+)\s*each", re.I), "number"),
    ("price_band", re.compile(r"price band\s*(?:of|:|is)?\s*" + _CUR + _NUMBER + r"\s*(?:to|-|–)\s*(?:" + _CUR + r")?" + _NUMBER, re.I), "band"),
    ("lot_size", re.compile(r"(?:bids? can be made for )?a minimum (?:bid )?(?:lot )?of\s*" + _NUMBER + r"\s*equity shares", re.I), "number"),
    ("lot_size", re.compile(r"bid lot\s*:?\s*" + _NUMBER + r"\s*equity shares", re.I), "number"),
    ("bid_open_date", re.compile(r"(?:bid\s*/\s*offer|issue|offer)\s*opens?\s*on\s*:?\s*(.{6,40})", re.I), "date"),
    ("bid_close_date", re.compile(r"(?:bid\s*/\s*offer|issue|offer)\s*closes?\s*on\s*:?\s*(.{6,40})", re.I), "date"),
    ("anchor_bid_date", re.compile(r"anchor investor bid(?:ding)?\s*(?:/\s*offer\s*period|date)\s*:?\s*(.{6,40})", re.I), "date"),
    ("fresh_issue_amount", re.compile(
        r"fresh issue of (?:up to )?[\d,]+ equity shares.{0,200}?aggregating (?:up to )?" + _CUR + _NUMBER + r"\s*(million|crores?|lakhs?)", re.I | re.S), "amount"),
    ("anchor_price", re.compile(r"(?:at|anchor investor allocation price of|anchor investor offer price of)\s*(?:a price of\s*)?" + _CUR + _NUMBER + r"\s*per equity share", re.I), "number"),
    ("credit_rating", re.compile(
        r"\b(CRISIL|ICRA|CARE|IND|India Ratings|Acuite|Acuité|Brickwork|Infomerics)\b[\]\s:]*"
        r"(AAA|AA\+|AA-|AA|A\+|A-|A|BBB\+|BBB-|BBB|BB\+|BB-|BB|B\+|B-|B|C|D)\s*[(/;,\s]*\s*"
        r"(Stable|Positive|Negative|Developing|Rating Watch[^)\n]{0,30})", re.I), "rating"),
]
TEXT_RULES += [
    ("shares_both", re.compile(r"outstanding prior to and after the (?:offer|issue)[^0-9]{0,120}?([\d,]{7,})\s*equity shares", re.I | re.S), "shares_both"),
    ("pre_issue_shares", re.compile(r"equity shares outstanding prior to the (?:offer|issue)\s*:?\s*([\d,]{7,})\s*equity shares", re.I), "number"),
    ("post_issue_shares", re.compile(r"equity shares outstanding after the (?:offer|issue)\s*:?\s*([\d,]{7,})\s*equity shares", re.I), "number"),
]
TEXT_RULES += [
    ("market_maker", re.compile(r"([A-Z][A-Za-z&.,()\- ]{3,80}?(?:Limited|Ltd\.?|LLP))\s+(?:will|shall) act as the market maker", re.I), "text"),
    ("market_maker", re.compile(r"the market maker (?:to the (?:offer|issue) )?(?:in this case )?is\s+([A-Z][A-Za-z&.,()\- ]{3,80}?(?:Limited|Ltd\.?|LLP))", re.I), "text"),
]
ILLUSTRATIVE = re.compile(r"for instance|for example|assume|illustrat|hypothetical|e\.g\.", re.I)

TEXT_RULE_DOC_TYPES = {
    DocumentType.rhp, DocumentType.price_band_ad, DocumentType.exchange_issue_info,
    DocumentType.rating_rationale, DocumentType.anchor_allocation, DocumentType.market_snapshot,
}


def extract_text_rules(doc: Document, pages: list[DocumentPage]) -> list[Candidate]:
    if doc.doc_type not in TEXT_RULE_DOC_TYPES:
        return []
    found: dict[str, Candidate] = {}
    for page in pages:
        text = page.text or ""
        for key, pattern, kind in TEXT_RULES:
            if key in found or (key == "price_band" and "price_band_low" in found):
                continue
            # Skip worked examples in the offer procedure ("assume a Price Band of ₹20 to ₹24").
            m = next((x for x in pattern.finditer(text) if not ILLUSTRATIVE.search(text[max(0, x.start() - 250): x.start()])), None)
            if not m:
                continue
            excerpt = _clean(text[max(0, m.start() - 80) : m.end() + 80])[:500]
            if kind == "shares_both":  # "outstanding prior to and after the Offer ... 57,282,100 Equity Shares"
                v = parse_number(m.group(1))
                if v is not None:
                    for k in ("pre_issue_shares", "post_issue_shares"):
                        found.setdefault(k, Candidate(k, m.group(1), page.page_number, excerpt, FactMethod.text_rule, 0.86,
                                                      unit="shares", value_num=v))
                continue
            base = dict(page=page.page_number, excerpt=excerpt, method=FactMethod.text_rule, confidence=0.78)
            if kind == "band":
                lo, hi = parse_number(m.group(1)), parse_number(m.group(2))
                if lo is None or hi is None or lo > hi:
                    continue
                found["price_band_low"] = Candidate("price_band_low", m.group(1), unit="inr", value_num=lo, raw_unit="₹", **base)
                found["price_band_high"] = Candidate("price_band_high", m.group(2), unit="inr", value_num=hi, raw_unit="₹", **base)
            elif kind == "number":
                v = parse_number(m.group(1))
                if v is None:
                    continue
                found[key] = Candidate(key, m.group(1), unit=fd.BY_KEY[key].unit, value_num=v, **base)
            elif kind == "amount":
                v = parse_number(m.group(1))
                cr = to_crore(v, m.group(2).rstrip("s")) if v is not None else None
                if cr is None:
                    continue
                found[key] = Candidate(key, f"{m.group(1)} {m.group(2)}", unit="inr_cr", value_num=cr,
                                       raw_unit=f"₹ {m.group(2).lower()}", **base)
            elif kind == "text":
                name = re.sub(r"^(?:and|the|our|of)\s+", "", _clean(m.group(1)), flags=re.I)
                found[key] = Candidate(key, name, unit="text", value_text=name, **base)
            elif kind == "date":
                if is_placeholder(m.group(1)):
                    continue
                d = parse_date(m.group(1))
                if d is None:
                    continue
                found[key] = Candidate(key, _clean(m.group(1)), unit="date", value_text=d.isoformat(), **base)
            elif kind == "rating":
                agency, grade, outlook = m.group(1), m.group(2).upper(), m.group(3).strip().title()
                found[key] = Candidate(key, _clean(m.group(0)), unit="text",
                                       value_text=f"{agency.upper()} {grade}/{outlook}", **base)
    return list(found.values())


# ---------------------------------------------------------------- anchor allocation


def extract_anchor(doc: Document, pages: list[DocumentPage]) -> list[Candidate]:
    if doc.doc_type != DocumentType.anchor_allocation:
        return []
    out: list[Candidate] = []
    allocations: list[dict] = []
    first_page = None
    total_row: tuple[str, Decimal, int] | None = None
    for page in pages:
        for table in page.tables or []:
            rows = table.get("rows") or []
            header_idx = name_col = shares_col = None
            for i, row in enumerate(rows[:5]):
                low = [(c or "").lower() for c in row]
                n = next((j for j, c in enumerate(low) if "name" in c or "anchor investor" in c), None)
                s = next((j for j, c in enumerate(low) if "share" in c and ("no" in c or "allot" in c or "alloc" in c or "number" in c)), None)
                if n is not None and s is not None and n != s:
                    header_idx, name_col, shares_col = i, n, s
                    break
            if header_idx is None:
                continue
            for row in rows[header_idx + 1 :]:
                if max(name_col, shares_col) >= len(row):
                    continue
                name, shares = (row[name_col] or "").strip(), parse_number(row[shares_col])
                if not name or shares is None:
                    continue
                if re.match(r"^(grand )?total\b", name.lower()):
                    total_row = (row[shares_col], shares, page.page_number)
                    continue
                allocations.append({"investor": _clean(name), "shares": str(shares), "page": page.page_number})
                first_page = first_page or page.page_number
    if allocations:
        total = sum(Decimal(a["shares"]) for a in allocations)
        conf = 0.9
        note = None
        if total_row and total_row[1] != total:
            conf, note = 0.5, f"Sum of rows {total} differs from stated total {total_row[1]}"
        out.append(Candidate("anchor_allocations", f"{len(allocations)} rows", first_page, f"{len(allocations)} anchor allocation rows",
                             FactMethod.table, conf, unit="json", value_json=allocations, note=note))
        out.append(Candidate("anchor_shares", total_row[0] if total_row else str(total), total_row[2] if total_row else first_page,
                             "Total shares allocated to anchor investors", FactMethod.table, conf, unit="shares",
                             value_num=total_row[1] if total_row else total, note=note))
        out.append(Candidate("anchor_investor_count", str(len({a["investor"] for a in allocations})), first_page,
                             "Distinct anchor investors in the allocation list", FactMethod.table, conf, unit="count",
                             value_num=Decimal(len({a["investor"] for a in allocations}))))
    return out


# ---------------------------------------------------------------- 3. LLM


@dataclass(frozen=True)
class LlmGroup:
    key: str
    label: str
    keywords: tuple[str, ...]
    fields: tuple[str, ...]
    doc_types: tuple[DocumentType, ...] = (DocumentType.rhp,)
    max_pages: int = 8
    cover_pages: int = 0  # the first N pages are always sent (cover pages hold the offer terms)
    guidance: str = ""


LLM_GROUPS = [
    LlmGroup("issue_terms", "Issue terms", ("price band", "bid lot", "face value", "fresh issue", "offer for sale",
             "bid/offer opens", "anchor investor bidding", "book running lead", "registrar to the offer",
             "market maker", "listed on"),
             ("face_value", "price_band_low", "price_band_high", "lot_size", "fresh_issue_amount", "ofs_shares",
              "total_issue_size", "bid_open_date", "bid_close_date", "anchor_bid_date", "listing_exchanges", "brlms",
              "registrar", "market_maker"),
             (DocumentType.rhp, DocumentType.price_band_ad, DocumentType.exchange_issue_info), max_pages=9, cover_pages=4,
             guidance="Values printed as [●] are not yet fixed: omit them. For a pure offer for sale, omit fresh_issue_amount. "
                      "List every book running lead manager. Omit market_maker unless the document names one."),
    LlmGroup("capital_structure", "Capital structure", ("capital structure", "pre-offer", "post-offer", "outstanding prior to",
             "shareholding pattern", "promoter and promoter group", "qualified institutional buyers", "retail individual",
             "net offer"),
             ("pre_issue_shares", "post_issue_shares", "promoter_holding_pre_pct", "promoter_holding_post_pct",
              "qib_portion_pct", "nii_portion_pct", "retail_portion_pct"), max_pages=9, cover_pages=4,
             guidance="Promoter holding means promoters AND promoter group together; if the document lists them "
                      "separately, add them and quote both lines. When the offer is entirely an offer for sale, "
                      "post-issue shares equal pre-issue shares. Portions are the percentages of the net offer."),
    LlmGroup("business", "Business profile", ("our business", "overview", "industry overview", "our promoters",
             "our strengths", "competitive strengths"),
             ("issuer_name", "industry", "business_description", "promoters", "strengths")),
    LlmGroup("risks_objects", "Risks & objects", ("risk factors", "internal risk", "objects of the offer",
             "net proceeds", "utilisation"), ("key_risks", "objects_of_issue"), max_pages=10,
             guidance="Return key_risks as one list of the ten most material risks, each a short sentence taken from "
                      "a risk factor heading."),
    LlmGroup("valuation", "Valuation & peers", ("basis for offer price", "comparison with listed industry peers",
             "peer", "p/e", "price/earnings"), ("peers", "peer_average_pe", "industry_pe")),
    LlmGroup("rating", "Credit rating", ("rating", "outlook", "rationale"), ("credit_rating",),
             (DocumentType.rating_rationale, DocumentType.rhp), max_pages=4,
             guidance="Return the agency, the long-term rating and the outlook, for example 'CRISIL BBB+/Stable'."),
    LlmGroup("market", "Subscription data", ("subscription", "times", "bid details", "category"),
             ("subscription_total_x", "subscription_qib_x", "subscription_nii_x", "subscription_retail_x"),
             (DocumentType.market_snapshot, DocumentType.exchange_issue_info), max_pages=4),
]
GROUPS_BY_KEY = {g.key: g for g in LLM_GROUPS}
MAX_PROMPT_CHARS = 60_000

# Financial fields filled by the AI only where the table readers found nothing.
GAP_FIELDS = tuple(f.key for f in fd.FIELDS if f.periodic and f.mandatory != "optional")
GAP_GROUP = LlmGroup("financial_gaps", "Financial statements", ("restated", "statement of profit", "assets and liabilities",
                     "cash flow", "summary of"), GAP_FIELDS, max_pages=8,
                     guidance="Use the restated financial statements. Give one fact per field and fiscal year, with the "
                              "fiscal year in 'period' (for example 'March 31, 2025'). Do not compute values that are not printed.")


def select_pages(group: LlmGroup, pages: list[DocumentPage]) -> list[DocumentPage]:
    by_number = sorted(pages, key=lambda p: p.page_number)
    cover = [p for p in by_number[: group.cover_pages] if (p.text or "").strip()]
    scored = []
    for p in pages:
        if p in cover:
            continue
        t = (p.text or "").lower()
        score = sum(t.count(k) for k in group.keywords)
        if group is GAP_GROUP and sec.statement_kind(p.text or ""):
            score += 50  # the restated statements themselves come first
        if score:
            scored.append((score, -p.page_number, p))
    scored.sort(reverse=True)
    chosen, size = list(cover), sum(len(p.text or "") for p in cover)
    for _, _, p in scored[: max(0, group.max_pages - len(cover))]:
        if size + len(p.text) > MAX_PROMPT_CHARS:
            break
        chosen.append(p)
        size += len(p.text)
    return sorted(chosen, key=lambda p: p.page_number)


def _field_spec(key: str) -> str:
    f = fd.BY_KEY[key]
    unit_hint = {
        "inr_cr": "currency amount; give the number exactly as printed and unit_stated as printed (million/lakh/crore)",
        "inr": "rupees per share", "shares": "number of equity shares", "pct": "percentage number",
        "x": "times", "count": "count", "text": "short text", "date": "date as printed",
        "json": "list; " + (f.help or "list of short strings"),
    }[f.unit]
    return f"- {key}: {f.label} ({unit_hint}){' [one value per fiscal period]' if f.periodic else ''}"


def build_prompt(group: LlmGroup, pages: list[DocumentPage], doc: Document, fields: tuple[str, ...] | None = None,
                 extra: str = "") -> tuple[str, str]:
    keys = fields or group.fields
    system = (
        "Extract the requested fields from the offer document pages. For every value return the page number "
        "it was found on and a short verbatim quote (max 200 characters) copied exactly from that page that "
        "contains the value. Copy numbers exactly as printed (keep commas and brackets). "
        + (group.guidance + " " if group.guidance else "") + extra +
        '\nReturn {"facts": [{"field": str, "period": str|null, "value": str|number|array, '
        '"unit_stated": str|null, "page": int, "quote": str}]}.\nFields:\n' + "\n".join(_field_spec(k) for k in keys)
    )
    body = "\n\n".join(f'<page number="{p.page_number}">\n{p.text}\n</page>' for p in pages)
    user = f"Document: {doc.file_name} ({doc.doc_type.value}). Pages follow.\n\n{body}"
    return system, user


def _norm_quote(s: str) -> str:
    return re.sub(r"[\s\u00a0]+", " ", (s or "")).strip().lower()


def _merge_list_items(items: list[dict], fields) -> list[dict]:
    """Models sometimes return one fact per list item; join those into a single list fact."""
    out, lists = [], {}
    for it in items:
        key = it.get("field") if isinstance(it, dict) else None
        if key in fields and fd.BY_KEY[key].unit == "json" and not isinstance(it.get("value"), list):
            if it.get("value") in (None, ""):
                continue
            acc = lists.setdefault(key, {**it, "value": [], "quotes": []})
            acc["value"].append(it["value"])
            acc["quotes"].append(str(it.get("quote") or ""))
        else:
            out.append(it)
    return out + list(lists.values())


def verify_llm_facts(group: LlmGroup, response: dict, pages: list[DocumentPage]) -> list[Candidate]:
    by_page = {p.page_number: p for p in pages}
    all_text = _norm_quote(" ".join(p.text or "" for p in pages))
    out = []
    for item in _merge_list_items((response.get("facts") or [])[:200], group.fields):
        if not isinstance(item, dict):
            continue
        key = item.get("field")
        if key not in group.fields:
            continue
        f = fd.BY_KEY[key]
        page = by_page.get(item.get("page")) if isinstance(item.get("page"), int) else None
        quote = str(item.get("quote") or "")[:300]
        value = item.get("value")
        if page is None or value in (None, "", []) or is_placeholder(str(value)):
            continue
        if item.get("quotes"):  # merged list: accept when most item quotes are found in the pages sent
            found = sum(1 for q in item["quotes"] if q and _norm_quote(q[:80]) in all_text)
            quote_ok = found >= max(1, len(item["quotes"]) // 2)
            quote = item["quotes"][0]
        else:
            quote_ok = bool(quote) and _norm_quote(quote[:120]) in _norm_quote(page.text)
        period = parse_period(str(item.get("period") or "")) if f.periodic else ""
        if f.periodic and not period:
            continue
        cand = Candidate(key, str(value)[:500], page.page_number, quote or "(no quote)", FactMethod.llm,
                         0.85 if quote_ok else 0.5, period=period or "", unit=f.unit,
                         basis=detect_basis(page.text) if f.periodic else "na")
        if not quote_ok:
            cand.note = "Quoted text was not found on the cited page"
        if f.unit in fd.NUMERIC_UNITS:
            raw = str(value)
            num = parse_number(raw)
            if num is None:
                continue
            digits = re.sub(r"[^\d]", "", raw)
            if quote_ok and digits and digits not in re.sub(r"[^\d]", "", quote):
                cand.confidence, cand.note = 0.5, "Value does not appear in the quoted text"
            if f.unit == "inr_cr":
                unit_word = str(item.get("unit_stated") or "").lower()
                word = next((w for w in ("million", "lakh", "crore", "billion") if w in unit_word), None)
                if word is None:
                    page_units = detect_currency_units(page.text)
                    if len(page_units) == 1:  # unit printed once on the cited page
                        word = page_units[0][0].split()[-1]
                if word is None:
                    cand.confidence, cand.note = 0.4, "Currency unit not stated; value not normalised"
                else:
                    cand.value_num, cand.raw_unit = to_crore(num, word), f"₹ {word}"
            else:
                cand.value_num = num
        elif f.unit == "date":
            d = parse_date(str(value))
            if d is None:
                continue
            cand.value_text = d.isoformat()
        elif f.unit == "json":
            if not isinstance(value, list):
                continue
            cand.value_json = value[:50]
            cand.raw_value = f"{len(cand.value_json)} items"
        else:
            cand.value_text = (", ".join(map(str, value)) if isinstance(value, list) else str(value))[:2000]
        out.append(cand)
    return out


def missing_periodic(cands: list[Candidate], years: list[str]) -> tuple[str, ...]:
    """Mandatory financial fields with no usable value for one of the given fiscal years."""
    have = {(c.field_key, c.period) for c in cands if c.value_num is not None}
    return tuple(k for k in GAP_FIELDS if any((k, y) not in have for y in years))


def fiscal_years_in(cands: list[Candidate], n: int = 3) -> list[str]:
    years = sorted({c.period for c in cands if re.fullmatch(r"FY\d{4}", c.period or "")
                    and c.field_key in ("revenue_from_operations", "pat")})
    return years[-n:]
