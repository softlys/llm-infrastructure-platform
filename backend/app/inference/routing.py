"""Select only capable, healthy instances advertising the exact requested source."""

import asyncio
from collections.abc import AsyncGenerator, Iterable
from dataclasses import dataclass, field
from time import monotonic

import httpx
from fastapi import HTTPException

from app.config import Settings
from app.contracts import Chat
from app.db import Backend, Model
from app.observability import Metrics, log

from .adapters import Adapter, BackendError, Compatible, Delta, Local, Rejection


@dataclass
class Health:
    signature: tuple[str, str | None, str | None, bool]
    models: list[str] = field(default_factory=list)
    latency_ms: float | None = None
    ok: bool = False
    failures: int = 0
    retry_at: float = 0

    @property
    def ready(self) -> bool:
        return self.ok and monotonic() >= self.retry_at


@dataclass
class Attempt:
    backend: Backend
    first: Delta
    rest: AsyncGenerator[Delta]


class Router:
    def __init__(self, client: httpx.AsyncClient, settings: Settings, metrics: Metrics):
        self.client = client
        self.settings = settings
        self.metrics = metrics
        self.health: dict[int, Health] = {}
        self.probes = asyncio.Semaphore(8)

    def enabled(self, b: Backend) -> bool:
        return b.active and (self.settings.demo or b.kind != "ngram")

    def snapshot(self, b: Backend) -> Health | None:
        h = self.health.get(b.id)
        return h if h and h.signature == (b.kind, b.base_url, b.secret_ref, b.active) else None

    def succeeded(self, b: Backend) -> None:
        if h := self.snapshot(b):
            h.failures = 0

    def adapter(self, b: Backend) -> Adapter:
        return (
            Local()
            if b.kind == "ngram" and self.settings.demo
            else Compatible(self.client, b, self.settings)
        )

    def failed(self, b: Backend) -> None:
        h = self.snapshot(b)
        if not h:
            return  # A newer deployment replaced this request's route.
        h.failures += 1
        self.metrics.backend_errors.labels(b.name).inc()
        if h.failures >= 3:
            h.retry_at = monotonic() + self.settings.probe_seconds
            self.metrics.backend_up.labels(b.name).set(0)
            log("circuit_open", backend=b.name)

    async def probe(self, b: Backend) -> Health:
        async with self.probes:
            h = self.snapshot(b)
            if not h:
                h = self.health[b.id] = Health((b.kind, b.base_url, b.secret_ref, b.active))
            if not self.enabled(b):
                h.ok = False
                h.models = []
                h.latency_ms = None
            else:
                start = monotonic()
                try:
                    async with asyncio.timeout(5):
                        h.models = await self.adapter(b).models()
                    h.ok = True
                    if monotonic() >= h.retry_at and h.failures >= 3:
                        # One successful metadata probe reopens the route for trial.
                        h.failures = 2
                except (BackendError, TimeoutError, ValueError):
                    h.ok = False
                    h.models = []
                    self.failed(b)
                h.latency_ms = round(1000 * (monotonic() - start), 2)
            if h is self.snapshot(b):
                self.metrics.backend_up.labels(b.name).set(int(h.ready))
            return h

    def status(self, model: Model, backends: dict[int, Backend]) -> str:
        if not model.active:
            return "inactive"
        result = "unavailable"
        for identity in (model.backend_id, model.fallback_id):
            if identity is None or identity not in backends or not self.enabled(backends[identity]):
                continue
            h = self.snapshot(backends[identity])
            if h is None:
                result = "loading"
            elif h.ready:
                if model.source in h.models:
                    return "ready"
                result = "loading"
        return result

    async def start(
        self, model: Model, routes: Iterable[Backend], chat: Chat, deadline: float
    ) -> Attempt:
        candidates = [b for b in routes if self.enabled(b)]
        capable = [
            b
            for b in candidates
            if (not chat.stream or b.streaming) and (chat.temperature is None or b.temperature)
        ]
        if candidates and not capable:
            raise HTTPException(422, "Selected backends do not support these options")
        failure = 503
        for b in capable:
            h = self.snapshot(b)
            if h is None:
                h = await self.probe(b)
            if not h.ready or model.source not in h.models:
                continue
            try:
                iterator = self.adapter(b).generate(model.source, chat)
                async with asyncio.timeout_at(deadline):
                    first = await anext(iterator)
                return Attempt(b, first, iterator)
            except Rejection as exc:
                raise HTTPException(422, "Upstream rejected the generation parameters") from exc
            except TimeoutError:
                self.failed(b)
                failure = 504
                break
            except (BackendError, ValueError, StopAsyncIteration):
                self.failed(b)
                failure = 502
        raise HTTPException(failure, "No healthy deployment could serve this request")
