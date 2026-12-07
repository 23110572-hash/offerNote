"""User administration (admin only). There is no public sign-up."""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import audit
from database.connection import get_db
from database.models import Role, User
from app.schemas import UserCreate, UserOut, UserUpdate
from app.security import hash_password, require_roles, revoke_user_sessions, validate_password_strength

router = APIRouter(prefix="/api/users", tags=["users"])
admin_only = require_roles(Role.admin)


@router.get("", response_model=list[UserOut])
def list_users(_: User = Depends(admin_only), db: Session = Depends(get_db)):
    return db.scalars(select(User).order_by(User.created_at)).all()


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(body: UserCreate, request: Request, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    validate_password_strength(body.password)
    email = body.email.lower()
    if db.scalar(select(User).where(func.lower(User.email) == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "A user with this email already exists")
    user = User(
        email=email, full_name=body.full_name.strip(), password_hash=hash_password(body.password),
        role=body.role, clearance=body.clearance,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "A user with this email already exists")
    audit.record(
        db, action="user_created", entity_type="user", entity_id=user.id, actor=admin, request=request,
        after={"email": user.email, "role": user.role.value, "clearance": user.clearance.value},
    )
    db.commit()
    return user


@router.patch("/{user_id}", response_model=UserOut)
def update_user(
    user_id: str, body: UserUpdate, request: Request, admin: User = Depends(admin_only), db: Session = Depends(get_db)
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    changes = body.model_dump(exclude_unset=True)
    if user.id == admin.id and (changes.get("is_active") is False or changes.get("role", Role.admin) != Role.admin):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot deactivate or demote your own account")
    before = {k: getattr(user, k).value if hasattr(getattr(user, k), "value") else getattr(user, k) for k in changes}
    for k, v in changes.items():
        setattr(user, k, v)
    if changes.get("is_active") is False or "role" in changes or "clearance" in changes:
        revoke_user_sessions(db, user.id)  # permissions changed: force a fresh login
    after = {k: v.value if hasattr(v, "value") else v for k, v in changes.items()}
    audit.record(db, action="user_updated", entity_type="user", entity_id=user.id, actor=admin,
                 request=request, before=before, after=after)
    db.commit()
    return user
