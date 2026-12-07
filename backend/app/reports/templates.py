"""Reusable, configurable report templates (one family for every Mainboard and SME IPO)."""

import copy

from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import ReportTemplate

IC_NOTE_SECTIONS = [
    ("executive_summary", "Executive summary"),
    ("company_profile", "Company and industry profile"),
    ("issue_details", "Issue details"),
    ("financial_analysis", "Financial analysis"),
    ("strengths", "Strengths"),
    ("risks", "Key risks"),
    ("valuation", "Valuation"),
    ("anchor_assessment", "Anchor assessment"),
    ("compliance_status", "Investment Policy compliance"),
    ("recommendation", "Recommendation (reviewer to complete)"),
]
WORKING_SHEETS = [
    ("summary", "Summary"),
    ("extracted", "Extracted Data"),
    ("financials", "Financials"),
    ("calculations", "Calculations"),
    ("valuation", "Valuation"),
    ("anchor", "Anchor"),
    ("limits", "Limits & Policy"),
    ("exceptions", "Exceptions"),
    ("sources", "Sources"),
]

DEFAULTS = {
    "ic_note": {
        "title": "Investment Committee Note - IPO Investment",
        "sections": [{"key": k, "title": t, "enabled": True} for k, t in IC_NOTE_SECTIONS],
        "financial_years": 3,
        "disclaimer": "Draft prepared with AI decision support. All facts are cited to source documents; "
                      "calculations are deterministic. The investment decision rests with the Investment Committee.",
    },
    "ipo_working": {
        "title": "IPO Working",
        "sheets": [{"key": k, "title": t, "enabled": True} for k, t in WORKING_SHEETS],
        "financial_years": 4,
    },
}
VALID_KEYS = {"ic_note": {k for k, _ in IC_NOTE_SECTIONS}, "ipo_working": {k for k, _ in WORKING_SHEETS}}


def validate_config(kind: str, config: dict) -> dict:
    base = copy.deepcopy(DEFAULTS[kind])
    list_key = "sections" if kind == "ic_note" else "sheets"
    items = config.get(list_key)
    if not isinstance(items, list) or not items:
        raise ValueError(f"{list_key} must be a non-empty list")
    clean = []
    for it in items:
        if not isinstance(it, dict) or it.get("key") not in VALID_KEYS[kind]:
            raise ValueError(f"Unknown {list_key[:-1]}: {it!r}")
        clean.append({"key": it["key"], "title": str(it.get("title") or it["key"])[:120], "enabled": bool(it.get("enabled", True))})
    base[list_key] = clean
    base["title"] = str(config.get("title") or base["title"])[:200]
    fy = config.get("financial_years", base["financial_years"])
    if not isinstance(fy, int) or not 1 <= fy <= 6:
        raise ValueError("financial_years must be 1-6")
    base["financial_years"] = fy
    if kind == "ic_note":
        base["disclaimer"] = str(config.get("disclaimer") or base["disclaimer"])[:1000]
    return base


def get_active_template(db: Session, kind: str) -> ReportTemplate:
    t = db.scalar(select(ReportTemplate).where(ReportTemplate.kind == kind, ReportTemplate.is_active.is_(True)))
    if t is None:
        t = ReportTemplate(kind=kind, name=f"Standard {DEFAULTS[kind]['title']}", version=1, config=copy.deepcopy(DEFAULTS[kind]))
        db.add(t)
        db.flush()
    return t
