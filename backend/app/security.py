import hashlib
import secrets
from datetime import timedelta
from typing import Annotated

import jwt
from fastapi import Depends, Header, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from sqlalchemy import select
from sqlalchemy.orm import Session

from .core import aware, db_session, now, settings
from .models import AuditLog, Member, SessionToken, User, Workspace

DB = Annotated[Session, Depends(db_session)]
passwords = PasswordHash.recommended()
dummy_hash = passwords.hash("unused timing protection password")
bearer = HTTPBearer(auto_error=False)
COOKIE = "agentops_refresh"
AUTH_PATH = "/api/v1/auth"
REFRESH_SECONDS = 14 * 24 * 60 * 60


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def session_from_access(db, token):
    try:
        claims = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"],
                            audience="agentops", options={"require": ["exp", "sub", "sid"]})
        session = db.get(SessionToken, claims["sid"])
        if session and session.user_id == claims["sub"] and session.revoked_at is None and aware(session.expires_at) > now():
            return db.get(User, session.user_id)
    except (jwt.InvalidTokenError, TypeError, ValueError):
        pass
    raise HTTPException(401, "Session expired or invalid")


def current_user(db: DB, auth: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
    if auth is None:
        raise HTTPException(401, "Sign in to continue")
    return session_from_access(db, auth.credentials)


CurrentUser = Annotated[User, Depends(current_user)]


def access_workspace(db, user, workspace_id):
    member = db.scalar(select(Member).where(Member.workspace_id == workspace_id, Member.user_id == user.id))
    if member is None:
        raise HTTPException(404, "Workspace not found")
    return db.get(Workspace, workspace_id), member


def workspace_access(db: DB, user: CurrentUser, workspace_id: Annotated[str, Header(alias="X-Workspace-ID")]):
    return access_workspace(db, user, workspace_id)


WorkspaceAccess = Annotated[tuple, Depends(workspace_access)]


def can_write(access):
    if access[1].role not in {"owner", "editor"}:
        raise HTTPException(403, "Editor access required")
    return access[0]


def owner(access):
    if access[1].role != "owner":
        raise HTTPException(403, "Owner access required")
    return access[0]


def require_origin(request: Request):
    origin = request.headers.get("origin")
    approved = {item.strip() for item in settings.cors_origins.split(",") if item.strip()}
    direct = f"{request.url.scheme}://{request.url.netloc}"
    if origin and origin not in approved and origin != direct:
        raise HTTPException(403, "Origin is not allowed")


def refresh_record(db, request):
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    return db.scalar(select(SessionToken).where(SessionToken.digest == digest(token)).with_for_update())


def issue_session(db, response: Response, user):
    refresh = secrets.token_urlsafe(48)
    record = SessionToken(user_id=user.id, digest=digest(refresh), expires_at=now() + timedelta(seconds=REFRESH_SECONDS))
    db.add(record)
    db.flush()
    token = jwt.encode({"sub": user.id, "sid": record.id, "aud": "agentops", "iat": now(),
                        "exp": now() + timedelta(minutes=15)}, settings.jwt_secret, algorithm="HS256")
    db.commit()
    response.set_cookie(COOKIE, refresh, httponly=True, secure=settings.production, samesite="strict",
                        max_age=REFRESH_SECONDS, path=AUTH_PATH)
    return {"access_token": token, "user": public_user(user)}


def public_user(user):
    return {"id": user.id, "email": user.email, "name": user.name}


def audit(db, access, action, subject=""):
    workspace, member = access
    db.add(AuditLog(workspace_id=workspace.id, actor_id=member.user_id, action=action, subject=subject))


def scoped(db, cls, workspace_id, record_id):
    item = db.get(cls, record_id)
    if item is None or item.workspace_id != workspace_id:
        raise HTTPException(404, f"{cls.__name__} not found")
    return item
