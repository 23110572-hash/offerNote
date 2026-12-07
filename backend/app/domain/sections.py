"""Section map: labels every page of an offer document with the RHP section it belongs to.

Two kinds of label:
- Statement pages (balance sheet, profit and loss, cash flow) are recognised page by page,
  because every statement page repeats its title. The label never carries over.
- Every other page gets the last section heading seen, so a chapter keeps its label until
  the next heading.
The map decides which pages each reader looks at and which fields a page may supply.
"""

import re

STATEMENTS: list[tuple[str, re.Pattern]] = [
    ("cash_flow", re.compile(r"statement of cash ?flows?|cash ?flow statement", re.I)),
    ("profit_loss", re.compile(r"statement of profit (and|&) loss|profit (and|&) loss (account|statement)", re.I)),
    ("balance_sheet", re.compile(r"statement of assets (and|&) liabilities|^(restated )?(consolidated |standalone )?balance sheet", re.I)),
]
SECTIONS: list[tuple[str, re.Pattern]] = [
    ("ratios", re.compile(r"accounting (and|&) other ratios|accounting ratios|other financial information|capitali[sz]ation statement", re.I)),
    ("summary_financials", re.compile(r"summary (of )?(restated )?(consolidated |standalone )?financial (information|statements)|summary financial", re.I)),
    ("mdna", re.compile(r"management.?s discussion and analysis", re.I)),
    ("financial_info", re.compile(r"^(section [ivx]+\W+)?financial (information|statements)$|^restated financial (information|statements)$", re.I)),
    ("offer", re.compile(r"^the (offer|issue)$|summary of the (offer|issue)|offer document summary|^(offer|issue) structure", re.I)),
    ("capital_structure", re.compile(r"^capital structure$", re.I)),
    ("objects", re.compile(r"^objects? of the (offer|issue)$", re.I)),
    ("basis_of_price", re.compile(r"^basis (for|of) (the )?(offer|issue) price$", re.I)),
    ("risk_factors", re.compile(r"^(section [ivx]+\W+)?risk factors$", re.I)),
    ("industry", re.compile(r"^industry overview$", re.I)),
    ("business", re.compile(r"^(section [ivx]+\W+)?our business$|^business overview$", re.I)),
    ("promoters", re.compile(r"^our promoters?( and promoter group)?$", re.I)),
    ("management", re.compile(r"^our management$", re.I)),
    ("legal", re.compile(r"^outstanding litigation|^government (and other )?approvals|^other regulatory and statutory", re.I)),
    ("procedure", re.compile(r"^(offer|issue) procedure$|^terms of the (offer|issue)$", re.I)),
    ("articles", re.compile(r"articles of association", re.I)),
    ("definitions", re.compile(r"^definitions and abbreviations$|^definitions$", re.I)),
]
COVER_PAGES = 5
HEADING_LINES = 14
MAX_HEADING_CHARS = 110

# Sections whose tables may supply financial figures, and statement pages limited to their own fields.
FINANCIAL_SECTIONS = {"profit_loss", "balance_sheet", "cash_flow", "summary_financials", "ratios", "mdna",
                      "financial_info", "basis_of_price"}
STATEMENT_FIELDS = {
    "cash_flow": {"cash_flow_operations"},
    "profit_loss": {"revenue_from_operations", "other_income", "total_income", "ebitda", "depreciation", "finance_costs",
                    "profit_before_tax", "pat", "eps_basic", "eps_diluted"},
    "balance_sheet": {"total_assets", "total_liabilities", "net_worth", "total_borrowings", "cash_and_equivalents",
                      "current_assets", "current_liabilities"},
}
PRIMARY = set(STATEMENT_FIELDS)


def _heading_lines(text: str) -> list[str]:
    lines = [re.sub(r"\s+", " ", ln).strip(" .:-–") for ln in (text or "").splitlines()]
    return [ln for ln in lines if ln and not re.fullmatch(r"[\d\s]+", ln) and len(ln) <= MAX_HEADING_CHARS][:HEADING_LINES]


def statement_kind(text: str) -> str | None:
    lines = _heading_lines(text)
    for kind, pattern in STATEMENTS:
        if any(pattern.search(ln) for ln in lines):
            return kind
    return None


def heading_section(text: str) -> str | None:
    lines = _heading_lines(text)
    for section, pattern in SECTIONS:
        if any(pattern.search(ln) for ln in lines):
            return section
    return None


def section_map(pages) -> dict[int, str]:
    """{page_number: section} for every page; pages are objects with page_number and text."""
    out: dict[int, str] = {}
    current = "front"
    for p in sorted(pages, key=lambda x: x.page_number):
        text = p.text or ""
        kind = statement_kind(text)
        found = heading_section(text)
        if found:
            current = found
        elif p.page_number <= COVER_PAGES:
            current = "cover"
        out[p.page_number] = kind or current
    return out


def field_allowed(field_key: str, section: str | None) -> bool:
    """Financial values come only from financial sections; statement pages give only their own fields."""
    if section is None:
        return True
    if section in STATEMENT_FIELDS:
        return field_key in STATEMENT_FIELDS[section]
    return section in FINANCIAL_SECTIONS
