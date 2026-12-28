import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from redis.exceptions import RedisError
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from . import access, generation, registry, reporting
from .config import Settings
from .db import Login, Model, utcnow
from .observability import Envelope, log, tracing
from .runtime import Runtime, runtime


async def refresh(rt: Runtime) -> None:
    async with rt.sessions.begin() as s:
        await s.execute(delete(Login).where(Login.expires_at <= utcnow()))
        bs = await registry.inventory(s)
        models = list(await s.scalars(select(Model)))
    await asyncio.gather(*(rt.router.probe(b) for b in bs.values()))
    for model in models:
        registry.model_view(rt, model, bs)


async def maintain(rt: Runtime) -> None:
    next_probe = 0.0
    while True:
        try:
            await rt.metrics.sample()
            if asyncio.get_running_loop().time() >= next_probe:
                await refresh(rt)
                next_probe = asyncio.get_running_loop().time() + rt.settings.probe_seconds
        except (OSError, SQLAlchemyError) as exc:
            log("maintenance_failed", kind=type(exc).__name__)
        await asyncio.sleep(5)


def create_app(config: Settings | None = None) -> FastAPI:
    cfg = config or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        rt = app.state.runtime = Runtime(cfg)
        try:
            await access.bootstrap(rt)
            await asyncio.gather(rt.metrics.sample(), refresh(rt))
            task = asyncio.create_task(maintain(rt))
            log("gateway_started", mode=cfg.mode)
            try:
                yield
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
        finally:
            await rt.close()
            if provider:
                await asyncio.to_thread(provider.shutdown)
            log("gateway_stopped")

    app = FastAPI(title="Inference Gateway", version="0.1.0", lifespan=lifespan)
    app.add_middleware(Envelope, limit=cfg.max_body_bytes)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in cfg.cors_origins.split(",")],
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["X-Request-ID", "Retry-After"],
    )
    provider = tracing(app, cfg.otel_exporter_otlp_endpoint)

    @app.exception_handler(IntegrityError)
    async def conflict(_: Request, exc: IntegrityError) -> JSONResponse:
        return JSONResponse({"detail": "Duplicate name or invalid reference"}, 409)

    @app.exception_handler(RequestValidationError)
    async def validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Never echo passwords, upstream secrets or message text.
        issue = exc.errors()[0]
        field = ".".join(map(str, issue["loc"]))
        return JSONResponse({"detail": f"{field}: {issue['msg']}"}, 422)

    @app.get("/health/live", tags=["Operations"])
    async def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", tags=["Operations"])
    async def ready(req: Request) -> JSONResponse:
        rt = runtime(req)
        try:
            async with asyncio.timeout(4), rt.sessions() as s:
                await s.execute(text("SELECT 1"))
                if rt.redis:
                    await rt.redis.ping()
        except (TimeoutError, SQLAlchemyError, RedisError):
            return JSONResponse({"status": "unavailable"}, 503)
        return JSONResponse({"status": "ok"})

    @app.get("/metrics", include_in_schema=False)
    async def metrics(req: Request) -> Response:
        return Response(
            generate_latest(runtime(req).metrics.registry), media_type=CONTENT_TYPE_LATEST
        )

    for router in (access.api, registry.api, generation.api, reporting.api):
        app.include_router(router)
    return app


app = create_app()
