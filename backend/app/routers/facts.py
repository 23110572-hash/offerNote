from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app import audit
from database.connection import get_db
from app.domain import extraction as ex
from app.domain import fields as fd
from app.domain.numbers import is_fiscal_year, parse_period
from app.llm import LlmUnavailable, default_llm, llm_enabled
from database.models import Document, ExtractedFact, FactMethod, FactStatus, IpoWorkspace, User
from app.routers.common import analysis_out, checker, fact_out, fact_snapshot, maker
from app.routers.workspaces import get_workspace_or_404
from app.security import can_access, get_current_user
from app.services import extract as extract_service
from app.services.analysis import current_groups, run_analysis

router = APIRouter(tags=["extracted data"])


class ManualFactIn(BaseModel):
    field_key: str
    period: str = ""
    value: str = Field(min_length=1, max_length=20000)
    document_id: str | None = None
    page_number: int | None = Field(default=None, ge=1)
    excerpt: str | None = Field(default=None, max_length=1000)
    reason: str = Field(min_length=3, max_length=2000)


class CorrectIn(BaseModel):
    value: str = Field(min_length=1, max_length=20000)
    reason: str = Field(min_length=3, max_length=2000)
    page_number: int | None = Field(default=None, ge=1)


class ReasonIn(BaseModel):
    reason: str = Field(default="", max_length=2000)


def _fact_or_404(db: Session, fact_id: str, user: User) -> ExtractedFact:
    f = db.scalar(select(ExtractedFact).options(selectinload(ExtractedFact.document)).where(ExtractedFact.id == fact_id))
    if f is None or (f.document is not None and not can_access(user, f.document.confidentiality)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Value not found")
    return f


def _period(field_key: str, period: str) -> str:
    f = fd.BY_KEY[field_key]
    if not f.periodic:
        return ""
    p = period.strip().upper() if period.strip().upper().startswith("FY") and is_fiscal_year(period.strip().upper()) else parse_period(period)
    if not p:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Period not recognised; use e.g. FY2026 or 'three months ended June 30, 2026'")
    return p


def _apply_value(fact: ExtractedFact, field_key: str, raw: str) -> None:
    try:
        parsed = extract_service.manual_value(field_key, raw)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc))
    fact.value_num, fact.value_text, fact.value_json = parsed.get("value_num"), parsed.get("value_text"), parsed.get("value_json")


@router.get("/api/fields")
def field_dictionary(_: User = Depends(get_current_user)):
    return {"version": fd.DICTIONARY_VERSION, "categories": fd.CATEGORIES, "fields": [
        {"key": f.key, "label": f.label, "category": f.category, "unit": f.unit, "unit_label": fd.UNIT_LABELS[f.unit],
         "periodic": f.periodic, "mandatory": f.mandatory, "applies_to": f.applies_to, "market_data": f.market_data,
         "help": f.help} for f in fd.FIELDS]}


@router.get("/api/workspaces/{workspace_id}/facts")
def list_facts(workspace_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ws = get_workspace_or_404(db, workspace_id)
    facts, groups = current_groups(db, ws.id)
    from app.domain.calc import Inputs

    return {
        "facts": [fact_out(f, user) for f in facts],
        "groups": [{"field_key": k[0], "period": k[1], "selected_fact_id": g.selected.id if g.selected else None,
                    "conflict": g.conflict, "candidate_ids": [c.id for c in g.candidates]} for k, g in groups.items()],
        "fiscal_years": Inputs(groups).fiscal_years(),
        "llm_enabled": llm_enabled(),
        "llm_groups": [{"key": g.key, "label": g.label} for g in ex.LLM_GROUPS],
    }


@router.post("/api/workspaces/{workspace_id}/extract")
def extract(workspace_id: str, request: Request, user: User = Depends(maker), db: Session = Depends(get_db)):
    ws = get_workspace_or_404(db, workspace_id)
    summary = extract_service.run_deterministic(db, ws, user)
    audit.record(db, action="extraction_run", entity_type="workspace", entity_id=ws.id, workspace_id=ws.id, actor=user,
                 request=request, after={"method": "tables + text rules", "facts_created": summary["facts_created"]})
    result = run_analysis(db, ws, user, request, trigger="extraction")
    db.commit()
    return {"extraction": summary, "analysis": analysis_out(result)}


@router.post("/api/workspaces/{workspace_id}/extract/llm/{group}")
def extract_llm(workspace_id: str, group: str, request: Request, user: User = Depends(maker), db: Session = Depends(get_db)):
    ws = get_workspace_or_404(db, workspace_id)
    if group not in ex.GROUPS_BY_KEY:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown extraction group")
    llm = default_llm()
    if llm is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "AI extraction is not configured (OPENROUTER_API_KEY / OPENROUTER_MODEL)")
    try:
        summary = extract_service.run_llm_group(db, ws, group, llm, user)
    except (LlmUnavailable, RuntimeError, ValueError) as exc:
        db.rollback()
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"AI extraction failed: {exc}")
    audit.record(db, action="extraction_run", entity_type="workspace", entity_id=ws.id, workspace_id=ws.id, actor=user,
                 request=request, after={"method": f"AI ({group})", "facts_created": summary["facts_created"],
                                         "skipped_confidential": summary["skipped_confidential"]})
    result = run_analysis(db, ws, user, request, trigger="extraction")
    db.commit()
    return {"extraction": summary, "analysis": analysis_out(result)}


@router.post("/api/workspaces/{workspace_id}/facts", status_code=status.HTTP_201_CREATED)
def add_fact(workspace_id: str, body: ManualFactIn, request: Request, user: User = Depends(maker), db: Session = Depends(get_db)):
    ws = get_workspace_or_404(db, workspace_id)
    if body.field_key not in fd.BY_KEY:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown field")
    fdef = fd.BY_KEY[body.field_key]
    doc = None
    if body.document_id:
        doc = db.get(Document, body.document_id)
        if doc is None or doc.workspace_id != ws.id or not can_access(user, doc.confidentiality):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Source document not found in this appraisal")
        if body.page_number and doc.page_count and body.page_number > doc.page_count:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"The document has {doc.page_count} pages")
    elif fdef.category != "internal":
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            "Cite the source document and page; only bank-internal inputs may be entered without a source")
    fact = ExtractedFact(workspace_id=ws.id, field_key=fdef.key, period=_period(fdef.key, body.period), unit=fdef.unit,
                         raw_value=body.value.strip()[:2000], document_id=doc.id if doc else None,
                         page_number=body.page_number if doc else None, excerpt=body.excerpt, method=FactMethod.manual,
                         confidence=1.0, status=FactStatus.validated, reason=body.reason, created_by=user.id,
                         basis="restated_consolidated" if fdef.periodic else "na")
    _apply_value(fact, fdef.key, body.value)
    db.add(fact)
    db.flush()
    db.refresh(fact, ["document"])
    audit.record(db, action="fact_entered", entity_type="fact", entity_id=fact.id, workspace_id=ws.id, actor=user,
                 request=request, after=fact_snapshot(fact), reason=body.reason)
    result = run_analysis(db, ws, user, request, trigger="manual entry")
    db.commit()
    return {"fact": fact_out(fact, user), "analysis": analysis_out(result)}


@router.post("/api/facts/{fact_id}/correct")
def correct_fact(fact_id: str, body: CorrectIn, request: Request, user: User = Depends(checker), db: Session = Depends(get_db)):
    old = _fact_or_404(db, fact_id, user)
    if not old.is_current:
        raise HTTPException(status.HTTP_409_CONFLICT, "Only the current version can be corrected")
    ws = db.get(IpoWorkspace, old.workspace_id)
    new = ExtractedFact(
        workspace_id=old.workspace_id, field_key=old.field_key, period=old.period, basis=old.basis, unit=old.unit,
        raw_value=body.value.strip()[:2000], raw_unit=None, document_id=old.document_id,
        page_number=body.page_number or old.page_number, excerpt=old.excerpt, method=FactMethod.manual, confidence=1.0,
        status=FactStatus.validated, version=old.version + 1, supersedes_id=old.id, reason=body.reason, created_by=user.id,
    )
    _apply_value(new, old.field_key, body.value)
    before = fact_snapshot(old)
    old.is_current, old.status = False, FactStatus.superseded  # original row kept unchanged otherwise
    db.add(new)
    db.flush()
    db.refresh(new, ["document"])
    audit.record(db, action="fact_corrected", entity_type="fact", entity_id=new.id, workspace_id=ws.id, actor=user,
                 request=request, before=before, after=fact_snapshot(new), reason=body.reason)
    result = run_analysis(db, ws, user, request, trigger="correction")
    db.commit()
    return {"fact": fact_out(new, user), "analysis": analysis_out(result)}


@router.post("/api/facts/{fact_id}/validate")
def validate_fact(fact_id: str, body: ReasonIn, request: Request, user: User = Depends(checker), db: Session = Depends(get_db)):
    f = _fact_or_404(db, fact_id, user)
    if not f.is_current or f.status not in (FactStatus.extracted, FactStatus.needs_review):
        raise HTTPException(status.HTTP_409_CONFLICT, "Only current automated values can be confirmed")
    if fd.BY_KEY[f.field_key].unit in fd.NUMERIC_UNITS and f.value_num is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This value could not be normalised; correct it instead")
    before = fact_snapshot(f)
    f.status, f.reason = FactStatus.validated, body.reason or "Confirmed against source page"
    ws = db.get(IpoWorkspace, f.workspace_id)
    audit.record(db, action="fact_validated", entity_type="fact", entity_id=f.id, workspace_id=ws.id, actor=user,
                 request=request, before=before, after=fact_snapshot(f), reason=f.reason)
    result = run_analysis(db, ws, user, request, trigger="validation")
    db.commit()
    return {"fact": fact_out(f, user), "analysis": analysis_out(result)}


@router.post("/api/facts/{fact_id}/reject")
def reject_fact(fact_id: str, body: ReasonIn, request: Request, user: User = Depends(checker), db: Session = Depends(get_db)):
    if len(body.reason.strip()) < 3:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "A reason is required")
    f = _fact_or_404(db, fact_id, user)
    if not f.is_current or f.status == FactStatus.rejected:
        raise HTTPException(status.HTTP_409_CONFLICT, "Value is not current")
    before = fact_snapshot(f)
    f.status, f.reason, f.selected = FactStatus.rejected, body.reason, False
    ws = db.get(IpoWorkspace, f.workspace_id)
    audit.record(db, action="fact_rejected", entity_type="fact", entity_id=f.id, workspace_id=ws.id, actor=user,
                 request=request, before=before, after=fact_snapshot(f), reason=body.reason)
    result = run_analysis(db, ws, user, request, trigger="rejection")
    db.commit()
    return {"fact": fact_out(f, user), "analysis": analysis_out(result)}


@router.get("/api/facts/{fact_id}/history")
def fact_history(fact_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    f = _fact_or_404(db, fact_id, user)
    chain = [f]
    cur = f
    while cur.supersedes_id:
        cur = _fact_or_404(db, cur.supersedes_id, user)
        chain.append(cur)
    nxt = f
    while True:
        later = db.scalar(select(ExtractedFact).where(ExtractedFact.supersedes_id == nxt.id))
        if later is None:
            break
        chain.insert(0, later)
        nxt = later
    return [fact_out(x, user) for x in chain]
