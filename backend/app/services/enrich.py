"""Enrichment job: everything after a document is parsed, one short step per request.

Steps, in order:
  ocr      OCR table reading of the section-map pages, in batches (submit, then collect)
  extract  issuer detection and deterministic extraction from digital and OCR tables
  llm      each AI group that applies to the document type
  gaps     AI reads the restated statements for mandatory financial values still missing
  analyse  reconciliation, calculations, policy checks and exceptions

The job stores its step list and cursor, so it resumes after an interruption and never
repeats a step that finished. A failed OCR or AI step is recorded and skipped; it never
blocks the remaining steps, and the values it would have read stay missing for review.
"""

import copy
import time
from types import SimpleNamespace

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from app.domain import extraction as ex
from app.domain.sections import section_map
from app.llm import default_llm
from app.processing import ocr_tables
from app.storage import get_storage
from database.connection import utcnow
from database.models import (
    Document, DocumentPage, DocumentStatus, ExtractedFact, FactMethod, FactStatus, IpoWorkspace, JobStatus,
    ProcessingJob, User, new_id,
)

OCR_DOC_TYPES = {"rhp", "exchange_issue_info", "price_band_ad", "rating_rationale", "anchor_allocation", "market_snapshot"}
COLLECT_WAIT_SECONDS = 45  # each web request stays well inside the 120 s proxy limit
OCR_GIVE_UP_SECONDS = 20 * 60


def plan(db: Session, doc: Document) -> list[dict]:
    from app.services.extract import llm_allowed

    s = get_settings()
    steps: list[dict] = []
    external = llm_allowed(doc)
    if doc.content_type == "application/pdf" and s.ocr_enabled and external and doc.doc_type.value in OCR_DOC_TYPES:
        pages = list(db.scalars(select(DocumentPage).where(DocumentPage.document_id == doc.id)))
        sections = section_map(pages)
        chosen = ocr_tables.select_ocr_pages(sections, {p.page_number: p.text for p in pages})
        steps += [{"kind": "ocr", "pages": b} for b in ocr_tables.batches(chosen)]
    steps.append({"kind": "extract"})
    if external and default_llm() is not None:
        steps += [{"kind": "llm", "group": g.key} for g in ex.LLM_GROUPS if doc.doc_type in g.doc_types]
        if doc.doc_type.value == "rhp":
            steps.append({"kind": "gaps"})
    steps.append({"kind": "analyse"})
    return steps


def create_job(db: Session, doc: Document) -> ProcessingJob:
    steps = plan(db, doc)
    job = ProcessingJob(document_id=doc.id, job_type="enrich", total_pages=len(steps), next_page=1,
                        state={"steps": steps, "errors": []})
    db.add(job)
    doc.status = DocumentStatus.processing
    db.flush()
    return job


def _pages(db: Session, doc: Document) -> list[DocumentPage]:
    return list(db.scalars(select(DocumentPage).where(DocumentPage.document_id == doc.id).order_by(DocumentPage.page_number)))


def _ocr_step(db: Session, doc: Document, steps: list[dict], i: int) -> bool:
    """True when the step finished. The first call submits every OCR batch so they run in parallel."""
    step = steps[i]
    if not step.get("job_id"):
        path = get_storage().open_local_path(doc.storage_key)
        step["job_id"], step["submitted_at"] = ocr_tables.submit(path, step["pages"]), time.time()
        for other in steps[i + 1:]:
            if other["kind"] == "ocr" and not other.get("job_id"):
                try:
                    other["job_id"], other["submitted_at"] = ocr_tables.submit(path, other["pages"]), time.time()
                except Exception:  # provider busy: this batch is submitted when its own turn comes
                    break
        return False
    if time.time() - step.get("submitted_at", time.time()) > OCR_GIVE_UP_SECONDS:
        raise TimeoutError(f"OCR batch did not finish within {OCR_GIVE_UP_SECONDS // 60} minutes")
    deadline = time.monotonic() + COLLECT_WAIT_SECONDS
    while True:
        tables = ocr_tables.collect(step["job_id"], step["pages"])
        if tables is not None:
            break
        if time.monotonic() > deadline:
            return False
        time.sleep(3)
    for page in db.scalars(select(DocumentPage).where(DocumentPage.document_id == doc.id,
                                                      DocumentPage.page_number.in_(step["pages"]))):
        kept = [t for t in (page.tables or []) if t.get("reader") != "ocr"]
        page.tables = kept + tables.get(page.page_number, [])
        page.table_count = len(page.tables)
    return True


def _llm_step(db: Session, ws: IpoWorkspace, doc: Document, group: ex.LlmGroup, user: User | None,
              fields: tuple[str, ...] | None = None, extra: str = "") -> int:
    from app.services.extract import _reviewed_signatures, _signature, _to_fact

    pages = _pages(db, doc)
    chosen = ex.select_pages(group, pages)
    if not chosen:
        return 0
    llm = default_llm()
    system, user_msg = ex.build_prompt(group, chosen, doc, fields, extra)
    keys = fields or group.fields
    spec = SimpleNamespace(fields=keys) if fields else group
    verified = ex.verify_llm_facts(spec, llm(system, user_msg), chosen)
    if not verified:  # an empty or malformed answer happens now and then; one more call settles it
        verified = ex.verify_llm_facts(spec, llm(system, user_msg), chosen)
    db.execute(update(ExtractedFact).where(
        ExtractedFact.document_id == doc.id, ExtractedFact.is_current.is_(True), ExtractedFact.method == FactMethod.llm,
        ExtractedFact.status.in_([FactStatus.extracted, FactStatus.needs_review]), ExtractedFact.field_key.in_(keys),
    ).values(is_current=False, status=FactStatus.superseded).execution_options(synchronize_session=False))
    reviewed, run_id, created = _reviewed_signatures(db, ws.id), new_id(), 0
    for c in verified:
        if _signature(c.field_key, c.period, doc.id, c.page, c.raw_value) not in reviewed:
            db.add(_to_fact(c, ws.id, doc, run_id, user))
            created += 1
    return created


def _gaps_step(db: Session, ws: IpoWorkspace, doc: Document, user: User | None) -> int:
    facts = db.scalars(select(ExtractedFact).where(ExtractedFact.document_id == doc.id, ExtractedFact.is_current.is_(True)))
    cands = [SimpleNamespace(field_key=f.field_key, period=f.period, value_num=f.value_num) for f in facts]
    years = ex.fiscal_years_in(cands)
    gaps = ex.missing_periodic(cands, years) if years else ()
    if not gaps:
        return 0
    return _llm_step(db, ws, doc, ex.GAP_GROUP, user, gaps, f"Only these fiscal years are needed: {', '.join(years)}.")


def run_step(db: Session, job: ProcessingJob, user: User | None) -> ProcessingJob:
    """Run the next step under the job lock, save the cursor and commit."""
    from app.processing.jobs import JobBusy, _acquire

    if job.status in (JobStatus.completed, JobStatus.failed):
        return job
    if not _acquire(db, job):
        raise JobBusy("This job is already being processed")
    try:
        _run_one(db, job, user)
    finally:
        job = db.get(ProcessingJob, job.id)
        job.locked_until = None
        db.commit()
    db.refresh(job)
    return job


def _run_one(db: Session, job: ProcessingJob, user: User | None) -> None:
    from app.routers.workspaces import detect_details
    from app.services.analysis import run_analysis
    from app.services.extract import run_deterministic

    doc = db.get(Document, job.document_id)
    ws = db.get(IpoWorkspace, doc.workspace_id)
    state = copy.deepcopy(job.state or {"steps": [], "errors": []})
    steps, i = state["steps"], job.next_page - 1
    done = True
    if i < len(steps):
        step = steps[i]
        try:
            if step["kind"] == "ocr":
                done = _ocr_step(db, doc, steps, i)
            elif step["kind"] == "extract":
                # extraction reads parsed documents; the status returns to processing until the job ends
                doc.status = DocumentStatus.parsed
                db.flush()
                detect_details(db, ws, user)
                step["facts"] = run_deterministic(db, ws, user)["facts_created"]
                doc.status = DocumentStatus.processing
            elif step["kind"] == "llm":
                step["facts"] = _llm_step(db, ws, doc, ex.GROUPS_BY_KEY[step["group"]], user)
            elif step["kind"] == "gaps":
                step["facts"] = _gaps_step(db, ws, doc, user)
            elif step["kind"] == "analyse":
                doc.status = DocumentStatus.parsed
                db.flush()
                run_analysis(db, ws, user, None, trigger="document processed")
                audit.record(db, action="extraction_run", entity_type="document", entity_id=doc.id, workspace_id=ws.id,
                             actor=user, after={
                                 "document": doc.file_name,
                                 "readers": sorted({s["kind"] for s in steps} - {"analyse"}),
                                 "ocr_pages": sum(len(s.get("pages", [])) for s in steps
                                                  if s.get("done_at") and not s.get("failed")),
                                 "facts": sum(s.get("facts", 0) for s in steps),
                                 "skipped_steps": len(state["errors"])})
        except Exception as exc:  # the step is recorded and skipped; later steps still run
            db.rollback()
            job = db.get(ProcessingJob, job.id)
            doc = db.get(Document, job.document_id)
            message = f"{step['kind']} {step.get('group', '')}".strip() + f": {type(exc).__name__}: {exc}"
            state["errors"].append(message[:400])
            job.last_error = state["errors"][-1]
            step["failed"] = True
            done = True
        if done:
            step["done_at"] = time.time()
    job.state = state
    if done:
        job.next_page = i + 2
    if job.next_page > len(steps):
        job.status, job.completed_at = JobStatus.completed, utcnow()
        doc.status = DocumentStatus.parsed
    db.flush()
