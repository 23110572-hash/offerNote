"""Extraction runs.

Re-running extraction never discards reviewer work: validated, manual and rejected
facts are kept, earlier automated candidates are marked superseded (not deleted),
and a candidate identical to one a reviewer rejected is not recreated.
"""

from collections import defaultdict
from decimal import Decimal

from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.domain import extraction as ex
from app.domain.sections import section_map
from app.domain.fields import BY_KEY
from app.llm import LlmFn
from database.models import (
    CONFIDENTIALITY_RANK,
    Confidentiality,
    Document,
    DocumentPage,
    DocumentStatus,
    ExtractedFact,
    FactMethod,
    FactStatus,
    IpoWorkspace,
    JobStatus,
    ProcessingJob,
    User,
    new_id,
)
from app.domain.reconcile import EXCLUDED_SOURCES

AUTO_STATUSES = (FactStatus.extracted, FactStatus.needs_review)


def _signature(field_key, period, document_id, page, raw) -> tuple:
    return (field_key, period or "", document_id, page, (raw or "").strip())


def _reviewed_signatures(db: Session, ws_id: str) -> set[tuple]:
    rows = db.scalars(select(ExtractedFact).where(
        ExtractedFact.workspace_id == ws_id, ExtractedFact.status.in_([FactStatus.rejected, FactStatus.validated])))
    return {_signature(f.field_key, f.period, f.document_id, f.page_number, f.raw_value) for f in rows}


def _to_fact(c: ex.Candidate, ws_id: str, doc: Document, run_id: str, user: User | None) -> ExtractedFact:
    status = FactStatus.extracted if c.confidence >= ex.REVIEW_THRESHOLD and (
        c.value_num is not None or c.value_text or c.value_json) else FactStatus.needs_review
    return ExtractedFact(
        workspace_id=ws_id, field_key=c.field_key, period=c.period, basis=c.basis, value_num=c.value_num,
        value_text=c.value_text, value_json=c.value_json, unit=c.unit or BY_KEY[c.field_key].unit,
        raw_value=c.raw_value, raw_unit=c.raw_unit, document_id=doc.id, page_number=c.page,
        excerpt=(c.excerpt + (f"  [note: {c.note}]" if c.note else ""))[:1500], method=c.method,
        confidence=round(max(0.0, min(1.0, c.confidence)), 3), status=status, extraction_run=run_id,
        created_by=user.id if user else None,
    )


def _dedupe(cands: list[ex.Candidate]) -> list[ex.Candidate]:
    """Keep the first occurrence of an identical value; list the other pages in the note."""
    seen: dict[tuple, ex.Candidate] = {}
    also: dict[tuple, list[int]] = defaultdict(list)
    for c in cands:
        key = (c.field_key, c.period, c.basis, str(c.value_num) if c.value_num is not None else c.value_text or c.raw_value)
        if key in seen:
            if c.page and c.page != seen[key].page and c.page not in also[key]:
                also[key].append(c.page)
            continue
        seen[key] = c
    for key, pages in also.items():
        c = seen[key]
        extra = "Also on p." + ", ".join(str(p) for p in pages[:15])
        c.note = f"{c.note}; {extra}" if c.note else extra
    return list(seen.values())


def parsed_documents(db: Session, ws_id: str) -> list[Document]:
    """Documents whose pages are all read: parsed, or still in OCR/AI enrichment after parsing finished."""
    parse_done = select(ProcessingJob.id).where(
        ProcessingJob.document_id == Document.id, ProcessingJob.job_type == "parse",
        ProcessingJob.status == JobStatus.completed).exists()
    return list(db.scalars(select(Document).where(
        Document.workspace_id == ws_id,
        or_(Document.status == DocumentStatus.parsed, and_(Document.status == DocumentStatus.processing, parse_done)),
    ).order_by(Document.ingested_at)))


def run_deterministic(db: Session, ws: IpoWorkspace, user: User | None) -> dict:
    run_id = new_id()
    reviewed = _reviewed_signatures(db, ws.id)
    # supersede earlier automated (deterministic) candidates that nobody reviewed
    db.execute(update(ExtractedFact).where(
        ExtractedFact.workspace_id == ws.id, ExtractedFact.is_current.is_(True),
        ExtractedFact.status.in_(AUTO_STATUSES), ExtractedFact.method.in_([FactMethod.table, FactMethod.text_rule])
    ).values(is_current=False, status=FactStatus.superseded).execution_options(synchronize_session=False))

    counts: dict[str, int] = defaultdict(int)
    for doc in parsed_documents(db, ws.id):
        if doc.doc_type in EXCLUDED_SOURCES:
            continue  # previous notes / templates are format references only, not evidence
        pages = list(db.scalars(select(DocumentPage).where(DocumentPage.document_id == doc.id).order_by(DocumentPage.page_number)))
        cands: list[ex.Candidate] = []
        sections = section_map(pages)
        for p in pages:
            cands.extend(ex.extract_tables(doc, p, sections.get(p.page_number)))
        cands.extend(ex.extract_text_rules(doc, pages))
        cands.extend(ex.extract_anchor(doc, pages))
        for c in _dedupe(cands):
            if _signature(c.field_key, c.period, doc.id, c.page, c.raw_value) in reviewed:
                continue
            db.add(_to_fact(c, ws.id, doc, run_id, user))
            counts[c.field_key] += 1

    # issuer name from workspace setup, if nobody entered or extracted one yet
    has_issuer = db.scalar(select(ExtractedFact.id).where(
        ExtractedFact.workspace_id == ws.id, ExtractedFact.field_key == "issuer_name", ExtractedFact.is_current.is_(True)))
    if not has_issuer:
        db.add(ExtractedFact(workspace_id=ws.id, field_key="issuer_name", unit="text", value_text=ws.issuer_name,
                             raw_value=ws.issuer_name, method=FactMethod.manual, confidence=1.0, status=FactStatus.validated,
                             reason="Entered when the appraisal workspace was created", created_by=user.id if user else None))
        counts["issuer_name"] += 1
    db.flush()
    return {"run_id": run_id, "facts_created": sum(counts.values()), "by_field": dict(counts)}


def llm_allowed(doc: Document) -> bool:
    limit = Confidentiality(get_settings().external_processing_max_level)
    return CONFIDENTIALITY_RANK[doc.confidentiality] <= CONFIDENTIALITY_RANK[limit]


def run_llm_group(db: Session, ws: IpoWorkspace, group_key: str, llm: LlmFn, user: User | None) -> dict:
    group = ex.GROUPS_BY_KEY[group_key]
    run_id = new_id()
    reviewed = _reviewed_signatures(db, ws.id)
    db.execute(update(ExtractedFact).where(
        ExtractedFact.workspace_id == ws.id, ExtractedFact.is_current.is_(True), ExtractedFact.status.in_(AUTO_STATUSES),
        ExtractedFact.method == FactMethod.llm, ExtractedFact.field_key.in_(group.fields),
    ).values(is_current=False, status=FactStatus.superseded).execution_options(synchronize_session=False))

    created, skipped_docs = 0, []
    for doc in parsed_documents(db, ws.id):
        if doc.doc_type not in group.doc_types:
            continue
        if not llm_allowed(doc):
            skipped_docs.append(doc.file_name)
            continue
        pages = list(db.scalars(select(DocumentPage).where(DocumentPage.document_id == doc.id)))
        chosen = ex.select_pages(group, pages)
        if not chosen:
            continue
        system, user_msg = ex.build_prompt(group, chosen, doc)
        response = llm(system, user_msg)
        for c in ex.verify_llm_facts(group, response, chosen):
            if _signature(c.field_key, c.period, doc.id, c.page, c.raw_value) in reviewed:
                continue
            db.add(_to_fact(c, ws.id, doc, run_id, user))
            created += 1
    db.flush()
    return {"group": group_key, "facts_created": created, "skipped_confidential": skipped_docs}


def manual_value(field_key: str, raw: str):
    """Interpret a reviewer-entered value in the field's normalised unit."""
    from app.domain.numbers import parse_date, parse_number

    f = BY_KEY[field_key]
    raw = (raw or "").strip()
    if f.unit in ("inr_cr", "inr", "shares", "pct", "x", "count"):
        v = parse_number(raw)
        if v is None:
            raise ValueError(f"{f.label}: enter a number in {f.unit.replace('inr_cr', '₹ crore')}")
        if f.unit in ("shares", "count") and v != v.to_integral_value():
            raise ValueError(f"{f.label} must be a whole number")
        return {"value_num": v}
    if f.unit == "date":
        d = parse_date(raw)
        if d is None:
            from datetime import date as _d
            try:
                d = _d.fromisoformat(raw)
            except ValueError:
                raise ValueError(f"{f.label}: enter a date (YYYY-MM-DD)")
        return {"value_text": d.isoformat()}
    if f.unit == "json":
        import json

        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            data = [line.strip(" -•\t") for line in raw.splitlines() if line.strip()]
        if not isinstance(data, list) or not data:
            raise ValueError(f"{f.label}: enter a JSON list or one item per line")
        return {"value_json": data[:100]}
    if not raw:
        raise ValueError(f"{f.label}: value is required")
    return {"value_text": raw[:4000]}


__all__ = ["run_deterministic", "run_llm_group", "manual_value", "llm_allowed", "Decimal"]
