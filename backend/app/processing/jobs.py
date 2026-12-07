"""Resumable, idempotent batch processing.

Render Free has no background workers and can restart at any time, so each request
processes one bounded batch and saves a cursor. The frontend calls run-batch repeatedly
until the job completes; after a restart, processing resumes from the saved cursor.
A short database lock prevents two requests from processing the same job at once.
"""

from datetime import timedelta

from sqlalchemy import delete, or_, update
from sqlalchemy.orm import Session

from app.config import get_settings
from database.connection import utcnow
from database.models import (
    CONFIDENTIALITY_RANK,
    Confidentiality,
    Document,
    DocumentPage,
    DocumentStatus,
    JobStatus,
    ProcessingJob,
)
from app.processing.parser import (
    DOCX,
    XLSX,
    OcrFn,
    default_ocr,
    parse_docx,
    parse_image,
    parse_pdf_pages,
    parse_xlsx,
)
from app.storage import get_storage

LOCK_SECONDS = 300
MAX_ATTEMPTS = 3


class JobBusy(RuntimeError):
    pass


def _acquire(db: Session, job: ProcessingJob) -> bool:
    now = utcnow()
    result = db.execute(
        update(ProcessingJob)
        .where(
            ProcessingJob.id == job.id,
            ProcessingJob.status.in_([JobStatus.pending, JobStatus.running]),
            or_(ProcessingJob.locked_until.is_(None), ProcessingJob.locked_until < now),
        )
        .values(locked_until=now + timedelta(seconds=LOCK_SECONDS), status=JobStatus.running)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    db.refresh(job)
    return result.rowcount == 1


def run_batch(db: Session, job: ProcessingJob, ocr: OcrFn | None = None) -> ProcessingJob:
    if job.status in (JobStatus.completed, JobStatus.failed):
        return job
    if not _acquire(db, job):
        raise JobBusy("This job is already being processed")

    document = db.get(Document, job.document_id)
    settings = get_settings()
    ocr = ocr if ocr is not None else default_ocr()
    allowed = Confidentiality(settings.external_processing_max_level)
    if CONFIDENTIALITY_RANK[document.confidentiality] > CONFIDENTIALITY_RANK[allowed]:
        ocr = None  # never send this document to an external provider; scanned pages stay pending_ocr
    first = job.next_page
    last = min(first + settings.pages_per_batch - 1, job.total_pages)

    ocr_errors: list[str] = []
    try:
        path = get_storage().open_local_path(document.storage_key)
        if document.content_type == "application/pdf":
            pages = parse_pdf_pages(path, first, last, ocr, ocr_errors)
        elif document.content_type == XLSX:
            pages = parse_xlsx(path, first, last)
        elif document.content_type == DOCX:
            pages = parse_docx(path)
        else:
            pages = parse_image(path, ocr, ocr_errors)

        # Idempotent: replace any rows left by an interrupted earlier attempt.
        db.execute(
            delete(DocumentPage).where(
                DocumentPage.document_id == document.id,
                DocumentPage.page_number.between(first, last),
            )
        )
        for p in pages:
            db.add(
                DocumentPage(
                    document_id=document.id,
                    page_number=p.page_number,
                    text_source=p.text_source,
                    text=p.text,
                    char_count=len(p.text),
                    table_count=len(p.tables),
                    tables=p.tables or None,
                    ocr_confidence=p.ocr_confidence,
                    width=p.width,
                    height=p.height,
                )
            )
        job.next_page = last + 1
        # OCR problems are reported but do not stop the document; affected pages stay "pending_ocr".
        job.last_error = f"OCR failed on {len(ocr_errors)} page(s): {ocr_errors[0]}" if ocr_errors else (
            job.last_error if job.last_error and job.last_error.startswith("OCR failed") else None)
        if job.next_page > job.total_pages:
            job.status = JobStatus.completed
            job.completed_at = utcnow()
            document.status = DocumentStatus.parsed
        else:
            document.status = DocumentStatus.processing
    except Exception as exc:  # recorded on the job; the batch can be retried
        db.rollback()
        job = db.get(ProcessingJob, job.id)
        document = db.get(Document, job.document_id)
        job.attempts += 1
        job.last_error = f"{type(exc).__name__}: {exc}"[:2000]
        if job.attempts >= MAX_ATTEMPTS:
            job.status = JobStatus.failed
            document.status = DocumentStatus.failed
    finally:
        job.locked_until = None
        db.commit()
    db.refresh(job)
    return job
