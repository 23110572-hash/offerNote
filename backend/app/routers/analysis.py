from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from database.connection import get_db, utcnow
from app.domain.numbers import period_label
from app.domain.policy import overall_conclusion
from database.models import (
    CalculatedMetric,
    ComplianceReview,
    ComplianceTest,
    ExceptionItem,
    ExtractedFact,
    FactStatus,
    GeneratedReport,
    IcNote,
    InvestmentPolicy,
    IpoWorkspace,
    User,
)
from app.routers.common import analysis_out, checker, fact_snapshot
from app.routers.workspaces import get_workspace_or_404
from app.security import can_access, get_current_user
from app.services.analysis import active_policy, run_analysis

router = APIRouter(tags=["analysis"])


class NoteIn(BaseModel):
    note: str = Field(min_length=2, max_length=4000)


class ResolveIn(BaseModel):
    action: str = Field(pattern="^(select_value|accept)$")
    fact_id: str | None = None
    rationale: str = Field(min_length=3, max_length=4000)


def metric_out(m: CalculatedMetric) -> dict:
    return {"id": m.id, "key": m.metric_key, "label": m.label, "category": m.category, "period": m.period,
            "period_label": period_label(m.period) if m.period else "", "value": None if m.value is None else str(m.value),
            "unit": m.unit, "status": m.status, "formula": m.formula, "inputs": m.inputs, "message": m.message,
            "computed_at": m.computed_at}


@router.post("/api/workspaces/{workspace_id}/analysis/run")
def run(workspace_id: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ws = get_workspace_or_404(db, workspace_id)
    result = run_analysis(db, ws, user, request, trigger="manual")
    db.commit()
    return analysis_out(result)


@router.get("/api/workspaces/{workspace_id}/overview")
def overview(workspace_id: str, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ws = get_workspace_or_404(db, workspace_id)
    facts = db.scalars(select(ExtractedFact).where(ExtractedFact.workspace_id == ws.id, ExtractedFact.is_current.is_(True))).all()
    exc = db.scalars(select(ExceptionItem).where(ExceptionItem.workspace_id == ws.id, ExceptionItem.status == "open")).all()
    tests = db.scalars(select(ComplianceTest).where(ComplianceTest.workspace_id == ws.id)).all()
    policy = active_policy(db)
    conclusion, text = overall_conclusion(tests, ws.policy_id is not None and policy is not None and ws.policy_id == policy.id)
    note = db.scalar(select(IcNote).where(IcNote.workspace_id == ws.id).order_by(IcNote.version.desc()))
    return {
        "facts": len(facts), "selected": sum(f.selected for f in facts),
        "needs_review": sum(f.status == FactStatus.needs_review for f in facts),
        "validated": sum(f.status == FactStatus.validated for f in facts),
        "exceptions": {s: sum(e.severity == s for e in exc) for s in ("critical", "major", "minor")},
        "conclusion": conclusion, "conclusion_text": text, "analysed_at": ws.analysed_at,
        "policy_outdated": (policy.id if policy else None) != ws.policy_id,
        "latest_note": None if note is None else {"id": note.id, "version": note.version, "status": note.status,
                                                  "stale": note.fingerprint != ws.analysis_fingerprint},
        "reports": db.scalar(select(func.count()).select_from(GeneratedReport).where(GeneratedReport.workspace_id == ws.id)),
    }


@router.get("/api/workspaces/{workspace_id}/metrics")
def metrics(workspace_id: str, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ws = get_workspace_or_404(db, workspace_id)
    rows = db.scalars(select(CalculatedMetric).where(CalculatedMetric.workspace_id == ws.id)).all()
    return [metric_out(m) for m in rows]


@router.get("/api/workspaces/{workspace_id}/compliance")
def compliance(workspace_id: str, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ws = get_workspace_or_404(db, workspace_id)
    tests = db.scalars(select(ComplianceTest).where(ComplianceTest.workspace_id == ws.id).order_by(ComplianceTest.rule_id)).all()
    used = db.get(InvestmentPolicy, ws.policy_id) if ws.policy_id else None
    active = active_policy(db)
    conclusion, text = overall_conclusion(tests, used is not None and used.status == "active")
    reviews = db.scalars(select(ComplianceReview).where(ComplianceReview.workspace_id == ws.id).order_by(ComplianceReview.created_at)).all()
    names = {u.id: u.email for u in db.scalars(select(User).where(User.id.in_({r.reviewer_id for r in reviews})))}
    return {
        "policy": None if used is None else {"id": used.id, "name": used.name, "version_label": used.version_label,
                                             "status": used.status, "verified_at": used.verified_at},
        "active_policy_id": active.id if active else None,
        "outdated": (active.id if active else None) != ws.policy_id,
        "conclusion": conclusion, "conclusion_text": text, "analysed_at": ws.analysed_at,
        "tests": [{"rule_id": t.rule_id, "title": t.title, "clause": t.clause, "threshold": t.threshold, "actual": t.actual,
                   "status": t.status, "evidence": t.evidence, "message": t.message, "utilisation": t.utilisation} for t in tests],
        "reviews": [{"rule_id": r.rule_id, "note": r.note, "reviewer": names.get(r.reviewer_id), "created_at": r.created_at} for r in reviews],
    }


@router.post("/api/workspaces/{workspace_id}/compliance/{rule_id}/notes", status_code=status.HTTP_201_CREATED)
def add_compliance_note(workspace_id: str, rule_id: str, body: NoteIn, request: Request, user: User = Depends(checker),
                        db: Session = Depends(get_db)):
    ws = get_workspace_or_404(db, workspace_id)
    if not db.scalar(select(ComplianceTest.id).where(ComplianceTest.workspace_id == ws.id, ComplianceTest.rule_id == rule_id)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Rule not found for this appraisal")
    db.add(ComplianceReview(workspace_id=ws.id, rule_id=rule_id, note=body.note, reviewer_id=user.id))
    audit.record(db, action="compliance_note", entity_type="compliance", entity_id=None, workspace_id=ws.id, actor=user,
                 request=request, after={"rule_id": rule_id}, reason=body.note)
    db.commit()
    return {"ok": True}


def exception_out(e: ExceptionItem, user: User, db: Session) -> dict:
    details = e.details or {}
    cands = details.get("candidates")
    if cands:
        from database.models import Document

        visible = []
        for c in cands:
            doc = db.get(Document, c["document_id"]) if c.get("document_id") else None
            visible.append(c if doc is None or can_access(user, doc.confidentiality) else
                           {**c, "value": "Restricted", "raw_value": None})
        details = {**details, "candidates": visible}
    return {"id": e.id, "kind": e.kind, "severity": e.severity, "field_key": e.field_key, "period": e.period,
            "period_label": period_label(e.period) if e.period else "", "title": e.title, "message": e.message,
            "details": details, "status": e.status, "resolution": e.resolution, "resolved_at": e.resolved_at,
            "created_at": e.created_at, "last_seen_at": e.last_seen_at}


@router.get("/api/workspaces/{workspace_id}/exceptions")
def exceptions(workspace_id: str, status_filter: str | None = Query(None, alias="status"),
               user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ws = get_workspace_or_404(db, workspace_id)
    q = select(ExceptionItem).where(ExceptionItem.workspace_id == ws.id)
    if status_filter:
        q = q.where(ExceptionItem.status == status_filter)
    order = {"critical": 0, "major": 1, "minor": 2}
    rows = sorted(db.scalars(q).all(), key=lambda e: (e.status != "open", order.get(e.severity, 3), e.created_at))
    return [exception_out(e, user, db) for e in rows]


@router.post("/api/exceptions/{exception_id}/resolve")
def resolve(exception_id: str, body: ResolveIn, request: Request, user: User = Depends(checker), db: Session = Depends(get_db)):
    e = db.get(ExceptionItem, exception_id)
    if e is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Exception not found")
    if e.status != "open":
        raise HTTPException(status.HTTP_409_CONFLICT, "Exception is not open")
    ws = db.get(IpoWorkspace, e.workspace_id)
    resolution = {"action": body.action, "rationale": body.rationale, "reviewer": user.email}
    if body.action == "select_value":
        ids = {c["fact_id"] for c in (e.details or {}).get("candidates", [])}
        if not body.fact_id or body.fact_id not in ids:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Choose one of the candidate values")
        fact = db.get(ExtractedFact, body.fact_id)
        if fact is None or not fact.is_current or (fact.document and not can_access(user, fact.document.confidentiality)):
            raise HTTPException(status.HTTP_409_CONFLICT, "That value is no longer current")
        from app.domain import fields as fd

        if fd.BY_KEY[fact.field_key].unit in fd.NUMERIC_UNITS and fact.value_num is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "That value has no confirmed unit; correct it instead")
        before = fact_snapshot(fact)
        fact.status, fact.reason = FactStatus.validated, body.rationale
        snap = fact_snapshot(fact)
        resolution |= {"fact_id": fact.id, "selected_value": snap["value"], "source": f"{snap['source_file']} p.{snap['page']}"}
        audit.record(db, action="conflict_resolved", entity_type="fact", entity_id=fact.id, workspace_id=ws.id, actor=user,
                     request=request, before=before, after=snap, reason=body.rationale)
    e.status, e.resolution, e.resolved_by, e.resolved_at = "resolved", resolution, user.id, utcnow()
    audit.record(db, action="exception_resolved", entity_type="exception", entity_id=e.id, workspace_id=ws.id, actor=user,
                 request=request, after={"title": e.title, "action": body.action}, reason=body.rationale)
    result = run_analysis(db, ws, user, request, trigger="exception resolution")
    db.commit()
    return {"exception": exception_out(e, user, db), "analysis": analysis_out(result)}
