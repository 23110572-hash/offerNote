import re

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from database.connection import get_db
from database.models import AuditEvent, Document, IpoWorkspace, IssueType, Role, User
from app.schemas import AuditOut, WorkspaceCreate, WorkspaceOut, WorkspaceUpdate
from app.security import get_current_user, require_roles

router = APIRouter(prefix="/api/workspaces", tags=["workspaces"])


def get_workspace_or_404(db: Session, workspace_id: str) -> IpoWorkspace:
    ws = db.get(IpoWorkspace, workspace_id)
    if ws is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Workspace not found")
    return ws


def _out(ws: IpoWorkspace, count: int) -> WorkspaceOut:
    return WorkspaceOut.model_validate(ws).model_copy(update={"document_count": count})


@router.get("", response_model=list[WorkspaceOut])
def list_workspaces(_: User = Depends(get_current_user), db: Session = Depends(get_db)):
    counts = dict(db.execute(select(Document.workspace_id, func.count()).group_by(Document.workspace_id)).all())
    rows = db.scalars(select(IpoWorkspace).order_by(IpoWorkspace.updated_at.desc())).all()
    return [_out(ws, counts.get(ws.id, 0)) for ws in rows]


@router.post("", response_model=WorkspaceOut, status_code=status.HTTP_201_CREATED)
def create_workspace(
    body: WorkspaceCreate,
    request: Request,
    user: User = Depends(require_roles(Role.analyst)),
    db: Session = Depends(get_db),
):
    name = body.name.strip()
    manual = bool(body.issuer_name or body.issue_type)
    ws = IpoWorkspace(
        name=name,
        # placeholder until the RHP is parsed; replaced automatically by detect_details()
        issuer_name=(body.issuer_name or "").strip() or re.sub(r"\s+ipo$", "", name, flags=re.I).strip() or name,
        issue_type=body.issue_type or IssueType.mainboard,
        details_source="manual" if manual else "auto",
        created_by=user.id,
    )
    db.add(ws)
    db.flush()
    audit.record(db, action="workspace_created", entity_type="workspace", entity_id=ws.id, workspace_id=ws.id,
                 actor=user, request=request, after=body.model_dump(mode="json"))
    db.commit()
    return _out(ws, 0)


@router.patch("/{workspace_id}", response_model=WorkspaceOut)
def update_workspace(
    workspace_id: str, body: WorkspaceUpdate, request: Request,
    user: User = Depends(require_roles(Role.analyst, Role.reviewer)), db: Session = Depends(get_db),
):
    ws = get_workspace_or_404(db, workspace_id)
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    before = {k: getattr(ws, k).value if hasattr(getattr(ws, k), "value") else getattr(ws, k) for k in changes}
    for k, v in changes.items():
        setattr(ws, k, v.strip() if isinstance(v, str) else v)
    if "issuer_name" in changes or "issue_type" in changes:
        ws.details_source = "manual"
    audit.record(db, action="workspace_updated", entity_type="workspace", entity_id=ws.id, workspace_id=ws.id, actor=user,
                 request=request, before=before, after={k: v.value if hasattr(v, "value") else v for k, v in changes.items()})
    db.commit()
    count = db.scalar(select(func.count()).select_from(Document).where(Document.workspace_id == ws.id))
    return _out(ws, count or 0)


def detect_details(db: Session, ws: IpoWorkspace, user: User | None, request: Request | None = None) -> bool:
    """Fill issuer name and issue type from the parsed RHP (only while they are still automatic)."""
    from app.domain.classify import detect_issue_type, detect_issuer
    from database.models import DocumentPage, DocumentStatus, DocumentType

    if ws.details_source != "auto":
        return False
    rhp = db.scalar(select(Document).where(Document.workspace_id == ws.id, Document.doc_type == DocumentType.rhp,
                                           Document.status == DocumentStatus.parsed).order_by(Document.ingested_at))
    if rhp is None:
        return False
    pages = [(p.page_number, p.text) for p in db.scalars(
        select(DocumentPage).where(DocumentPage.document_id == rhp.id, DocumentPage.page_number <= 12)
        .order_by(DocumentPage.page_number))]
    before = {"issuer_name": ws.issuer_name, "issue_type": ws.issue_type.value}
    found = detect_issuer(pages)
    kind, kind_page, _ = detect_issue_type(pages)
    if found:
        ws.issuer_name = found[0]
    ws.issue_type = IssueType(kind)
    after = {"issuer_name": ws.issuer_name, "issue_type": ws.issue_type.value,
             "source": f"{rhp.file_name} p.{found[1] if found else kind_page}"}
    if before != {"issuer_name": ws.issuer_name, "issue_type": ws.issue_type.value}:
        audit.record(db, action="workspace_details_detected", entity_type="workspace", entity_id=ws.id, workspace_id=ws.id,
                     actor=user, request=request, before=before, after=after)
    return True


@router.get("/{workspace_id}", response_model=WorkspaceOut)
def get_workspace(workspace_id: str, _: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ws = get_workspace_or_404(db, workspace_id)
    count = db.scalar(select(func.count()).select_from(Document).where(Document.workspace_id == ws.id))
    return _out(ws, count or 0)


@router.get("/{workspace_id}/audit", response_model=list[AuditOut])
def workspace_audit(
    workspace_id: str,
    limit: int = Query(200, ge=1, le=1000),
    _: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    get_workspace_or_404(db, workspace_id)
    return db.scalars(
        select(AuditEvent).where(AuditEvent.workspace_id == workspace_id).order_by(AuditEvent.created_at.desc()).limit(limit)
    ).all()
