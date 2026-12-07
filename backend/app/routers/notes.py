import copy
import io

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from database.connection import get_db, utcnow
from app.llm import default_llm
from database.models import (
    AuditEvent,
    GeneratedReport,
    IcNote,
    IpoWorkspace,
    ReviewComment,
    Role,
    User,
    WorkspaceStatus,
    new_id,
)
from app.reports import documents as docwriters
from app.reports import workbooks
from app.reports.context import load_context
from app.reports.ic_note import build_sections, unsupported_numbers
from app.reports.templates import get_active_template
from app.routers.common import checker, maker
from app.routers.workspaces import get_workspace_or_404
from app.security import can_access, get_current_user
from app.services.analysis import open_critical_count, run_analysis
from app.storage import get_storage

router = APIRouter(tags=["ic notes & reports"])

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
DECISIONS = {"Apply", "Apply with conditions", "Do not apply", "Defer"}


class GenerateIn(BaseModel):
    use_ai: bool = False
    reason: str | None = Field(default=None, max_length=1000)


class RecommendationIn(BaseModel):
    decision: str | None = Field(default=None, max_length=40)
    amount_cr: str | None = Field(default=None, max_length=40)
    conditions: str | None = Field(default=None, max_length=4000)
    rationale: str | None = Field(default=None, max_length=8000)


class ReviseIn(BaseModel):
    narratives: dict[str, str] = Field(default_factory=dict)
    section_status: dict[str, str] = Field(default_factory=dict)
    recommendation: RecommendationIn | None = None
    reason: str = Field(min_length=3, max_length=2000)


class DecisionIn(BaseModel):
    note: str = Field(default="", max_length=4000)


class CommentIn(BaseModel):
    entity_type: str = Field(pattern="^(fact|metric|compliance|exception|ic_note|section)$")
    entity_id: str = Field(min_length=1, max_length=80)
    body: str = Field(min_length=1, max_length=4000)


def _names(db: Session, ids: set[str | None]) -> dict[str, str]:
    ids = {i for i in ids if i}
    return {u.id: u.email for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}


def note_out(n: IcNote, ws: IpoWorkspace, db: Session, full: bool = True) -> dict:
    names = _names(db, {n.created_by, n.approved_by})
    out = {"id": n.id, "workspace_id": n.workspace_id, "version": n.version, "status": n.status,
           "narrative_source": n.narrative_source, "change_reason": n.change_reason,
           "created_by": names.get(n.created_by), "created_by_id": n.created_by, "created_at": n.created_at,
           "submitted_at": n.submitted_at, "approved_by": names.get(n.approved_by), "approved_at": n.approved_at,
           "approval_note": n.approval_note, "stale": n.fingerprint != ws.analysis_fingerprint, "fingerprint": n.fingerprint}
    if full:
        out["sections"] = n.sections
        out["recommendation"] = n.recommendation
    return out


def _supersede_open_versions(db: Session, ws_id: str) -> None:
    for old in db.scalars(select(IcNote).where(IcNote.workspace_id == ws_id, IcNote.status.in_(["draft", "in_review"]))):
        old.status = "superseded"


def _next_version(db: Session, model, ws_id: str, **filters) -> int:
    q = select(func.max(model.version)).where(model.workspace_id == ws_id)
    for k, v in filters.items():
        q = q.where(getattr(model, k) == v)
    return (db.scalar(q) or 0) + 1


def _note_or_404(db: Session, note_id: str) -> tuple[IcNote, IpoWorkspace]:
    n = db.get(IcNote, note_id)
    if n is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "IC note not found")
    return n, db.get(IpoWorkspace, n.workspace_id)


# ---------------------------------------------------------------- IC notes


@router.get("/api/workspaces/{workspace_id}/ic-notes")
def list_notes(workspace_id: str, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ws = get_workspace_or_404(db, workspace_id)
    notes = db.scalars(select(IcNote).where(IcNote.workspace_id == ws.id).order_by(IcNote.version.desc())).all()
    return [note_out(n, ws, db, full=False) for n in notes]


@router.post("/api/workspaces/{workspace_id}/ic-notes/generate", status_code=status.HTTP_201_CREATED)
def generate_note(workspace_id: str, body: GenerateIn, request: Request, user: User = Depends(maker), db: Session = Depends(get_db)):
    ws = get_workspace_or_404(db, workspace_id)
    llm = default_llm() if body.use_ai else None
    if body.use_ai and llm is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "AI narrative is not configured (OpenRouter)")
    run_analysis(db, ws, user, request, trigger="note generation")
    ctx = load_context(db, ws)
    template = get_active_template(db, "ic_note")
    sections, source = build_sections(ctx, template.config, llm)
    _supersede_open_versions(db, ws.id)
    note = IcNote(workspace_id=ws.id, version=_next_version(db, IcNote, ws.id), status="draft", sections=sections,
                  recommendation={}, fingerprint=ws.analysis_fingerprint, policy_id=ws.policy_id, template_id=template.id,
                  change_reason=body.reason or "Generated from current verified data", narrative_source=source, created_by=user.id)
    db.add(note)
    db.flush()
    audit.record(db, action="ic_note_generated", entity_type="ic_note", entity_id=note.id, workspace_id=ws.id, actor=user,
                 request=request, after={"version": note.version, "narrative": source, "template": f"{template.name} v{template.version}"},
                 reason=body.reason)
    db.commit()
    return note_out(note, ws, db)


@router.get("/api/ic-notes/{note_id}")
def get_note(note_id: str, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    n, ws = _note_or_404(db, note_id)
    out = note_out(n, ws, db)
    out["open_critical_exceptions"] = open_critical_count(db, ws.id)
    return out


@router.post("/api/ic-notes/{note_id}/revise", status_code=status.HTTP_201_CREATED)
def revise_note(note_id: str, body: ReviseIn, request: Request, user: User = Depends(maker), db: Session = Depends(get_db)):
    """Saves edits as a new version; the previous version is kept unchanged."""
    n, ws = _note_or_404(db, note_id)
    if n.status not in ("draft", "in_review"):
        raise HTTPException(status.HTTP_409_CONFLICT, "Only the current draft can be revised; generate a new version instead")
    sections = copy.deepcopy(n.sections)
    keys = {s["key"] for s in sections}
    for key, text in body.narratives.items():
        if key not in keys:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Unknown section {key}")
        s = next(s for s in sections if s["key"] == key)
        if text.strip() != (s.get("narrative") or "").strip():
            s["narrative"], s["narrative_source"] = text.strip()[:8000], "human"
            s["unsupported_numbers"] = unsupported_numbers(s["narrative"], s["facts"], s["calculations"])
    for key, st in body.section_status.items():
        if key in keys and st in ("pending", "reviewed"):
            next(s for s in sections if s["key"] == key)["reviewer_status"] = st
    rec = dict(n.recommendation or {})
    if body.recommendation is not None:
        r = body.recommendation.model_dump(exclude_none=True)
        if r.get("decision") and r["decision"] not in DECISIONS:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Decision must be one of: {', '.join(sorted(DECISIONS))}")
        rec |= r
        rec["recorded_by"] = user.email
    sources = {s["narrative_source"] for s in sections if s["key"] != "recommendation"}
    _supersede_open_versions(db, ws.id)
    new = IcNote(workspace_id=ws.id, version=_next_version(db, IcNote, ws.id), status="draft", sections=sections,
                 recommendation=rec, fingerprint=n.fingerprint, policy_id=n.policy_id, template_id=n.template_id,
                 change_reason=body.reason, narrative_source="mixed" if len(sources) > 1 else next(iter(sources), "template"),
                 created_by=user.id)
    db.add(new)
    db.flush()
    audit.record(db, action="ic_note_revised", entity_type="ic_note", entity_id=new.id, workspace_id=ws.id, actor=user,
                 request=request, before={"version": n.version}, after={"version": new.version, "sections_edited": list(body.narratives)},
                 reason=body.reason)
    db.commit()
    return note_out(new, ws, db)


@router.post("/api/ic-notes/{note_id}/submit")
def submit_note(note_id: str, request: Request, user: User = Depends(maker), db: Session = Depends(get_db)):
    n, ws = _note_or_404(db, note_id)
    if n.status != "draft":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only a draft can be submitted")
    n.status, n.submitted_at = "in_review", utcnow()
    ws.status = WorkspaceStatus.in_review
    audit.record(db, action="ic_note_submitted", entity_type="ic_note", entity_id=n.id, workspace_id=ws.id, actor=user,
                 request=request, after={"version": n.version})
    db.commit()
    return note_out(n, ws, db)


@router.post("/api/ic-notes/{note_id}/return")
def return_note(note_id: str, body: DecisionIn, request: Request, user: User = Depends(checker), db: Session = Depends(get_db)):
    n, ws = _note_or_404(db, note_id)
    if n.status != "in_review":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only a note in review can be returned")
    n.status = "draft"
    ws.status = WorkspaceStatus.draft
    audit.record(db, action="ic_note_returned", entity_type="ic_note", entity_id=n.id, workspace_id=ws.id, actor=user,
                 request=request, after={"version": n.version}, reason=body.note)
    db.commit()
    return note_out(n, ws, db)


@router.post("/api/ic-notes/{note_id}/approve")
def approve_note(note_id: str, body: DecisionIn, request: Request, user: User = Depends(checker), db: Session = Depends(get_db)):
    n, ws = _note_or_404(db, note_id)
    problems = []
    if n.status != "in_review":
        problems.append("the note must be submitted for review first")
    if n.created_by == user.id:
        problems.append("the preparer of this version cannot approve it (maker-checker)")
    if n.fingerprint != ws.analysis_fingerprint:
        problems.append("the underlying data changed after this version was generated; regenerate the note")
    crit = open_critical_count(db, ws.id)
    if crit:
        problems.append(f"{crit} critical exception(s) are still open")
    if not (n.recommendation or {}).get("decision"):
        problems.append("the recommendation fields have not been completed by a person")
    if problems:
        raise HTTPException(status.HTTP_409_CONFLICT, "Cannot approve: " + "; ".join(problems))
    n.status, n.approved_by, n.approved_at, n.approval_note = "approved", user.id, utcnow(), body.note or None
    ws.status = WorkspaceStatus.approved
    audit.record(db, action="ic_note_approved", entity_type="ic_note", entity_id=n.id, workspace_id=ws.id, actor=user,
                 request=request, after={"version": n.version, "decision": n.recommendation.get("decision")}, reason=body.note)
    db.commit()
    return note_out(n, ws, db)


# ---------------------------------------------------------------- generated files


def report_out(r: GeneratedReport, ws: IpoWorkspace, names: dict) -> dict:
    return {"id": r.id, "kind": r.kind, "version": r.version, "file_name": r.file_name, "ic_note_id": r.ic_note_id,
            "created_at": r.created_at, "created_by": names.get(r.created_by), "confidentiality": r.confidentiality.value,
            "stale": r.fingerprint != ws.analysis_fingerprint}


def _store(db: Session, ws: IpoWorkspace, kind: str, data: bytes, ext: str, content_type: str, fingerprint: str,
           user: User, conf, ic_note_id: str | None = None) -> GeneratedReport:
    version = _next_version(db, GeneratedReport, ws.id, kind=kind)
    rid = new_id()
    slug = "".join(c if c.isalnum() else "_" for c in ws.issuer_name)[:40]
    name = f"{slug}_{kind}_v{version}.{ext}"
    key = f"ipo-workspaces/{ws.id}/generated-reports/{kind}/{rid}/{name}"
    get_storage().put(key, io.BytesIO(data), content_type)
    r = GeneratedReport(id=rid, workspace_id=ws.id, kind=kind, version=version, ic_note_id=ic_note_id, file_name=name,
                        content_type=content_type, storage_key=key, fingerprint=fingerprint, confidentiality=conf,
                        created_by=user.id)
    db.add(r)
    return r


def _note_payload(n: IcNote, ws: IpoWorkspace, db: Session, template_config: dict, policy_text: str) -> dict:
    names = _names(db, {n.created_by, n.approved_by})
    return {"title": template_config.get("title", "Investment Committee Note"), "issuer": ws.issuer_name,
            "issue_type": ws.issue_type.value.upper(), "version": n.version, "status": n.status,
            "generated_at": docwriters.now_text(), "created_by": names.get(n.created_by, ""),
            "approved_by": names.get(n.approved_by), "policy": policy_text, "fingerprint": n.fingerprint,
            "disclaimer": template_config.get("disclaimer", ""), "sections": n.sections, "recommendation": n.recommendation}


@router.post("/api/ic-notes/{note_id}/export/{fmt}", status_code=status.HTTP_201_CREATED)
def export_note(note_id: str, fmt: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if fmt not in ("docx", "pdf"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Format must be docx or pdf")
    if user.role == Role.viewer:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Your role does not allow this action")
    n, ws = _note_or_404(db, note_id)
    ctx = load_context(db, ws)
    if not can_access(user, ctx.confidentiality):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This note uses data above your clearance")
    template = get_active_template(db, "ic_note")
    policy_text = f"{ctx.policy.name} ({ctx.policy.version_label})" if ctx.policy else "None active"
    payload = _note_payload(n, ws, db, template.config, policy_text)
    data = docwriters.ic_note_docx(payload) if fmt == "docx" else docwriters.ic_note_pdf(payload)
    r = _store(db, ws, f"ic_note_{fmt}", data, fmt, DOCX if fmt == "docx" else "application/pdf", n.fingerprint, user,
               ctx.confidentiality, n.id)
    audit.record(db, action="report_generated", entity_type="report", entity_id=r.id, workspace_id=ws.id, actor=user,
                 request=request, after={"kind": r.kind, "version": r.version, "ic_note_version": n.version})
    db.commit()
    return report_out(r, ws, _names(db, {user.id}))


@router.post("/api/workspaces/{workspace_id}/reports/{kind}", status_code=status.HTTP_201_CREATED)
def generate_report(workspace_id: str, kind: str, request: Request, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    if kind not in ("ipo_working", "exception_report", "audit_trail"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown report")
    if user.role == Role.viewer:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Your role does not allow this action")
    ws = get_workspace_or_404(db, workspace_id)
    run_analysis(db, ws, user, request, trigger="report generation")
    ctx = load_context(db, ws)
    if not can_access(user, ctx.confidentiality):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This report uses data above your clearance")
    if kind == "ipo_working":
        template = get_active_template(db, "ipo_working")
        meta = {"version": _next_version(db, GeneratedReport, ws.id, kind=kind), "generated_at": docwriters.now_text(), "user": user.email}
        data = workbooks.ipo_working(ctx, template.config, meta)
    elif kind == "exception_report":
        data = workbooks.exception_report(ctx)
    else:
        events = db.scalars(select(AuditEvent).where(AuditEvent.workspace_id == ws.id).order_by(AuditEvent.created_at)).all()
        data = workbooks.audit_trail(ctx, list(events), {})
    r = _store(db, ws, kind, data, "xlsx", XLSX, ws.analysis_fingerprint, user, ctx.confidentiality)
    audit.record(db, action="report_generated", entity_type="report", entity_id=r.id, workspace_id=ws.id, actor=user,
                 request=request, after={"kind": kind, "version": r.version})
    db.commit()
    return report_out(r, ws, _names(db, {user.id}))


@router.get("/api/workspaces/{workspace_id}/reports")
def list_reports(workspace_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ws = get_workspace_or_404(db, workspace_id)
    rows = db.scalars(select(GeneratedReport).where(GeneratedReport.workspace_id == ws.id).order_by(GeneratedReport.created_at.desc())).all()
    names = _names(db, {r.created_by for r in rows})
    return [report_out(r, ws, names) for r in rows if can_access(user, r.confidentiality)]


@router.get("/api/reports/{report_id}/download")
def download_report(report_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    r = db.get(GeneratedReport, report_id)
    if r is None or not can_access(user, r.confidentiality):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found")
    return FileResponse(get_storage().open_local_path(r.storage_key), media_type=r.content_type, filename=r.file_name)


# ---------------------------------------------------------------- comments


@router.get("/api/workspaces/{workspace_id}/comments")
def list_comments(workspace_id: str, entity_type: str | None = Query(None), entity_id: str | None = Query(None),
                  _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ws = get_workspace_or_404(db, workspace_id)
    q = select(ReviewComment).where(ReviewComment.workspace_id == ws.id)
    if entity_type:
        q = q.where(ReviewComment.entity_type == entity_type)
    if entity_id:
        q = q.where(ReviewComment.entity_id == entity_id)
    return [{"id": c.id, "entity_type": c.entity_type, "entity_id": c.entity_id, "body": c.body,
             "author": c.author.email, "created_at": c.created_at} for c in db.scalars(q.order_by(ReviewComment.created_at))]


@router.post("/api/workspaces/{workspace_id}/comments", status_code=status.HTTP_201_CREATED)
def add_comment(workspace_id: str, body: CommentIn, request: Request, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    if user.role == Role.viewer:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Viewers cannot comment")
    ws = get_workspace_or_404(db, workspace_id)
    c = ReviewComment(workspace_id=ws.id, entity_type=body.entity_type, entity_id=body.entity_id, body=body.body, author_id=user.id)
    db.add(c)
    audit.record(db, action="comment_added", entity_type=body.entity_type, entity_id=None, workspace_id=ws.id, actor=user,
                 request=request, after={"on": f"{body.entity_type}:{body.entity_id}"}, reason=body.body[:500])
    db.commit()
    return {"id": c.id}
