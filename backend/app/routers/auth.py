from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from database.connection import get_db, utcnow
from database.models import User, UserSession
from app.schemas import ChangePasswordIn, LoginIn, UserOut
from app.security import (
    clear_session_cookies,
    client_ip,
    create_session,
    get_current_session,
    get_current_user,
    hash_password,
    is_locked,
    login_limiter,
    revoke_user_sessions,
    validate_password_strength,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])

INVALID = "Invalid email or password"


@router.post("/login", response_model=UserOut)
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    settings = get_settings()
    if not login_limiter.allow(f"login:{client_ip(request)}", settings.login_rate_limit_per_minute):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many login attempts; try again in a minute")

    email = body.email.lower()
    user = db.scalar(select(User).where(func.lower(User.email) == email))
    now = utcnow()

    if user is not None and is_locked(user, now):
        verify_password(body.password, None)  # equal timing
        raise HTTPException(status.HTTP_423_LOCKED, "Account temporarily locked after repeated failed logins")

    ok = verify_password(body.password, user.password_hash if user else None)
    if not ok or user is None or not user.is_active:
        if user is not None:
            user.failed_login_count += 1
            if user.failed_login_count >= settings.max_failed_logins:
                user.locked_until = now + timedelta(minutes=settings.lockout_minutes)
                user.failed_login_count = 0
                audit.record(db, action="account_locked", entity_type="user", entity_id=user.id, request=request)
            audit.record(db, action="login_failed", entity_type="user", entity_id=user.id, request=request)
            db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, INVALID)

    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now
    create_session(db, user, request, response)
    audit.record(db, action="login", entity_type="user", entity_id=user.id, actor=user, request=request)
    db.commit()
    return user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    response: Response,
    session: UserSession = Depends(get_current_session),
    db: Session = Depends(get_db),
):
    session.revoked_at = utcnow()
    audit.record(db, action="logout", entity_type="user", entity_id=session.user_id, actor=session.user, request=request)
    db.commit()
    clear_session_cookies(response)


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    body: ChangePasswordIn,
    request: Request,
    session: UserSession = Depends(get_current_session),
    db: Session = Depends(get_db),
):
    user = session.user
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect")
    validate_password_strength(body.new_password)
    user.password_hash = hash_password(body.new_password)
    revoke_user_sessions(db, user.id, except_session_id=session.id)
    audit.record(db, action="password_changed", entity_type="user", entity_id=user.id, actor=user, request=request)
    db.commit()
