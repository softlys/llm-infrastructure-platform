"""Windowed analytics with UTC buckets and a nearest-rank p95."""

import math
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Query, Request
from sqlalchemy import BigInteger, cast, extract, func, select
from sqlalchemy.sql import ColumnElement

from .access import Admin, Session
from .db import Audit, Model, Usage, utcnow
from .registry import inventory
from .runtime import runtime

api = APIRouter(prefix="/v1", tags=["Operations"])


def fields(obj: object, names: str) -> dict[str, Any]:
    row = {k: getattr(obj, k) for k in names.split()}
    row["created_at"] = row["created_at"].replace(tzinfo=UTC)
    return row


@api.get("/history")
async def history(
    req: Request,
    actor: Session,
    page: int = Query(1, ge=1, le=1_000_000),
    size: int = Query(20, ge=1, le=100),
    model: str | None = None,
    status: Literal["success", "error"] | None = None,
) -> dict[str, Any]:
    where: list[ColumnElement[bool]] = []
    if not actor.admin:
        where.append(Usage.user_id == actor.user.id)
    if model:
        where.append(Usage.model == model)
    if status:
        where.append(Usage.status == 200 if status == "success" else Usage.status != 200)
    async with runtime(req).sessions() as s:
        total = await s.scalar(select(func.count()).select_from(Usage).where(*where))
        items = await s.scalars(
            select(Usage)
            .where(*where)
            .order_by(Usage.created_at.desc(), Usage.request_id)
            .offset((page - 1) * size)
            .limit(size)
        )
        return {
            "total": total,
            "items": [
                fields(
                    u,
                    "request_id created_at user_id key_id model model_version usage_source backend status latency_ms prompt_tokens completion_tokens stream",
                )
                for u in items
            ],
        }


@api.get("/audit")
async def audit_events(
    req: Request, actor: Admin, size: int = Query(20, ge=1, le=100)
) -> list[dict[str, Any]]:
    async with runtime(req).sessions() as s:
        return [
            fields(row, "created_at user_id action target request_id")
            for row in await s.scalars(select(Audit).order_by(Audit.id.desc()).limit(size))
        ]


@api.get("/overview")
async def overview(
    req: Request, actor: Session, minutes: int = Query(60, ge=1, le=1440)
) -> dict[str, Any]:
    rt = runtime(req)
    now = utcnow()
    interval = 60 * math.ceil(minutes / 60)
    length = math.ceil(minutes * 60 / interval)
    current = int(now.timestamp()) // interval
    first = current - length + 1
    start = datetime.fromtimestamp(first * interval, UTC)
    where = [Usage.created_at >= start, Usage.created_at <= now]
    models = select(func.count(Model.id)).where(Model.active)
    if not actor.admin:
        where.append(Usage.user_id == actor.user.id)
        models = models.where(~Model.admin_only)
    count = func.count()
    failed = func.count().filter(Usage.status != 200)
    bucket = cast(extract("epoch", Usage.created_at), BigInteger) // interval
    async with rt.sessions() as s:
        active_models = await s.scalar(models)
        bs = await inventory(s)
        healthy = sum(
            1
            for b in bs.values()
            if rt.router.enabled(b) and (health := rt.router.snapshot(b)) and health.ready
        )
        stats = await s.execute(
            select(
                bucket,
                count,
                failed,
                func.sum(Usage.prompt_tokens),
                func.sum(Usage.completion_tokens),
                func.sum(Usage.latency_ms),
            )
            .where(*where)
            .group_by(bucket)
        )
        grouped = {int(slot): (n, e, p, c, ms) for slot, n, e, p, c, ms in stats}
        series = []
        total = errors = prompt = completion = 0
        duration = 0.0
        for slot in range(first, current + 1):
            n, e, p, c, ms = grouped.get(slot, (0, 0, 0, 0, 0.0))
            series.append(
                {
                    "time": datetime.fromtimestamp(slot * interval, UTC),
                    "requests": n,
                    "tokens": p + c,
                    "errors": e,
                    "latency_ms": round(ms / max(n, 1), 2),
                }
            )
            total += n
            errors += e
            prompt += p
            completion += c
            duration += ms
        p95 = (
            await s.scalar(
                select(Usage.latency_ms)
                .where(*where)
                .order_by(Usage.latency_ms)
                .offset(max(0, math.ceil(total * 0.95) - 1))
                .limit(1)
            )
            if total
            else 0
        )
        breakdown = await s.execute(
            select(
                Usage.model, count, func.sum(Usage.prompt_tokens + Usage.completion_tokens), failed
            )
            .where(*where)
            .group_by(Usage.model)
            .order_by(count.desc())
        )
        by_model = [
            {"model": name, "requests": n, "tokens": tokens, "errors": e}
            for name, n, tokens, e in breakdown
        ]
    seconds = length * interval
    return {
        "active_models": active_models,
        "healthy_backends": healthy,
        "rpm": round(total * 60 / seconds, 2),
        "tokens_per_second": round(completion / seconds, 3),
        "avg_latency_ms": round(duration / max(total, 1), 2),
        "p95_latency_ms": round(p95 or 0, 2),
        "error_rate": errors / max(total, 1),
        "requests": total,
        "tokens": prompt + completion,
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "in_flight": rt.in_flight,
        "series": series,
        "by_model": by_model,
    }


@api.get("/resources")
async def resources(req: Request, actor: Session) -> dict[str, Any]:
    return runtime(req).metrics.resources


@api.get("/settings")
async def settings(req: Request, actor: Session) -> dict[str, Any]:
    cfg = runtime(req).settings
    return {
        "mode": cfg.mode,
        "timeout_seconds": cfg.timeout_seconds,
        "max_body_bytes": cfg.max_body_bytes,
        "max_concurrency": cfg.max_concurrency,
        "rate_limiter": "redis" if cfg.redis_url else "memory",
        "session_hours": cfg.session_hours,
        "allowed_backend_hosts": cfg.hosts if actor.admin else [],
        "demo_enabled": cfg.demo,
    }
