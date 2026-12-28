"""Hold admission until the last byte. The primary may be replaced only before the first event."""

import asyncio
import json
from collections.abc import AsyncIterator
from time import monotonic, time
from typing import Any

import anyio
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import select
from starlette.responses import Response
from starlette.types import Receive, Scope, Send

from .access import Identity
from .contracts import Chat
from .db import Backend, Model, Usage
from .inference.adapters import BackendError, Counts, Delta
from .inference.ngram import tokenize
from .inference.routing import Attempt
from .runtime import Runtime, runtime

api = APIRouter(prefix="/v1", tags=["Generation"])


class Generation:
    def __init__(self, rt: Runtime, row: Usage, deadline: float):
        self.rt = rt
        self.row = row
        self.deadline = deadline
        self.started = monotonic()
        self.attempt: Attempt | None = None
        self.reported: Counts | None = None
        self.text_size = 0
        self.meta = {"id": "chatcmpl-" + row.request_id, "created": int(time()), "model": row.model}

    def counts(self) -> Counts:
        return self.reported or Counts(self.row.prompt_tokens, (self.text_size + 3) // 4)

    async def deltas(self) -> AsyncIterator[Delta]:
        assert self.attempt is not None
        delta = self.attempt.first
        while True:
            if delta.usage:
                self.reported = delta.usage
            self.text_size += len(delta.text)
            yield delta
            try:
                async with asyncio.timeout_at(self.deadline):
                    delta = await anext(self.attempt.rest)
            except StopAsyncIteration:
                self.rt.router.succeeded(self.attempt.backend)
                return

    async def close(self) -> None:
        rt = self.rt
        rt.in_flight -= 1
        rt.metrics.in_flight.dec()
        row = self.row
        row.latency_ms = round((monotonic() - self.started) * 1000, 3)
        row.prompt_tokens = self.counts().prompt
        row.completion_tokens = self.counts().completion
        row.usage_source = "reported" if self.reported else "estimated" if self.attempt else "none"
        rt.metrics.observe(row)
        with anyio.CancelScope(shield=True):
            if self.attempt is not None:
                await self.attempt.rest.aclose()
                if row.status in (502, 504):
                    rt.router.failed(self.attempt.backend)
            async with rt.sessions.begin() as s:
                s.add(row)

    async def plain(self) -> JSONResponse:
        pieces = []
        reason = "stop"
        async for part in self.deltas():
            pieces.append(part.text)
            reason = part.finish or reason
        self.row.status = 200
        return JSONResponse(
            {
                **self.meta,
                "object": "chat.completion",
                "usage": self.counts().wire(),
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "".join(pieces)},
                        "finish_reason": reason,
                    }
                ],
            }
        )

    def event(
        self, delta: dict[str, Any], finish: str | None = None, usage: Counts | None = None
    ) -> str:
        obj = {
            **self.meta,
            "object": "chat.completion.chunk",
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
        }
        if usage:
            obj.update(choices=[], usage=usage.wire())
        return "data: " + json.dumps(obj, ensure_ascii=False) + "\n\n"

    async def stream(self, include_usage: bool) -> AsyncIterator[str]:
        yield self.event({"role": "assistant"})
        try:
            async for delta in self.deltas():
                if delta.text or delta.finish:
                    yield self.event({"content": delta.text} if delta.text else {}, delta.finish)
            if include_usage:
                yield self.event({}, usage=self.counts())
            self.row.status = 200
        except (BackendError, TimeoutError) as exc:
            self.row.status = 504 if isinstance(exc, TimeoutError) else 502
            yield 'data: {"error":{"message":"Generation interrupted","type":"upstream_error"}}\n\n'
        yield "data: [DONE]\n\n"


class TrackedStream(StreamingResponse):
    """Finalize even if the client disconnects before the generator is first read."""

    def __init__(self, generation: Generation, include_usage: bool):
        self.generation = generation
        super().__init__(
            generation.stream(include_usage),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no"},
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            await self.generation.close()


@api.post(
    "/chat/completions",
    responses={200: {"content": {"text/event-stream": {}, "application/json": {}}}},
)
async def complete(req: Request, actor: Identity, chat: Chat) -> Response:
    rt = runtime(req)
    async with rt.sessions() as s:
        m = await s.scalar(select(Model).where(Model.name == chat.model, Model.active))
        if not m or (m.admin_only and not actor.admin):
            raise HTTPException(404, "Unknown model")
        routes = [
            await s.get_one(Backend, bid)
            for bid in (m.backend_id, m.fallback_id)
            if bid is not None
        ]
    prompt = (
        sum(len(tokenize(msg.content)) for msg in chat.messages)
        if routes[0].kind == "ngram"
        else sum((len(msg.content) + 3) // 4 + 4 for msg in chat.messages)
    )
    if prompt + chat.max_tokens > m.context_length:
        raise HTTPException(422, "Request exceeds configured context length")
    await rt.limits.charge(f"rpm:{actor.user.id}", actor.user.rpm)
    if rt.in_flight >= rt.settings.max_concurrency:
        raise HTTPException(429, "No inference slots available", headers={"Retry-After": "1"})
    rt.in_flight += 1
    rt.metrics.in_flight.inc()
    row = Usage(
        request_id=req.state.request_id,
        user_id=actor.user.id,
        key_id=actor.key_id,
        model=m.name,
        model_version=m.version,
        backend=None,
        status=499,
        prompt_tokens=prompt,
        completion_tokens=0,
        stream=chat.stream,
    )
    generation = Generation(
        rt, row, asyncio.get_running_loop().time() + rt.settings.timeout_seconds
    )
    handed_off = False
    try:
        await rt.limits.charge(f"daily:{actor.user.id}", actor.user.daily_quota, 86400)
        async with asyncio.timeout_at(generation.deadline):
            generation.attempt = await rt.router.start(m, routes, chat, generation.deadline)
            row.backend = generation.attempt.backend.name
            if chat.stream:
                stream = TrackedStream(
                    generation, bool(chat.stream_options and chat.stream_options.include_usage)
                )
                handed_off = True
                return stream
            return await generation.plain()
    except HTTPException as exc:
        row.status = exc.status_code
        row.prompt_tokens = 0
        raise
    except (TimeoutError, BackendError) as exc:
        row.status = 504 if isinstance(exc, TimeoutError) else 502
        raise HTTPException(row.status, "Generation interrupted") from exc
    finally:
        if not handed_off:
            await generation.close()
