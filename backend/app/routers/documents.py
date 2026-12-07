import shutil
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path

import pymupdf
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from database.connection import get_db
from app.files import FileRejected, checksum_and_size, detect_type, safe_file_name
from database.models import (
    Confidentiality,
    Document,
    DocumentPage,
    DocumentStatus,
    DocumentType,
    IpoWorkspace,
    JobStatus,
    ProcessingJob,
    Role,
    User,
    new_id,
)
from database.connection import utcnow
from app.domain.classify import DEFAULT_OWNER, classify, default_confidentiality
from app.processing.jobs import JobBusy, run_batch
from app.processing.parser import page_count
from app.routers.workspaces import detect_details, get_workspace_or_404
from app.services import enrich
from app.schemas import DocumentMeta, DocumentOut, DocumentUpdate, JobOut, PageDetail, PageSummary
from app.security import can_access, get_current_user, require_roles
from app.storage import StorageError, get_storage

router = APIRouter(tags=["documents"])
uploader = require_roles(Role.analyst, Role.reviewer)


def get_document_for(db: Session, document_id: str, user: User) -> Document:
    doc = db.get(Document, document_id)
    # Documents above the user's clearance are reported as not found, not as forbidden.
    if doc is None or not can_access(user, doc.confidentiality):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    return doc


@router.get("/api/workspaces/{workspace_id}/documents", response_model=list[DocumentOut])
def list_documents(workspace_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    get_workspace_or_404(db, workspace_id)
    docs = db.scalars(select(Document).where(Document.workspace_id == workspace_id).order_by(Document.ingested_at)).all()
    return [d for d in docs if can_access(user, d.confidentiality)]


@router.post("/api/workspaces/{workspace_id}/documents", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
def upload_document(
    workspace_id: str,
    request: Request,
    file: UploadFile = File(...),
    doc_type: DocumentType | None = Form(None),
    source_owner: str | None = Form(None),
    confidentiality: Confidentiality | None = Form(None),
    version_label: str = Form("v1"),
    document_date: date | None = Form(None),
    snapshot_retrieved_at: datetime | None = Form(None),
    user: User = Depends(uploader),
    db: Session = Depends(get_db),
):
    """Only the file is required. Type, owner and confidentiality are detected when not given."""
    settings = get_settings()
    ws = get_workspace_or_404(db, workspace_id)
    try:
        name = safe_file_name(file.filename or "")
    except FileRejected as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc))
    detected_type = doc_type or classify(name)
    conf = confidentiality or default_confidentiality(detected_type)
    if not can_access(user, conf):
        conf = user.clearance if confidentiality is None else conf
    retrieved = snapshot_retrieved_at
    if detected_type == DocumentType.market_snapshot and retrieved is None:
        if doc_type is not None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Market snapshots need a retrieval timestamp")
        retrieved = utcnow()  # auto-classified snapshot: upload time is the best known retrieval time; editable
    try:
        meta = DocumentMeta(
            doc_type=detected_type, source_owner=(source_owner or DEFAULT_OWNER[detected_type]).strip(),
            confidentiality=conf, version_label=version_label.strip() or "v1", document_date=document_date,
            snapshot_retrieved_at=retrieved,
        )
    except ValidationError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, exc.errors(include_url=False, include_context=False))

    if not can_access(user, meta.confidentiality):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot upload above your own clearance level")
    if meta.snapshot_retrieved_at is not None:
        if meta.snapshot_retrieved_at.tzinfo is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "snapshot_retrieved_at must include a timezone")
        meta.snapshot_retrieved_at = meta.snapshot_retrieved_at.astimezone(timezone.utc)

    try:
        content_type = detect_type(name, file.file.read(16))
        sha256, size = checksum_and_size(file.file, settings.max_upload_bytes)
    except FileRejected as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc))

    duplicate = db.scalar(select(Document).where(Document.workspace_id == ws.id, Document.sha256 == sha256))
    if duplicate:
        raise HTTPException(status.HTTP_409_CONFLICT, f"This exact file is already uploaded as {duplicate.file_name}")

    doc_id = new_id()
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp) / name
        with open(tmp_path, "wb") as out:
            shutil.copyfileobj(file.file, out, length=1024 * 1024)
        if content_type == "application/pdf":
            try:
                with pymupdf.open(tmp_path) as pdf:
                    if pdf.needs_pass:
                        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Password-protected PDFs are not supported")
            except pymupdf.FileDataError:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The PDF file is damaged or unreadable")
        pages = page_count(tmp_path, content_type)

        key = f"ipo-workspaces/{ws.id}/source-documents/{doc_id}/{name}"
        try:
            with open(tmp_path, "rb") as fh:
                get_storage().put(key, fh, content_type)
        except StorageError as exc:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Could not store the file: {exc}")

    doc = Document(
        id=doc_id, workspace_id=ws.id, doc_type=meta.doc_type, file_name=name, content_type=content_type,
        size_bytes=size, sha256=sha256, version_label=meta.version_label,
        document_date=meta.document_date.isoformat() if meta.document_date else None,
        source_owner=meta.source_owner, confidentiality=meta.confidentiality,
        snapshot_retrieved_at=meta.snapshot_retrieved_at, storage_key=key, page_count=pages, uploaded_by=user.id,
    )
    db.add(doc)
    audit.record(
        db, action="document_uploaded", entity_type="document", entity_id=doc.id, workspace_id=ws.id, actor=user,
        request=request, after={"file_name": name, "doc_type": meta.doc_type.value, "sha256": sha256,
                                "size_bytes": size, "pages": pages, "confidentiality": meta.confidentiality.value},
    )
    db.commit()
    return doc


@router.get("/api/documents/{document_id}", response_model=DocumentOut)
def get_document(document_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return get_document_for(db, document_id, user)


@router.patch("/api/documents/{document_id}", response_model=DocumentOut)
def update_document(document_id: str, body: DocumentUpdate, request: Request, user: User = Depends(uploader),
                    db: Session = Depends(get_db)):
    """Correct the detected classification. The stored file itself never changes."""
    doc = get_document_for(db, document_id, user)
    changes = body.model_dump(exclude_unset=True, exclude={"reason"})
    if "confidentiality" in changes and changes["confidentiality"] and not can_access(user, changes["confidentiality"]):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot set a level above your own clearance")
    if changes.get("snapshot_retrieved_at") is not None:
        if changes["snapshot_retrieved_at"].tzinfo is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "snapshot_retrieved_at must include a timezone")
        changes["snapshot_retrieved_at"] = changes["snapshot_retrieved_at"].astimezone(timezone.utc)
    if "document_date" in changes:
        changes["document_date"] = changes["document_date"].isoformat() if changes["document_date"] else None
    before, after = {}, {}
    for k, v in changes.items():
        if v is None and k not in ("document_date", "snapshot_retrieved_at"):
            continue
        old = getattr(doc, k)
        before[k] = old.value if hasattr(old, "value") else (old.isoformat() if hasattr(old, "isoformat") else old)
        setattr(doc, k, v)
        after[k] = v.value if hasattr(v, "value") else (v.isoformat() if hasattr(v, "isoformat") else v)
    audit.record(db, action="document_reclassified", entity_type="document", entity_id=doc.id,
                 workspace_id=doc.workspace_id, actor=user, request=request, before=before, after=after, reason=body.reason)
    if doc.status == DocumentStatus.parsed and ({"doc_type", "confidentiality"} & after.keys()):
        _start_enrich(db, doc)  # the type or level decides which readers apply; the browser picks the job up
    elif doc.status == DocumentStatus.parsed and after:
        _refresh(db, db.get(IpoWorkspace, doc.workspace_id), user, request)
    db.commit()
    return doc


def _refresh(db: Session, ws: IpoWorkspace, user: User, request: Request | None) -> None:
    """Metadata change only (dates, owner, version): rerun the fast deterministic extraction and the analysis."""
    from app.services.analysis import run_analysis
    from app.services.extract import run_deterministic

    detect_details(db, ws, user, request)
    summary = run_deterministic(db, ws, user)
    audit.record(db, action="extraction_run", entity_type="workspace", entity_id=ws.id, workspace_id=ws.id, actor=user,
                 request=request, after={"method": "tables + text rules", "facts_created": summary["facts_created"]})
    run_analysis(db, ws, user, request, trigger="document details changed")


def _start_enrich(db: Session, doc: Document) -> ProcessingJob:
    """After parsing: OCR tables, extraction, AI reading and analysis, one step per run-batch call."""
    db.execute(update(ProcessingJob).where(
        ProcessingJob.document_id == doc.id, ProcessingJob.job_type == "enrich",
        ProcessingJob.status.in_([JobStatus.pending, JobStatus.running]),
    ).values(status=JobStatus.failed, last_error="Replaced by a newer run").execution_options(synchronize_session=False))
    return enrich.create_job(db, doc)


@router.get("/api/documents/{document_id}/file")
def download_original(document_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    doc = get_document_for(db, document_id, user)
    path = get_storage().open_local_path(doc.storage_key)
    return FileResponse(path, media_type=doc.content_type, filename=doc.file_name)


@router.get("/api/documents/{document_id}/pages", response_model=list[PageSummary])
def list_pages(document_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    doc = get_document_for(db, document_id, user)
    return db.scalars(select(DocumentPage).where(DocumentPage.document_id == doc.id).order_by(DocumentPage.page_number)).all()


@router.get("/api/documents/{document_id}/pages/{page_number}", response_model=PageDetail)
def get_page(document_id: str, page_number: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    doc = get_document_for(db, document_id, user)
    page = db.scalar(select(DocumentPage).where(DocumentPage.document_id == doc.id, DocumentPage.page_number == page_number))
    if page is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Page not parsed yet")
    return page


@router.get("/api/documents/{document_id}/pages/{page_number}/image")
def page_image(document_id: str, page_number: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Rendered page image, used to show the original evidence next to extracted values."""
    doc = get_document_for(db, document_id, user)
    path = get_storage().open_local_path(doc.storage_key)
    if doc.content_type.startswith("image/"):
        if page_number != 1:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Page not found")
        return FileResponse(path, media_type=doc.content_type)
    if doc.content_type != "application/pdf" or not doc.page_count or not 1 <= page_number <= doc.page_count:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Page not found")
    with pymupdf.open(path) as pdf:
        png = pdf[page_number - 1].get_pixmap(dpi=110).tobytes("png")
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


# ---------------------------------------------------------------- processing jobs


@router.post("/api/documents/{document_id}/process", response_model=JobOut)
def start_processing(
    document_id: str, request: Request, user: User = Depends(uploader), db: Session = Depends(get_db)
):
    doc = get_document_for(db, document_id, user)
    if not doc.page_count:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "This file has no pages or sheets to parse")
    job = db.scalar(
        select(ProcessingJob)
        .where(ProcessingJob.document_id == doc.id, ProcessingJob.status != JobStatus.failed)
        .order_by(ProcessingJob.created_at.desc())
    )
    if job is None:
        job = ProcessingJob(document_id=doc.id, total_pages=doc.page_count)
        db.add(job)
        doc.status = DocumentStatus.processing
        db.flush()
        audit.record(db, action="processing_started", entity_type="document", entity_id=doc.id,
                     workspace_id=doc.workspace_id, actor=user, request=request)
        db.commit()
    elif job.job_type == "parse" and job.status == JobStatus.completed and doc.status != DocumentStatus.parsed:
        job = _start_enrich(db, doc)  # parsing finished but enrichment was never started
        db.commit()
        db.refresh(job)
    return job


@router.get("/api/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    job = db.get(ProcessingJob, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    get_document_for(db, job.document_id, user)
    return job


@router.post("/api/jobs/{job_id}/run-batch", response_model=JobOut)
def run_job_batch(job_id: str, user: User = Depends(uploader), db: Session = Depends(get_db)):
    job = db.get(ProcessingJob, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    doc = get_document_for(db, job.document_id, user)
    was_completed = job.status == JobStatus.completed
    try:
        if job.job_type == "enrich":
            return enrich.run_step(db, job, user)
        job = run_batch(db, job)
    except JobBusy as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
    db.refresh(doc)
    if not was_completed and job.status == JobStatus.completed and doc.status == DocumentStatus.parsed:
        # parsing done: hand the browser the enrichment job, so its run-batch loop simply continues
        job = _start_enrich(db, doc)
        db.commit()
        db.refresh(job)
    return job
