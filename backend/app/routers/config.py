import copy
import re
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from database.connection import get_db, utcnow
from app.domain.numbers import parse_number
from app.domain.policy import DEFAULT_RULES, EXPOSURE_CATEGORIES, OPERATORS, RATING_SCALE, RuleError, validate_rules
from app.llm import LlmUnavailable, default_llm
from database.models import (
    CapitalExposure,
    Document,
    DocumentPage,
    DocumentStatus,
    DocumentType,
    InvestmentPolicy,
    IpoWorkspace,
    ReportTemplate,
    Role,
    User,
    WorkspaceStatus,
)
from app.reports.templates import DEFAULTS, get_active_template, validate_config
from app.routers.common import checker, maker
from app.security import can_access, get_current_user, require_roles
from app.services.analysis import run_analysis
from app.services.extract import llm_allowed

router = APIRouter(tags=["configuration"])
admin_only = require_roles(Role.admin)


class PolicyIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    version_label: str = Field(min_length=1, max_length=100)
    effective_from: date | None = None
    source_reference: str | None = Field(default=None, max_length=2000)
    rules: list[dict]


class ActivateIn(BaseModel):
    confirmation: str = Field(min_length=3, max_length=2000)


class ProposeIn(BaseModel):
    document_id: str


class ExposureIn(BaseModel):
    category: str
    name: str = Field(min_length=1, max_length=200)
    limit_cr: str
    utilised_cr: str
    as_of: date
    source: str = Field(min_length=2, max_length=200)
    reason: str | None = Field(default=None, max_length=2000)


class TemplateIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    config: dict


def _rerun_all(db: Session, user: User, request: Request, trigger: str) -> int:
    count = 0
    for ws in db.scalars(select(IpoWorkspace).where(IpoWorkspace.status != WorkspaceStatus.archived)):
        run_analysis(db, ws, user, request, trigger=trigger)
        count += 1
    return count


# ---------------------------------------------------------------- policies


def policy_out(p: InvestmentPolicy, names: dict) -> dict:
    return {"id": p.id, "name": p.name, "version_label": p.version_label, "effective_from": p.effective_from, "status": p.status,
            "rules": p.rules, "source_reference": p.source_reference, "source_document_id": p.source_document_id,
            "created_by": names.get(p.created_by), "created_by_id": p.created_by, "created_at": p.created_at,
            "verified_by": names.get(p.verified_by), "verified_at": p.verified_at}


def _names(db: Session, ids) -> dict:
    ids = {i for i in ids if i}
    return {u.id: u.email for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}


@router.get("/api/policies")
def list_policies(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(InvestmentPolicy).order_by(InvestmentPolicy.created_at.desc())).all()
    names = _names(db, {p.created_by for p in rows} | {p.verified_by for p in rows})
    return {"policies": [policy_out(p, names) for p in rows], "operators": sorted(OPERATORS),
            "rating_scale": RATING_SCALE, "exposure_categories": EXPOSURE_CATEGORIES}


@router.post("/api/policies/template", status_code=status.HTTP_201_CREATED)
def policy_from_template(request: Request, user: User = Depends(maker), db: Session = Depends(get_db)):
    p = InvestmentPolicy(name="Equity / IPO investment policy (UC2 mandatory checks)", version_label="Draft from template",
                         rules=copy.deepcopy(DEFAULT_RULES), created_by=user.id,
                         source_reference="Thresholds from the UC2 problem statement; clause references must be verified "
                                          "against the redacted Investment Policy extract before activation.")
    db.add(p)
    db.flush()
    audit.record(db, action="policy_drafted", entity_type="policy", entity_id=p.id, actor=user, request=request,
                 after={"name": p.name, "rules": len(p.rules), "from": "template"})
    db.commit()
    return policy_out(p, _names(db, {user.id}))


@router.post("/api/policies", status_code=status.HTTP_201_CREATED)
def create_policy(body: PolicyIn, request: Request, user: User = Depends(maker), db: Session = Depends(get_db)):
    try:
        rules = validate_rules(body.rules)
    except RuleError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc))
    p = InvestmentPolicy(name=body.name, version_label=body.version_label, rules=rules, created_by=user.id,
                         effective_from=body.effective_from.isoformat() if body.effective_from else None,
                         source_reference=body.source_reference)
    db.add(p)
    db.flush()
    audit.record(db, action="policy_drafted", entity_type="policy", entity_id=p.id, actor=user, request=request,
                 after={"name": p.name, "version": p.version_label, "rules": len(rules)})
    db.commit()
    return policy_out(p, _names(db, {user.id}))


@router.patch("/api/policies/{policy_id}")
def update_policy(policy_id: str, body: PolicyIn, request: Request, user: User = Depends(maker), db: Session = Depends(get_db)):
    p = db.get(InvestmentPolicy, policy_id)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Policy not found")
    if p.status != "draft":
        raise HTTPException(status.HTTP_409_CONFLICT, "Active and retired versions are read-only; create a new version")
    try:
        rules = validate_rules(body.rules)
    except RuleError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc))
    before = {"version": p.version_label, "rules": p.rules}
    p.name, p.version_label, p.rules, p.source_reference = body.name, body.version_label, rules, body.source_reference
    p.effective_from = body.effective_from.isoformat() if body.effective_from else None
    p.created_by = user.id  # the last editor is the maker for maker-checker purposes
    audit.record(db, action="policy_edited", entity_type="policy", entity_id=p.id, actor=user, request=request,
                 before=before, after={"version": p.version_label, "rules": rules})
    db.commit()
    return policy_out(p, _names(db, {p.created_by, p.verified_by}))


@router.post("/api/policies/{policy_id}/clone", status_code=status.HTTP_201_CREATED)
def clone_policy(policy_id: str, request: Request, user: User = Depends(maker), db: Session = Depends(get_db)):
    src = db.get(InvestmentPolicy, policy_id)
    if src is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Policy not found")
    p = InvestmentPolicy(name=src.name, version_label=f"{src.version_label} (copy)", rules=copy.deepcopy(src.rules),
                         source_reference=src.source_reference, source_document_id=src.source_document_id,
                         effective_from=src.effective_from, created_by=user.id)
    db.add(p)
    db.flush()
    audit.record(db, action="policy_drafted", entity_type="policy", entity_id=p.id, actor=user, request=request,
                 after={"from": src.id, "version": p.version_label})
    db.commit()
    return policy_out(p, _names(db, {user.id}))


@router.post("/api/policies/{policy_id}/activate")
def activate_policy(policy_id: str, body: ActivateIn, request: Request, user: User = Depends(checker), db: Session = Depends(get_db)):
    p = db.get(InvestmentPolicy, policy_id)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Policy not found")
    if p.status != "draft":
        raise HTTPException(status.HTTP_409_CONFLICT, "Only a draft can be verified and activated")
    if p.created_by == user.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "The person who drafted this version cannot verify it (maker-checker)")
    try:
        p.rules = validate_rules(p.rules)
    except RuleError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc))
    for old in db.scalars(select(InvestmentPolicy).where(InvestmentPolicy.status == "active")):
        old.status = "retired"
    p.status, p.verified_by, p.verified_at = "active", user.id, utcnow()
    audit.record(db, action="policy_activated", entity_type="policy", entity_id=p.id, actor=user, request=request,
                 after={"name": p.name, "version": p.version_label}, reason=body.confirmation)
    _rerun_all(db, user, request, "policy activated")
    db.commit()
    return policy_out(p, _names(db, {p.created_by, p.verified_by}))


@router.post("/api/policies/propose", status_code=status.HTTP_201_CREATED)
def propose_policy(body: ProposeIn, request: Request, user: User = Depends(maker), db: Session = Depends(get_db)):
    """AI drafts thresholds and clause references from a parsed policy document; a person must verify them."""
    doc = db.get(Document, body.document_id)
    if doc is None or doc.doc_type != DocumentType.investment_policy or not can_access(user, doc.confidentiality):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Parsed Investment Policy document not found")
    if not llm_allowed(doc):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This document's confidentiality level is not cleared for external AI processing")
    llm = default_llm()
    if llm is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "AI is not configured (OpenRouter)")
    pages = db.scalars(select(DocumentPage).where(DocumentPage.document_id == doc.id).order_by(DocumentPage.page_number)).all()
    text_pages = [p for p in pages if p.text.strip()]
    if not text_pages:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The document has no text yet (OCR pending?)")
    spec = "\n".join(f"- {r['id']}: {r['title']} (operator {r['operator']}, params {r['params']})" for r in DEFAULT_RULES)
    system = ("From the bank's Investment Policy pages, find the clause for each rule below and the threshold it states. "
              'Return {"rules": [{"id": str, "clause": str, "page": int, "quote": str, "params": object}]} using the same '
              "params keys as given. Only include rules the policy actually states. Rules:\n" + spec)
    user_msg = "\n\n".join(f'<page number="{p.page_number}">\n{p.text}\n</page>' for p in text_pages[:20])
    try:
        resp = llm(system, user_msg)
    except (LlmUnavailable, RuntimeError, ValueError) as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"AI request failed: {exc}")
    by_page = {p.page_number: p.text for p in text_pages}
    rules = copy.deepcopy(DEFAULT_RULES)
    found = 0
    for item in resp.get("rules") or []:
        rule = next((r for r in rules if r["id"] == item.get("id")), None)
        if rule is None or not isinstance(item.get("params"), dict):
            continue
        quote = str(item.get("quote") or "")
        page_text = by_page.get(item.get("page"), "")
        verified = bool(quote) and re.sub(r"\s+", " ", quote[:100]).lower() in re.sub(r"\s+", " ", page_text).lower()
        merged = {**rule["params"], **{k: v for k, v in item["params"].items() if k in rule["params"]}}
        rule["params"] = merged
        rule["clause"] = (str(item.get("clause") or "")[:150] or "Clause not stated") + ("" if verified else " [quote NOT found on page - verify]")
        rule["page"] = item.get("page") if verified else None
        found += 1
    try:
        rules = validate_rules(rules)
    except RuleError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"AI proposal was invalid: {exc}")
    p = InvestmentPolicy(name=f"Investment Policy - AI draft from {doc.file_name}", version_label=f"Draft {date.today().isoformat()}",
                         rules=rules, created_by=user.id, source_document_id=doc.id,
                         source_reference=f"{doc.file_name} ({doc.version_label}); {found} rule(s) proposed by AI - verify every threshold and clause")
    db.add(p)
    db.flush()
    audit.record(db, action="policy_drafted", entity_type="policy", entity_id=p.id, actor=user, request=request,
                 after={"from_document": doc.file_name, "rules_proposed": found})
    db.commit()
    return policy_out(p, _names(db, {user.id}))


@router.get("/api/policy-documents")
def policy_documents(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Parsed Investment Policy documents (from any appraisal) that can be used to draft rules."""
    docs = db.scalars(select(Document).where(Document.doc_type == DocumentType.investment_policy,
                                             Document.status == DocumentStatus.parsed).order_by(Document.ingested_at.desc()))
    return [{"id": d.id, "file_name": d.file_name, "workspace_id": d.workspace_id, "version_label": d.version_label,
             "confidentiality": d.confidentiality.value, "ai_allowed": llm_allowed(d)}
            for d in docs if can_access(user, d.confidentiality)]


# ---------------------------------------------------------------- capital market exposure


def exposure_out(e: CapitalExposure, names: dict) -> dict:
    return {"id": e.id, "category": e.category, "category_label": EXPOSURE_CATEGORIES.get(e.category, e.category),
            "name": e.name, "limit_cr": str(e.limit_cr), "utilised_cr": str(e.utilised_cr),
            "headroom_cr": str(e.limit_cr - e.utilised_cr), "as_of": e.as_of, "source": e.source, "is_current": e.is_current,
            "supersedes_id": e.supersedes_id, "created_by": names.get(e.created_by), "created_at": e.created_at}


def _amount(v: str, name: str) -> Decimal:
    d = parse_number(v)
    if d is None or d < 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{name} must be a non-negative amount in ₹ crore")
    return d


@router.get("/api/exposures")
def list_exposures(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(CapitalExposure).order_by(CapitalExposure.category, CapitalExposure.name, CapitalExposure.created_at.desc())).all()
    names = _names(db, {e.created_by for e in rows})
    return {"categories": EXPOSURE_CATEGORIES, "exposures": [exposure_out(e, names) for e in rows]}


@router.post("/api/exposures", status_code=status.HTTP_201_CREATED)
def add_exposure(body: ExposureIn, request: Request, user: User = Depends(checker), db: Session = Depends(get_db)):
    return _save_exposure(db, body, user, request, None)


@router.post("/api/exposures/{exposure_id}/revise", status_code=status.HTTP_201_CREATED)
def revise_exposure(exposure_id: str, body: ExposureIn, request: Request, user: User = Depends(checker), db: Session = Depends(get_db)):
    old = db.get(CapitalExposure, exposure_id)
    if old is None or not old.is_current:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Current exposure row not found")
    return _save_exposure(db, body, user, request, old)


@router.post("/api/exposures/{exposure_id}/retire")
def retire_exposure(exposure_id: str, request: Request, user: User = Depends(checker), db: Session = Depends(get_db)):
    e = db.get(CapitalExposure, exposure_id)
    if e is None or not e.is_current:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Current exposure row not found")
    e.is_current = False
    audit.record(db, action="exposure_retired", entity_type="exposure", entity_id=e.id, actor=user, request=request,
                 before={"category": e.category, "name": e.name, "limit_cr": str(e.limit_cr), "utilised_cr": str(e.utilised_cr)})
    _rerun_all(db, user, request, "exposure updated")
    db.commit()
    return {"ok": True}


def _save_exposure(db: Session, body: ExposureIn, user: User, request: Request, old: CapitalExposure | None):
    if body.category not in EXPOSURE_CATEGORIES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Category must be one of {', '.join(EXPOSURE_CATEGORIES)}")
    if body.as_of > date.today():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "As-of date cannot be in the future")
    limit, used = _amount(body.limit_cr, "Limit"), _amount(body.utilised_cr, "Utilised")
    e = CapitalExposure(category=body.category, name=body.name.strip(), limit_cr=limit, utilised_cr=used, as_of=body.as_of.isoformat(),
                        source=body.source.strip(), created_by=user.id, supersedes_id=old.id if old else None)
    if old:
        old.is_current = False
    db.add(e)
    db.flush()
    audit.record(db, action="exposure_revised" if old else "exposure_added", entity_type="exposure", entity_id=e.id, actor=user,
                 request=request, before=None if old is None else {"limit_cr": str(old.limit_cr), "utilised_cr": str(old.utilised_cr), "as_of": old.as_of},
                 after={"category": e.category, "name": e.name, "limit_cr": str(limit), "utilised_cr": str(used), "as_of": e.as_of},
                 reason=body.reason)
    _rerun_all(db, user, request, "exposure updated")
    db.commit()
    return exposure_out(e, _names(db, {user.id}))


# ---------------------------------------------------------------- report templates


def template_out(t: ReportTemplate) -> dict:
    return {"id": t.id, "kind": t.kind, "name": t.name, "version": t.version, "config": t.config, "is_active": t.is_active,
            "created_at": t.created_at}


@router.get("/api/templates")
def list_templates(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    for kind in DEFAULTS:
        get_active_template(db, kind)
    db.commit()
    rows = db.scalars(select(ReportTemplate).order_by(ReportTemplate.kind, ReportTemplate.version.desc())).all()
    return [template_out(t) for t in rows]


@router.post("/api/templates/{kind}", status_code=status.HTTP_201_CREATED)
def save_template(kind: str, body: TemplateIn, request: Request, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    if kind not in DEFAULTS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown template kind")
    try:
        config = validate_config(kind, body.config)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc))
    current = get_active_template(db, kind)
    current.is_active = False
    t = ReportTemplate(kind=kind, name=body.name, version=current.version + 1, config=config, is_active=True, created_by=user.id)
    db.add(t)
    db.flush()
    audit.record(db, action="template_saved", entity_type="template", entity_id=t.id, actor=user, request=request,
                 after={"kind": kind, "version": t.version})
    db.commit()
    return template_out(t)
