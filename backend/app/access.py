"""Authorization is enforced again on every call, including after a role change."""

import asyncio
import hashlib
import os
import secrets
from dataclasses import dataclass
from datetime import UTC, timedelta
from typing import Annotated, Any

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import SecretStr
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .contracts import Credentials, KeyCreate, PasswordEdit, UserCreate, UserEdit
from .db import ApiKey, Audit, Backend, Login, Model, Revision, Usage, User, utcnow
from .runtime import Runtime, runtime

api = APIRouter(prefix="/v1", tags=["Access"])
passwords = PasswordHasher()
bearer = HTTPBearer(auto_error=False)


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def verify(encoded: str, clear: str) -> bool:
    try:
        return passwords.verify(encoded, clear)
    except VerificationError:
        return False


async def bootstrap(rt: Runtime) -> None:
    config = rt.settings
    async with rt.sessions.begin() as s:
        if not await s.scalar(select(User.id).limit(1)):
            password = (
                config.admin_password.get_secret_value()
                if config.admin_password
                else secrets.token_urlsafe(24)
            )
            credentials = UserCreate(email=config.admin_email, password=SecretStr(password))
            if not config.admin_password:
                config.bootstrap_file.parent.mkdir(parents=True, exist_ok=True)
                with os.fdopen(
                    os.open(config.bootstrap_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
                ) as out:
                    out.write(password + "\n")
            s.add(
                User(
                    email=credentials.email,
                    password_hash=await asyncio.to_thread(passwords.hash, password),
                    role="admin",
                    rpm=120,
                    daily_quota=10000,
                )
            )
        if config.demo and not await s.scalar(select(Backend.id).limit(1)):
            b = Backend(name="Local CPU", kind="ngram")
            s.add(b)
            await s.flush()
            model = Model(
                name="tiny-ngram",
                source="tiny-ngram",
                backend_id=b.id,
                context_length=4096,
                version="1",
            )
            s.add(model)
            await s.flush()
            s.add(Revision.capture(model, None))
        if not config.demo:
            builtins = select(Backend.id).where(Backend.kind == "ngram")
            for model in await s.scalars(
                select(Model).where(Model.backend_id.in_(builtins), Model.active)
            ):
                model.active = False
                s.add(Revision.capture(model, None))
            for b in await s.scalars(
                select(Backend).where(Backend.kind == "ngram", Backend.active)
            ):
                b.active = False
    # Equal work for an unknown account.
    rt.dummy_hash = await asyncio.to_thread(passwords.hash, secrets.token_urlsafe())


def public(user: User) -> dict[str, Any]:
    return {k: getattr(user, k) for k in ("id", "email", "role", "active", "rpm", "daily_quota")}


def audit(s: AsyncSession, req: Request, user_id: int | None, action: str, target: str) -> None:
    s.add(Audit(request_id=req.state.request_id, user_id=user_id, action=action, target=target))


@dataclass(frozen=True)
class Actor:
    user: User
    key_id: int | None
    token_hash: str

    @property
    def admin(self) -> bool:
        return self.user.role == "admin"


async def authenticate(
    req: Request, auth: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]
) -> Actor:
    rt = runtime(req)
    invalid = HTTPException(
        401, "Invalid or expired credentials", headers={"WWW-Authenticate": "Bearer"}
    )
    if not auth:
        raise invalid
    token = digest(auth.credentials)
    key = None
    async with rt.sessions() as s:
        if auth.credentials.startswith("sk-"):
            key = await s.scalar(
                select(ApiKey).where(ApiKey.digest == token, ApiKey.revoked_at.is_(None))
            )
            user = await s.get(User, key.user_id) if key else None
        else:
            user = await s.scalar(
                select(User).join(Login).where(Login.digest == token, Login.expires_at > utcnow())
            )
    if not user or not user.active:
        raise invalid
    return Actor(user, key.id if key else None, token)


Identity = Annotated[Actor, Depends(authenticate)]


def session_only(actor: Identity) -> Actor:
    if actor.key_id is not None:
        raise HTTPException(403, "Dashboard session required")
    return actor


Session = Annotated[Actor, Depends(session_only)]


def administrator(actor: Session) -> Actor:
    if not actor.admin:
        raise HTTPException(403, "Administrator required")
    return actor


Admin = Annotated[Actor, Depends(administrator)]


@api.post("/auth/login")
async def login(req: Request, data: Credentials) -> dict[str, Any]:
    rt = runtime(req)
    await rt.limits.charge(f"login:{req.client.host if req.client else 'unknown'}", 20)
    async with rt.sessions() as s:
        user = await s.scalar(select(User).where(User.email == data.email))
    async with rt.password_slots:
        ok = await asyncio.to_thread(
            verify, user.password_hash if user else rt.dummy_hash, data.password.get_secret_value()
        )
    async with rt.sessions.begin() as s:
        if not user or not ok or not user.active:
            audit(s, req, user.id if user else None, "login.denied", "session")
        else:
            raw = "session-" + secrets.token_urlsafe(32)
            s.add(
                Login(
                    digest=digest(raw),
                    user_id=user.id,
                    expires_at=utcnow() + timedelta(hours=rt.settings.session_hours),
                )
            )
            audit(s, req, user.id, "login.created", "session")
            return {"access_token": raw, "token_type": "bearer", "user": public(user)}
    raise HTTPException(401, "Invalid credentials")


@api.get("/auth/me")
async def me(actor: Session) -> dict[str, Any]:
    return public(actor.user)


@api.post("/auth/logout", status_code=204)
async def logout(req: Request, actor: Session) -> Response:
    async with runtime(req).sessions.begin() as s:
        await s.execute(delete(Login).where(Login.digest == actor.token_hash))
        audit(s, req, actor.user.id, "logout", "session")
    return Response(status_code=204)


@api.post("/auth/password", status_code=204)
async def change_password(req: Request, actor: Session, data: PasswordEdit) -> Response:
    rt = runtime(req)
    await rt.limits.charge(f"password:{actor.user.id}", 6)
    async with rt.password_slots:
        if not await asyncio.to_thread(
            verify, actor.user.password_hash, data.current_password.get_secret_value()
        ):
            raise HTTPException(403, "Invalid current password")
        encoded = await asyncio.to_thread(passwords.hash, data.new_password.get_secret_value())
    async with rt.sessions.begin() as s:
        user = await s.get_one(User, actor.user.id)
        user.password_hash = encoded
        await s.execute(delete(Login).where(Login.user_id == user.id))
        audit(s, req, user.id, "password.changed", "session")
    return Response(status_code=204)


@api.get("/users")
async def users(req: Request, actor: Admin) -> list[dict[str, Any]]:
    async with runtime(req).sessions() as s:
        return [public(u) for u in await s.scalars(select(User).order_by(User.id))]


@api.post("/users", status_code=201)
async def add_user(req: Request, actor: Admin, data: UserCreate) -> dict[str, Any]:
    rt = runtime(req)
    async with rt.password_slots:
        encoded = await asyncio.to_thread(passwords.hash, data.password.get_secret_value())
    async with rt.sessions.begin() as s:
        user = User(**data.model_dump(exclude={"password"}), password_hash=encoded)
        s.add(user)
        await s.flush()
        audit(s, req, actor.user.id, "user.created", str(user.id))
        return public(user)


@api.patch("/users/{uid}")
async def edit_user(req: Request, actor: Admin, uid: int, data: UserEdit) -> dict[str, Any]:
    if uid == actor.user.id and (data.role == "user" or data.active is False):
        raise HTTPException(409, "Cannot deactivate or demote yourself")
    async with runtime(req).sessions.begin() as s:
        user = await s.get(User, uid)
        if not user:
            raise HTTPException(404, "Unknown user")
        for k, v in data.model_dump(exclude_unset=True).items():
            setattr(user, k, v)
        if data.active is False or data.role:
            await s.execute(delete(Login).where(Login.user_id == uid))
        audit(s, req, actor.user.id, "user.updated", str(uid))
        return public(user)


def key_info(key: ApiKey, requests: int = 0, tokens: int = 0) -> dict[str, Any]:
    return {
        "id": key.id,
        "name": key.name,
        "prefix": key.prefix,
        "created_at": key.created_at.replace(tzinfo=UTC),
        "revoked_at": key.revoked_at.replace(tzinfo=UTC) if key.revoked_at else None,
        "user_id": key.user_id,
        "requests": requests,
        "tokens": tokens,
    }


@api.get("/keys")
async def keys(req: Request, actor: Session) -> list[dict[str, Any]]:
    query = (
        select(
            ApiKey,
            func.count(Usage.request_id),
            func.coalesce(func.sum(Usage.prompt_tokens + Usage.completion_tokens), 0),
        )
        .outerjoin(Usage)
        .group_by(ApiKey.id)
        .order_by(ApiKey.id.desc())
    )
    if not actor.admin:
        query = query.where(ApiKey.user_id == actor.user.id)
    async with runtime(req).sessions() as s:
        return [key_info(k, n, t) for k, n, t in await s.execute(query)]


@api.post("/keys", status_code=201)
async def create_key(req: Request, actor: Session, data: KeyCreate) -> dict[str, Any]:
    rt = runtime(req)
    await rt.limits.charge(f"keys:{actor.user.id}", 20)
    token = "sk-" + secrets.token_urlsafe(32)
    async with rt.sessions.begin() as s:
        key = ApiKey(name=data.name, prefix=token[:11], digest=digest(token), user_id=actor.user.id)
        s.add(key)
        await s.flush()
        audit(s, req, actor.user.id, "key.created", str(key.id))
        return {**key_info(key), "secret": token}


@api.delete("/keys/{kid}", status_code=204)
async def revoke(req: Request, actor: Session, kid: int) -> Response:
    async with runtime(req).sessions.begin() as s:
        key = await s.get(ApiKey, kid)
        if not key or (key.user_id != actor.user.id and not actor.admin):
            raise HTTPException(404, "Unknown key")
        if not key.revoked_at:
            key.revoked_at = utcnow()
            audit(s, req, actor.user.id, "key.revoked", str(kid))
    return Response(status_code=204)
