"""SQLAlchemy ORM models.

Every workspace-specific record carries a workspace_id so that IPO appraisals stay
logically isolated. Original source data is never updated in place; corrections are
recorded as new versions and audit events.
"""

import enum
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.connection import Base, ExactDecimal, UTCDateTime, utcnow


def new_id() -> str:
    return str(uuid.uuid4())


def _enum(cls: type[enum.Enum], name: str) -> Enum:
    # Store enum values (lowercase strings), not Python member names.
    return Enum(cls, name=name, values_callable=lambda e: [m.value for m in e], native_enum=False, length=32)


# ---------------------------------------------------------------- enums


class Role(str, enum.Enum):
    admin = "admin"  # manages users, policies and templates
    analyst = "analyst"  # creates appraisals, uploads documents, drafts outputs
    reviewer = "reviewer"  # corrects values, resolves exceptions, approves
    viewer = "viewer"  # read-only


class Confidentiality(str, enum.Enum):
    public = "public"
    internal = "internal"
    confidential = "confidential"


CONFIDENTIALITY_RANK = {
    Confidentiality.public: 0,
    Confidentiality.internal: 1,
    Confidentiality.confidential: 2,
}


class IssueType(str, enum.Enum):
    mainboard = "mainboard"
    sme = "sme"


class WorkspaceStatus(str, enum.Enum):
    draft = "draft"
    processing = "processing"
    in_review = "in_review"
    approved = "approved"
    archived = "archived"


class DocumentType(str, enum.Enum):
    rhp = "rhp"
    anchor_allocation = "anchor_allocation"
    exchange_issue_info = "exchange_issue_info"
    rating_rationale = "rating_rationale"
    price_band_ad = "price_band_ad"
    market_snapshot = "market_snapshot"
    investment_policy = "investment_policy"
    exposure_summary = "exposure_summary"
    output_template = "output_template"
    previous_note = "previous_note"
    other = "other"


class DocumentStatus(str, enum.Enum):
    uploaded = "uploaded"
    processing = "processing"
    parsed = "parsed"
    failed = "failed"


class TextSource(str, enum.Enum):
    digital = "digital"  # embedded PDF text
    ocr = "ocr"  # Google Cloud Vision
    pending_ocr = "pending_ocr"  # scanned page, OCR not yet run (or OCR not configured)
    none = "none"  # non-PDF or empty page


class JobStatus(str, enum.Enum):
    pending = "pending"
    running = "running"
    completed = "completed"
    failed = "failed"


# ---------------------------------------------------------------- auth


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(_enum(Role, "role"), default=Role.analyst)
    clearance: Mapped[Confidentiality] = mapped_column(
        _enum(Confidentiality, "confidentiality"), default=Confidentiality.internal
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_login_count: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class UserSession(Base):
    """Server-side session. Only SHA-256 hashes of the tokens are stored."""

    __tablename__ = "user_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    csrf_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)

    user: Mapped[User] = relationship()


# ---------------------------------------------------------------- workspaces & documents


class IpoWorkspace(Base):
    __tablename__ = "ipo_workspaces"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(200))
    issuer_name: Mapped[str] = mapped_column(String(200))
    issue_type: Mapped[IssueType] = mapped_column(_enum(IssueType, "issue_type"))
    status: Mapped[WorkspaceStatus] = mapped_column(
        _enum(WorkspaceStatus, "workspace_status"), default=WorkspaceStatus.draft
    )
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
    # "auto": issuer name and issue type are detected from the RHP; "manual": set by a user
    details_source: Mapped[str] = mapped_column(String(10), default="auto", server_default="auto")
    analysis_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    analysed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    # use_alter breaks the workspaces -> policies -> documents -> workspaces creation cycle
    policy_id: Mapped[str | None] = mapped_column(
        ForeignKey("investment_policies.id", use_alter=True, name="fk_ipo_workspaces_policy_id"), nullable=True)

    documents: Mapped[list["Document"]] = relationship(back_populates="workspace")


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (UniqueConstraint("workspace_id", "sha256", name="uq_document_checksum"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("ipo_workspaces.id", ondelete="CASCADE"), index=True)
    doc_type: Mapped[DocumentType] = mapped_column(_enum(DocumentType, "document_type"))
    file_name: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    version_label: Mapped[str] = mapped_column(String(100), default="v1")
    document_date: Mapped[str | None] = mapped_column(String(10), nullable=True)  # ISO date as stated on the document
    source_owner: Mapped[str] = mapped_column(String(200))
    confidentiality: Mapped[Confidentiality] = mapped_column(_enum(Confidentiality, "confidentiality"))
    snapshot_retrieved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    storage_key: Mapped[str] = mapped_column(String(500))
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[DocumentStatus] = mapped_column(
        _enum(DocumentStatus, "document_status"), default=DocumentStatus.uploaded
    )
    uploaded_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    ingested_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    workspace: Mapped[IpoWorkspace] = relationship(back_populates="documents")
    pages: Mapped[list["DocumentPage"]] = relationship(
        back_populates="document", order_by="DocumentPage.page_number", cascade="all, delete-orphan"
    )


class DocumentPage(Base):
    __tablename__ = "document_pages"
    __table_args__ = (UniqueConstraint("document_id", "page_number", name="uq_document_page"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    page_number: Mapped[int] = mapped_column(Integer)  # 1-based, as printed by PDF viewers
    text_source: Mapped[TextSource] = mapped_column(_enum(TextSource, "text_source"))
    text: Mapped[str] = mapped_column(Text, default="")
    char_count: Mapped[int] = mapped_column(Integer, default=0)
    table_count: Mapped[int] = mapped_column(Integer, default=0)
    tables: Mapped[list | None] = mapped_column(JSON, nullable=True)  # [{bbox, rows}]
    ocr_confidence: Mapped[float | None] = mapped_column(nullable=True)
    width: Mapped[float | None] = mapped_column(nullable=True)
    height: Mapped[float | None] = mapped_column(nullable=True)
    processed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    document: Mapped[Document] = relationship(back_populates="pages")


class ProcessingJob(Base):
    """Resumable, batch-based document processing (Render Free has no background workers)."""

    __tablename__ = "processing_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    job_type: Mapped[str] = mapped_column(String(50), default="parse")
    status: Mapped[JobStatus] = mapped_column(_enum(JobStatus, "job_status"), default=JobStatus.pending)
    next_page: Mapped[int] = mapped_column(Integer, default=1)
    total_pages: Mapped[int] = mapped_column(Integer, default=0)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    state: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # step list and cursor for enrichment jobs
    locked_until: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)

    @property
    def stage(self) -> str:
        """What the job is doing now: "parse", or the current enrichment step (ocr, extract, llm, gaps, analyse)."""
        if self.job_type != "enrich":
            return "parse"
        steps = (self.state or {}).get("steps") or []
        i = (self.next_page or 1) - 1
        return steps[i]["kind"] if i < len(steps) else "done"


# ---------------------------------------------------------------- extracted facts


class FactMethod(str, enum.Enum):
    table = "table"  # deterministic table parsing
    text_rule = "text_rule"  # deterministic text pattern
    llm = "llm"  # OpenRouter, verified against the page text
    manual = "manual"  # analyst/reviewer entry or correction


class FactStatus(str, enum.Enum):
    extracted = "extracted"  # automated, confidence >= threshold
    needs_review = "needs_review"  # automated, uncertain
    validated = "validated"  # confirmed or entered by a reviewer
    rejected = "rejected"  # reviewer rejected this candidate
    superseded = "superseded"  # replaced by a newer version (kept for history)


class ExtractedFact(Base):
    """One candidate value for a field/period from one source.

    Several candidates may exist for the same field and period (different documents or
    pages). Reconciliation marks at most one as `selected`; conflicts are never resolved
    silently. Corrections create a new version that points to the version it replaces.
    """

    __tablename__ = "extracted_facts"
    __table_args__ = (Index("ix_fact_lookup", "workspace_id", "field_key", "period"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("ipo_workspaces.id", ondelete="CASCADE"), index=True)
    field_key: Mapped[str] = mapped_column(String(60))
    period: Mapped[str] = mapped_column(String(20), default="")
    basis: Mapped[str] = mapped_column(String(40), default="na")
    value_num: Mapped[Decimal | None] = mapped_column(ExactDecimal, nullable=True)
    value_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    value_json: Mapped[list | dict | None] = mapped_column(JSON, nullable=True)
    unit: Mapped[str] = mapped_column(String(20))
    raw_value: Mapped[str] = mapped_column(Text, default="")
    raw_unit: Mapped[str | None] = mapped_column(String(60), nullable=True)
    document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), nullable=True)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    method: Mapped[FactMethod] = mapped_column(_enum(FactMethod, "fact_method"))
    confidence: Mapped[float] = mapped_column(default=1.0)
    status: Mapped[FactStatus] = mapped_column(_enum(FactStatus, "fact_status"))
    version: Mapped[int] = mapped_column(Integer, default=1)
    supersedes_id: Mapped[str | None] = mapped_column(ForeignKey("extracted_facts.id"), nullable=True)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    selected: Mapped[bool] = mapped_column(Boolean, default=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    extraction_run: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    document: Mapped["Document | None"] = relationship()


# ---------------------------------------------------------------- calculations & policy


class CalculatedMetric(Base):
    __tablename__ = "calculated_metrics"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("ipo_workspaces.id", ondelete="CASCADE"), index=True)
    metric_key: Mapped[str] = mapped_column(String(60))
    label: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(40))
    period: Mapped[str] = mapped_column(String(20), default="")
    value: Mapped[Decimal | None] = mapped_column(ExactDecimal, nullable=True)
    unit: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20))  # ok | not_meaningful | unavailable | not_applicable | error
    formula: Mapped[str] = mapped_column(Text)
    inputs: Mapped[list] = mapped_column(JSON, default=list)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    computed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class InvestmentPolicy(Base):
    """Versioned, human-verified policy rules. Only one version is active at a time."""

    __tablename__ = "investment_policies"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(200))
    version_label: Mapped[str] = mapped_column(String(100))
    effective_from: Mapped[str | None] = mapped_column(String(10), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | active | retired
    rules: Mapped[list] = mapped_column(JSON, default=list)
    source_reference: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    verified_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class ComplianceTest(Base):
    __tablename__ = "compliance_tests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("ipo_workspaces.id", ondelete="CASCADE"), index=True)
    policy_id: Mapped[str] = mapped_column(ForeignKey("investment_policies.id"))
    rule_id: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(200))
    clause: Mapped[str] = mapped_column(String(200))
    threshold: Mapped[str] = mapped_column(String(200))
    actual: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(20))  # pass | fail | conditional | manual_review
    evidence: Mapped[list] = mapped_column(JSON, default=list)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    utilisation: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # limit, utilised, proposed, headroom
    computed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ComplianceReview(Base):
    """Reviewer notes on compliance results (append-only)."""

    __tablename__ = "compliance_reviews"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("ipo_workspaces.id", ondelete="CASCADE"), index=True)
    rule_id: Mapped[str] = mapped_column(String(40))
    note: Mapped[str] = mapped_column(Text)
    reviewer_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class CapitalExposure(Base):
    """Dated capital-market exposure positions. Edits create a new row; old rows are kept."""

    __tablename__ = "capital_exposures"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    category: Mapped[str] = mapped_column(String(40))  # overall_cme | ipo_annual | issuer | industry_group
    name: Mapped[str] = mapped_column(String(200))  # e.g. "All IPOs FY2027", issuer or group name, "*" = default
    limit_cr: Mapped[Decimal] = mapped_column(ExactDecimal)
    utilised_cr: Mapped[Decimal] = mapped_column(ExactDecimal)
    as_of: Mapped[str] = mapped_column(String(10))
    source: Mapped[str] = mapped_column(String(200))
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    supersedes_id: Mapped[str | None] = mapped_column(ForeignKey("capital_exposures.id"), nullable=True)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


# ---------------------------------------------------------------- exceptions


class ExceptionItem(Base):
    __tablename__ = "exceptions"
    __table_args__ = (UniqueConstraint("workspace_id", "fingerprint", name="uq_exception_fingerprint"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("ipo_workspaces.id", ondelete="CASCADE"), index=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(40))
    severity: Mapped[str] = mapped_column(String(20))  # critical | major | minor
    field_key: Mapped[str | None] = mapped_column(String(60), nullable=True)
    period: Mapped[str | None] = mapped_column(String(20), nullable=True)
    title: Mapped[str] = mapped_column(String(300))
    message: Mapped[str] = mapped_column(Text)
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="open")  # open | resolved | cleared
    resolution: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


# ---------------------------------------------------------------- notes, reports, templates


class ReportTemplate(Base):
    __tablename__ = "report_templates"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    kind: Mapped[str] = mapped_column(String(30))  # ic_note | ipo_working
    name: Mapped[str] = mapped_column(String(200))
    version: Mapped[int] = mapped_column(Integer, default=1)
    config: Mapped[dict] = mapped_column(JSON)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class IcNote(Base):
    """A versioned IC note draft. Edits and regeneration create new versions."""

    __tablename__ = "ic_notes"
    __table_args__ = (UniqueConstraint("workspace_id", "version", name="uq_ic_note_version"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("ipo_workspaces.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | in_review | approved | superseded
    sections: Mapped[list] = mapped_column(JSON)
    recommendation: Mapped[dict] = mapped_column(JSON, default=dict)  # human-entered fields only
    fingerprint: Mapped[str] = mapped_column(String(64))
    policy_id: Mapped[str | None] = mapped_column(ForeignKey("investment_policies.id"), nullable=True)
    template_id: Mapped[str | None] = mapped_column(ForeignKey("report_templates.id"), nullable=True)
    change_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    narrative_source: Mapped[str] = mapped_column(String(20), default="template")  # template | ai | mixed
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    submitted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    approved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    approval_note: Mapped[str | None] = mapped_column(Text, nullable=True)


class GeneratedReport(Base):
    __tablename__ = "generated_reports"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("ipo_workspaces.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(30))  # ipo_working | ic_note_docx | ic_note_pdf | exception_report | audit_trail
    version: Mapped[int] = mapped_column(Integer)
    ic_note_id: Mapped[str | None] = mapped_column(ForeignKey("ic_notes.id"), nullable=True)
    file_name: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(120))
    storage_key: Mapped[str] = mapped_column(String(500))
    fingerprint: Mapped[str] = mapped_column(String(64))
    confidentiality: Mapped[Confidentiality] = mapped_column(
        _enum(Confidentiality, "confidentiality"), default=Confidentiality.internal)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ReviewComment(Base):
    __tablename__ = "review_comments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("ipo_workspaces.id", ondelete="CASCADE"), index=True)
    entity_type: Mapped[str] = mapped_column(String(40))  # fact | metric | compliance | exception | ic_note
    entity_id: Mapped[str] = mapped_column(String(80))
    body: Mapped[str] = mapped_column(Text)
    author_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    author: Mapped[User] = relationship()


# ---------------------------------------------------------------- audit


class AuditEvent(Base):
    """Append-only audit log. Rows are never updated or deleted by the application."""

    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_entity", "entity_type", "entity_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    workspace_id: Mapped[str | None] = mapped_column(
        ForeignKey("ipo_workspaces.id", ondelete="SET NULL"), nullable=True, index=True
    )
    actor_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    actor_label: Mapped[str] = mapped_column(String(254))  # email or "system"
    action: Mapped[str] = mapped_column(String(80))
    entity_type: Mapped[str] = mapped_column(String(50))
    entity_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    before: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    after: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
