"""Request and response models (validated at the API boundary)."""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from database.models import (
    Confidentiality,
    DocumentStatus,
    DocumentType,
    IssueType,
    JobStatus,
    Role,
    TextSource,
    WorkspaceStatus,
)


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------- auth & users


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class UserOut(ORM):
    id: str
    email: str
    full_name: str
    role: Role
    clearance: Confidentiality
    is_active: bool
    last_login_at: datetime | None
    created_at: datetime


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=1, max_length=256)
    role: Role = Role.analyst
    clearance: Confidentiality = Confidentiality.internal


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    role: Role | None = None
    clearance: Confidentiality | None = None
    is_active: bool | None = None


# ---------------------------------------------------------------- workspaces


class WorkspaceCreate(BaseModel):
    """Only the IPO name is needed; issuer name and issue type are detected from the RHP."""

    name: str = Field(min_length=1, max_length=200)
    issuer_name: str | None = Field(default=None, max_length=200)
    issue_type: IssueType | None = None


class WorkspaceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    issuer_name: str | None = Field(default=None, min_length=1, max_length=200)
    issue_type: IssueType | None = None


class WorkspaceOut(ORM):
    id: str
    name: str
    issuer_name: str
    issue_type: IssueType
    details_source: str
    status: WorkspaceStatus
    created_by: str
    created_at: datetime
    updated_at: datetime
    document_count: int = 0


# ---------------------------------------------------------------- documents & processing


class DocumentMeta(BaseModel):
    """Metadata supplied with an upload (sent as multipart form fields)."""

    doc_type: DocumentType
    source_owner: str = Field(min_length=1, max_length=200)
    confidentiality: Confidentiality
    version_label: str = Field(default="v1", min_length=1, max_length=100)
    document_date: date | None = None
    snapshot_retrieved_at: datetime | None = None


class DocumentUpdate(BaseModel):
    doc_type: DocumentType | None = None
    source_owner: str | None = Field(default=None, min_length=1, max_length=200)
    confidentiality: Confidentiality | None = None
    version_label: str | None = Field(default=None, min_length=1, max_length=100)
    document_date: date | None = None
    snapshot_retrieved_at: datetime | None = None
    reason: str | None = Field(default=None, max_length=1000)


class DocumentOut(ORM):
    id: str
    workspace_id: str
    doc_type: DocumentType
    file_name: str
    content_type: str
    size_bytes: int
    sha256: str
    version_label: str
    document_date: str | None
    source_owner: str
    confidentiality: Confidentiality
    snapshot_retrieved_at: datetime | None
    page_count: int | None
    status: DocumentStatus
    uploaded_by: str
    ingested_at: datetime


class PageSummary(ORM):
    page_number: int
    text_source: TextSource
    char_count: int
    table_count: int
    ocr_confidence: float | None


class PageDetail(PageSummary):
    text: str
    tables: list | None
    width: float | None
    height: float | None


class JobOut(ORM):
    id: str
    document_id: str
    job_type: str
    stage: str
    status: JobStatus
    next_page: int
    total_pages: int
    attempts: int
    last_error: str | None
    updated_at: datetime
    completed_at: datetime | None


# ---------------------------------------------------------------- audit


class AuditOut(ORM):
    id: str
    workspace_id: str | None
    actor_label: str
    action: str
    entity_type: str
    entity_id: str | None
    before: dict | None
    after: dict | None
    reason: str | None
    created_at: datetime
