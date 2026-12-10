import re
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .core import aware, now
from .models import Member, User, Workspace
from .schemas import Input, Name
from .security import (AUTH_PATH, COOKIE, CurrentUser, DB, WorkspaceAccess, audit, dummy_hash, issue_session,
                       owner, passwords, public_user, refresh_record, require_origin)

router = APIRouter()


class Login(Input):
    email: str = Field(max_length=254)
    password: str = Field(min_length=1, max_length=128)


class Registration(Login):
    name: Name
    password: str = Field(min_length=10, max_length=128)


class Profile(Input):
    name: Name


class WorkspaceInput(Input):
    name: Name
    demo: bool = False


class MemberInput(Input):
    email: str = Field(max_length=254)
    role: Literal["editor", "viewer"]


@router.post("/auth/register", status_code=201)
def register(body: Registration, request: Request, response: Response, db: DB):
    require_origin(request)
    email = body.email.lower()
    if re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) is None:
        raise HTTPException(422, "Enter a valid email")
    user = User(name=body.name, email=email, password_hash=passwords.hash(body.password))
    workspace = Workspace(name=f"{body.name[:75]}'s workspace", demo=False)
    db.add_all([user, workspace])
    try:
        db.flush()
    except IntegrityError:
        raise HTTPException(409, "Email is already registered") from None
    db.add(Member(workspace_id=workspace.id, user_id=user.id, role="owner"))
    return issue_session(db, response, user)


@router.post("/auth/login")
def login(body: Login, request: Request, response: Response, db: DB):
    require_origin(request)
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if not passwords.verify(body.password, user.password_hash if user else dummy_hash) or not user:
        raise HTTPException(401, "Invalid email or password")
    return issue_session(db, response, user)


@router.post("/auth/refresh")
def refresh(request: Request, response: Response, db: DB):
    require_origin(request)
    record = refresh_record(db, request)
    if not record or record.revoked_at or aware(record.expires_at) <= now():
        raise HTTPException(401, "Session expired")
    record.revoked_at = now()
    return issue_session(db, response, db.get(User, record.user_id))


@router.post("/auth/logout", status_code=204)
def logout(request: Request, db: DB):
    require_origin(request)
    record = refresh_record(db, request)
    if record and record.revoked_at is None:
        record.revoked_at = now()
        db.commit()
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, path=AUTH_PATH)
    return response


@router.get("/profile")
def profile(user: CurrentUser):
    return public_user(user)


@router.patch("/profile")
def update_profile(body: Profile, db: DB, user: CurrentUser):
    user.name = body.name
    db.commit()
    return public_user(user)


def public_workspace(workspace, member):
    return {"id": workspace.id, "name": workspace.name, "demo": workspace.demo, "role": member.role}


@router.get("/workspaces")
def workspaces(db: DB, user: CurrentUser):
    rows = db.execute(select(Workspace, Member).join(Member, Member.workspace_id == Workspace.id)
                      .where(Member.user_id == user.id).order_by(Workspace.created_at))
    return [public_workspace(workspace, member) for workspace, member in rows]


@router.post("/workspaces", status_code=201)
def create_workspace(body: WorkspaceInput, db: DB, user: CurrentUser):
    workspace = Workspace(**body.model_dump())
    db.add(workspace)
    db.flush()
    member = Member(workspace_id=workspace.id, user_id=user.id, role="owner")
    db.add(member)
    if workspace.demo:
        from .demo import seed_demo
        seed_demo(db, workspace)
    audit(db, (workspace, member), "workspace.created", workspace.id)
    db.commit()
    return public_workspace(workspace, member)


@router.patch("/workspaces/current")
def rename_workspace(body: Profile, db: DB, access: WorkspaceAccess):
    workspace = owner(access)
    workspace.name = body.name
    audit(db, access, "workspace.renamed", workspace.id)
    db.commit()
    return public_workspace(*access)


@router.get("/workspaces/members")
def members(db: DB, access: WorkspaceAccess):
    rows = db.execute(select(User, Member).join(Member, Member.user_id == User.id)
                      .where(Member.workspace_id == access[0].id))
    return [{**public_user(user), "role": member.role} for user, member in rows]


@router.put("/workspaces/members")
def set_member(body: MemberInput, db: DB, access: WorkspaceAccess):
    workspace = owner(access)
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None:
        raise HTTPException(404, "No registered account with that email")
    member = db.scalar(select(Member).where(Member.workspace_id == workspace.id, Member.user_id == user.id))
    if member and member.role == "owner":
        raise HTTPException(409, "Owner role cannot be changed")
    if member:
        member.role = body.role
    else:
        db.add(Member(workspace_id=workspace.id, user_id=user.id, role=body.role))
    audit(db, access, "member.role_changed", user.id)
    db.commit()
    return {**public_user(user), "role": body.role}


@router.delete("/workspaces/members/{user_id}", status_code=204)
def remove_member(user_id: str, db: DB, access: WorkspaceAccess):
    workspace = owner(access)
    member = db.scalar(select(Member).where(Member.workspace_id == workspace.id, Member.user_id == user_id))
    if not member or member.role == "owner":
        raise HTTPException(404, "Removable member not found")
    db.delete(member)
    audit(db, access, "member.removed", user_id)
    db.commit()
