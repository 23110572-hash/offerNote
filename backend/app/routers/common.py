"""Shared helpers for the appraisal routers."""

from dataclasses import asdict

from app.domain import fields as fd
from app.domain.numbers import format_value, period_label
from database.models import ExtractedFact, Role, User
from app.reports.context import display_fact, json_items
from app.security import can_access, require_roles
from app.services.analysis import AnalysisResult

maker = require_roles(Role.analyst, Role.reviewer)
checker = require_roles(Role.reviewer)


def fact_out(f: ExtractedFact, user: User) -> dict:
    fdef = fd.BY_KEY.get(f.field_key)
    masked = f.document is not None and not can_access(user, f.document.confidentiality)
    unit = fdef.unit if fdef else f.unit
    if masked:
        value = None
    elif unit in fd.NUMERIC_UNITS:
        value = None if f.value_num is None else str(f.value_num)
    elif unit == "json":
        value = f.value_json
    else:
        value = f.value_text
    return {
        "id": f.id, "field_key": f.field_key, "label": fdef.label if fdef else f.field_key,
        "category": fdef.category if fdef else "", "period": f.period, "period_label": period_label(f.period) if f.period else "",
        "basis": f.basis, "unit": unit, "unit_label": fd.UNIT_LABELS.get(unit, unit), "value": value,
        "display": "Restricted" if masked else display_fact(f), "items": [] if masked else json_items(f),
        "raw_value": None if masked else f.raw_value, "raw_unit": f.raw_unit,
        "document_id": f.document_id, "document_name": f.document.file_name if f.document else None,
        "doc_type": f.document.doc_type.value if f.document else None, "page_number": f.page_number,
        "excerpt": None if masked else f.excerpt, "method": f.method.value, "confidence": f.confidence,
        "status": f.status.value, "version": f.version, "supersedes_id": f.supersedes_id, "is_current": f.is_current,
        "selected": f.selected, "reason": f.reason, "created_at": f.created_at, "created_by": f.created_by, "masked": masked,
    }


def fact_snapshot(f: ExtractedFact) -> dict:
    unit = fd.BY_KEY[f.field_key].unit
    value = format_value(f.value_num, unit) if unit in fd.NUMERIC_UNITS else (
        f"{len(f.value_json or [])} items" if unit == "json" else f.value_text)
    return {"field": f.field_key, "period": f.period, "value": value, "raw_value": f.raw_value,
            "source_file": f.document.file_name if f.document else "Analyst input", "page": f.page_number,
            "version": f.version, "status": f.status.value}


def analysis_out(r: AnalysisResult) -> dict:
    return asdict(r)
