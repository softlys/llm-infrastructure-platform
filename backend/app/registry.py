import re
from datetime import UTC
from pathlib import PureWindowsPath
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .access import Admin, Identity, Session, audit
from .contracts import BackendCreate, BackendEdit, ModelCreate, ModelEdit
from .db import Backend, Model, Revision
from .inference.adapters import endpoint
from .runtime import Runtime, runtime

api = APIRouter(prefix="/v1", tags=["Registry"])


def backend_view(rt: Runtime, b: Backend) -> dict[str, Any]:
    h = rt.router.snapshot(b)
    return {
        "id": b.id,
        "kind": b.kind,
        "name": b.name,
        "base_url": b.base_url,
        "secret_ref": b.secret_ref,
        "active": rt.router.enabled(b),
        "healthy": rt.router.enabled(b) and bool(h and h.ready),
        "latency_ms": h.latency_ms if h else None,
        "capabilities": {"usage": b.usage, "streaming": b.streaming, "temperature": b.temperature},
    }


def metadata(model: Model, b: Backend) -> dict[str, Any]:
    if b.kind == "ngram":
        source_kind = "builtin"
    elif model.source.startswith("/") or PureWindowsPath(model.source).is_absolute():
        source_kind = "local"
    elif re.fullmatch(r"[\w.-]+/[\w.-]+", model.source):
        source_kind = "huggingface"
    else:
        source_kind = "served"
    return {
        "source_kind": source_kind,
        "capabilities": {"streaming": b.streaming, "temperature": b.temperature, "usage": b.usage},
    }


def model_view(rt: Runtime, m: Model, backends: dict[int, Backend]) -> dict[str, Any]:
    status = rt.router.status(m, backends)
    rt.metrics.model_ready.labels(m.name).set(int(status == "ready"))
    return {
        "id": m.id,
        "name": m.name,
        "source": m.source,
        "version": m.version,
        "backend_id": m.backend_id,
        "fallback_id": m.fallback_id,
        "context_length": m.context_length,
        "quantization": m.quantization,
        "admin_only": m.admin_only,
        "active": m.active,
        "status": status,
        **metadata(m, backends[m.backend_id]),
    }


async def inventory(s: AsyncSession) -> dict[int, Backend]:
    return {b.id: b for b in await s.scalars(select(Backend).order_by(Backend.id))}


@api.get("/backends")
async def backends(req: Request, actor: Admin) -> list[dict[str, Any]]:
    rt = runtime(req)
    async with rt.sessions() as s:
        return [backend_view(rt, b) for b in (await inventory(s)).values()]


async def save_backend(
    req: Request, actor: Admin, data: BackendCreate | BackendEdit, bid: int | None
) -> dict[str, Any]:
    rt = runtime(req)
    async with rt.sessions.begin() as s:
        if bid is None:
            b = Backend(**data.model_dump())
            s.add(b)
        else:
            found = await s.get(Backend, bid)
            if not found:
                raise HTTPException(404, "Unknown backend")
            b = found
            for key, val in data.model_dump(exclude_unset=True).items():
                setattr(b, key, val)
        try:
            if b.active or bid is None or {"base_url", "secret_ref"} & data.model_fields_set:
                endpoint(b, rt.settings)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        await s.flush()
        audit(
            s,
            req,
            actor.user.id,
            "backend.updated" if bid is not None else "backend.created",
            b.name,
        )
    rt.router.health.pop(b.id, None)
    await rt.router.probe(b)
    async with rt.sessions() as s:
        bs = await inventory(s)
        for affected in await s.scalars(
            select(Model).where((Model.backend_id == b.id) | (Model.fallback_id == b.id))
        ):
            model_view(rt, affected, bs)
    return backend_view(rt, b)


@api.post("/backends", status_code=201)
async def add_backend(req: Request, actor: Admin, data: BackendCreate) -> dict[str, Any]:
    return await save_backend(req, actor, data, None)


@api.patch("/backends/{bid}")
async def edit_backend(req: Request, actor: Admin, bid: int, data: BackendEdit) -> dict[str, Any]:
    return await save_backend(req, actor, data, bid)


@api.post("/backends/{bid}/probe")
async def probe(req: Request, actor: Admin, bid: int) -> dict[str, Any]:
    rt = runtime(req)
    async with rt.sessions() as s:
        b = await s.get(Backend, bid)
        if not b:
            raise HTTPException(404, "Unknown backend")
    health = await rt.router.probe(b)
    return {**backend_view(rt, b), "models": health.models}


@api.get("/registry")
async def registry(req: Request, actor: Session) -> list[dict[str, Any]]:
    rt = runtime(req)
    async with rt.sessions() as s:
        bs = await inventory(s)
        query = select(Model).order_by(Model.id)
        if not actor.admin:
            query = query.where(Model.active, ~Model.admin_only)
        return [model_view(rt, m, bs) for m in await s.scalars(query)]


async def save_model(
    req: Request, actor: Admin, data: ModelCreate | ModelEdit, mid: int | None
) -> dict[str, Any]:
    rt = runtime(req)
    async with rt.sessions.begin() as s:
        bs = await inventory(s)
        if mid is None:
            m = Model(**data.model_dump())
            s.add(m)
        else:
            found = await s.get(Model, mid)
            if not found:
                raise HTTPException(404, "Unknown model")
            m = found
            for k, v in data.model_dump(exclude_unset=True).items():
                setattr(m, k, v)
        if m.fallback_id == m.backend_id:
            raise HTTPException(422, "Standby must differ from primary")
        for backend_id in (m.backend_id, m.fallback_id):
            if backend_id is not None and backend_id not in bs:
                raise HTTPException(422, "Unknown backend")
            if backend_id is not None and bs[backend_id].kind == "ngram":
                if m.active and not rt.settings.demo:
                    raise HTTPException(422, "The local language model is disabled in production")
                if m.source != "tiny-ngram":
                    raise HTTPException(422, "The local CPU adapter serves only tiny-ngram")
        if "://" in m.source or any(char in m.source for char in "\n\t\r?#"):
            raise HTTPException(
                422, "Use a model ID or absolute path without a URL, query or fragment"
            )
        await s.flush()
        s.add(Revision.capture(m, actor.user.id))
        audit(
            s,
            req,
            actor.user.id,
            "model.updated" if mid is not None else "model.created",
            f"{m.name}@{m.version}",
        )
        return model_view(rt, m, bs)


@api.post("/registry", status_code=201)
async def add_model(req: Request, actor: Admin, data: ModelCreate) -> dict[str, Any]:
    return await save_model(req, actor, data, None)


@api.patch("/registry/{mid}")
async def edit_model(req: Request, actor: Admin, mid: int, data: ModelEdit) -> dict[str, Any]:
    return await save_model(req, actor, data, mid)


@api.get("/registry/{mid}/versions")
async def versions(req: Request, actor: Admin, mid: int) -> list[dict[str, Any]]:
    async with runtime(req).sessions() as s:
        if not await s.get(Model, mid):
            raise HTTPException(404, "Unknown model")
        rows = await s.scalars(
            select(Revision).where(Revision.model_id == mid).order_by(Revision.id.desc())
        )
        return [
            {
                "revision": r.id,
                "created_at": r.created_at.replace(tzinfo=UTC),
                "user_id": r.user_id,
                "config": r.config,
            }
            for r in rows
        ]


@api.get("/models")
async def list_models(req: Request, actor: Identity) -> dict[str, Any]:
    rt = runtime(req)
    async with rt.sessions() as s:
        bs = await inventory(s)
        query = select(Model).where(Model.active).order_by(Model.id)
        if not actor.admin:
            query = query.where(~Model.admin_only)
        result = [
            {
                "id": m.name,
                "created": int(m.created_at.replace(tzinfo=UTC).timestamp()),
                "object": "model",
                "owned_by": "gateway",
                "context_length": m.context_length,
                "version": m.version,
                "status": rt.router.status(m, bs),
                **metadata(m, bs[m.backend_id]),
            }
            for m in await s.scalars(query)
        ]
    return {"object": "list", "data": result}
