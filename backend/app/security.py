"""Authentication, sessions, CSRF protection and role checks.

Design:
- Passwords are hashed with Argon2id (pwdlib).
- Sessions are opaque random tokens kept in an HttpOnly cookie. Only their SHA-256
  hash is stored, so a database leak does not expose usable sessions. Sessions can be
  revoked immediately (logout, deactivation, password change).
- CSRF: double-submit token. A readable csrf cookie must be echoed in the X-CSRF-Token
  header on every state-changing request, and must match the hash stored with the session.
- There is no self-registration; an admin creates accounts.
- Repeated failed logins lock the account temporarily, and login attempts are
  rate-limited per client IP.
"""

import hashlib
import hmac
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta

from fastapi import Depends, HTTPException, Request, Response, status
from pwdlib import PasswordHash
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from database.connection import get_db, utcnow
from database.models import CONFIDENTIALITY_RANK, Confidentiality, Role, User, UserSession

password_hasher = PasswordHash.recommended()  # Argon2id
# Used to spend equal time when the email does not exist (prevents user enumeration by timing).
_DUMMY_HASH = password_hasher.hash("offernote-dummy-password-for-timing")

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    if password_hash is None:
        password_hasher.verify(password, _DUMMY_HASH)
        return False
    return password_hasher.verify(password, password_hash)


def validate_password_strength(password: str) -> None:
    settings = get_settings()
    problems = []
    if len(password) < settings.min_password_length:
        problems.append(f"at least {settings.min_password_length} characters")
    if not any(c.islower() for c in password) or not any(c.isupper() for c in password):
        problems.append("upper- and lower-case letters")
    if not any(c.isdigit() for c in password):
        problems.append("a digit")
    if problems:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Password needs " + ", ".join(problems))


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


# ---------------------------------------------------------------- rate limiting


class SlidingWindowLimiter:
    """In-memory limiter. Adequate for a single backend instance (Render Free)."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int, window_seconds: float = 60.0) -> bool:
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] > window_seconds:
                hits.popleft()
            if len(hits) >= limit:
                return False
            hits.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


login_limiter = SlidingWindowLimiter()


# ---------------------------------------------------------------- sessions


def create_session(db: Session, user: User, request: Request, response: Response) -> None:
    settings = get_settings()
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(32)
    expires = utcnow() + timedelta(hours=settings.session_hours)
    db.add(
        UserSession(
            user_id=user.id,
            token_hash=_sha256(token),
            csrf_hash=_sha256(csrf),
            expires_at=expires,
            ip_address=client_ip(request),
            user_agent=(request.headers.get("user-agent") or "")[:255],
        )
    )
    max_age = settings.session_hours * 3600
    response.set_cookie(
        settings.session_cookie_name, token, max_age=max_age, httponly=True,
        secure=settings.cookie_secure, samesite="lax", path="/",
    )
    response.set_cookie(
        settings.csrf_cookie_name, csrf, max_age=max_age, httponly=False,
        secure=settings.cookie_secure, samesite="lax", path="/",
    )


def clear_session_cookies(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(settings.session_cookie_name, path="/")
    response.delete_cookie(settings.csrf_cookie_name, path="/")


def revoke_user_sessions(db: Session, user_id: str, except_session_id: str | None = None) -> None:
    now = utcnow()
    sessions = db.scalars(
        select(UserSession).where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
    )
    for s in sessions:
        if s.id != except_session_id:
            s.revoked_at = now


def _load_session(request: Request, db: Session) -> UserSession | None:
    token = request.cookies.get(get_settings().session_cookie_name)
    if not token:
        return None
    session = db.scalar(select(UserSession).where(UserSession.token_hash == _sha256(token)))
    if session is None or session.revoked_at is not None or session.expires_at <= utcnow():
        return None
    if not session.user.is_active:
        return None
    return session


def get_current_session(request: Request, db: Session = Depends(get_db)) -> UserSession:
    session = _load_session(request, db)
    if session is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")

    if request.method in UNSAFE_METHODS:
        header = request.headers.get("x-csrf-token", "")
        cookie = request.cookies.get(get_settings().csrf_cookie_name, "")
        if not header or not hmac.compare_digest(header, cookie) or not hmac.compare_digest(
            _sha256(header), session.csrf_hash
        ):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "CSRF check failed")

    request.state.user = session.user
    return session


def get_current_user(session: UserSession = Depends(get_current_session)) -> User:
    return session.user


def require_roles(*roles: Role):
    allowed = set(roles) | {Role.admin}

    def checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Your role does not allow this action")
        return user

    return checker


def can_access(user: User, level: Confidentiality) -> bool:
    return CONFIDENTIALITY_RANK[user.clearance] >= CONFIDENTIALITY_RANK[level]


def is_locked(user: User, now: datetime) -> bool:
    return user.locked_until is not None and user.locked_until > now
