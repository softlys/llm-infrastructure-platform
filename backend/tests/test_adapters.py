import asyncio
import json
import secrets

import httpx
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.config import Settings
from app.contracts import Chat
from app.db import Backend, Model
from app.inference.adapters import BackendError, Compatible, Local, Rejection, endpoint
from app.inference.routing import Router
from app.observability import Metrics
from app.runtime import Limits

CHAT = Chat.model_validate(
    {"model": "alias", "messages": [{"role": "user", "content": "The gateway"}], "temperature": 0}
)


def backend(bid=1, kind="openai", **kwargs):
    return Backend(
        id=bid,
        name=f"backend-{bid}",
        kind=kind,
        base_url=f"http://localhost:{8000 + bid}/v1",
        active=True,
        usage=True,
        temperature=True,
        streaming=True,
        **kwargs,
    )


def settings():
    return Settings(allowed_backend_hosts="localhost", mode="development")


@pytest.mark.parametrize(
    "address",
    [
        "file:///tmp/llm",
        "http://localhost@untrusted.invalid/v1",
        "http://localhost/v1?token=value",
        "http://evil.localhost/v1",
        "http://localhost/v1#ref",
    ],
)
def test_endpoint_is_checked_before_network(address):
    b = backend()
    b.base_url = address
    with pytest.raises(ValueError):
        endpoint(b, settings())


def test_secret_bound_to_exact_destination(monkeypatch):
    cfg = settings()
    b = backend(secret_ref="UPSTREAM_TEST")
    secret = secrets.token_urlsafe(24)
    monkeypatch.setenv("UPSTREAM_TEST", secret)
    with pytest.raises(ValueError):
        endpoint(b, cfg)
    monkeypatch.setenv("UPSTREAM_TEST_URL", b.base_url)
    assert endpoint(b, cfg)[1]["Authorization"] == "Bearer " + secret
    b.base_url += "/other"
    with pytest.raises(ValueError):
        endpoint(b, cfg)


def test_settings_and_request_validation():
    with pytest.raises(ValidationError):
        Settings(mode="production", redis_url=None)
    with pytest.raises(ValidationError):
        Chat.model_validate({**CHAT.model_dump(), "tools": []})
    with pytest.raises(ValidationError):
        Chat.model_validate({**CHAT.model_dump(), "stream_options": {"include_usage": True}})


async def test_local_generation_bounded():
    chat = CHAT.model_copy(update={"max_tokens": 2})
    deltas = [d async for d in Local().generate("tiny-ngram", chat)]
    assert [d.text for d in deltas] == ["Routes", " each", ""]
    assert deltas[-1].usage.completion == 2
    assert deltas[-1].finish == "length"


@pytest.mark.parametrize("kind", ["vllm", "llamacpp", "openai"])
async def test_wire_alias_and_usage(kind):
    def respond(request):
        if request.method == "GET":
            assert request.url.path == "/v1/models"
            return httpx.Response(200, json={"data": [{"id": "weights"}]})
        assert request.url.path == "/v1/chat/completions"
        assert json.loads(request.content)["model"] == "weights"
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 4, "completion_tokens": 1},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        adapter = Compatible(client, backend(kind=kind), settings())
        assert await adapter.models() == ["weights"]
        result = [d async for d in adapter.generate("weights", CHAT)]
        assert result[0].text == "hi"
        assert result[0].usage.wire()["total_tokens"] == 5


class SplitStream(httpx.AsyncByteStream):
    async def __aiter__(self):
        body = ': ping\r\n\r\ndata: {"choices":[{"delta":{"role":"assistant"}}]}\n\ndata: {"choices":[{"delta":{"content":"世界"}}]}\n\ndata: {"choices":[],"usage":{"prompt_tokens":5,"completion_tokens":1}}\n\ndata: [DONE]\n\n'.encode()
        for i in range(0, len(body), 3):
            yield body[i : i + 3]


async def test_sse_boundaries_and_usage():
    def respond(request):
        assert json.loads(request.content)["stream_options"]["include_usage"] is True
        return httpx.Response(200, stream=SplitStream())

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        adapter = Compatible(client, backend(), settings())
        deltas = [
            d async for d in adapter.generate("weights", CHAT.model_copy(update={"stream": True}))
        ]
        assert deltas[0].text == "世界"
        assert deltas[1].usage.prompt == 5
        assert deltas[2].finish == "stop"


@pytest.mark.parametrize(
    ("code", "error"), [(400, Rejection), (502, BackendError), (200, BackendError)]
)
async def test_invalid_or_incomplete_responses(code, error):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(code, text="data: {}\n"))
    ) as client:
        adapter = Compatible(client, backend(), settings())
        with pytest.raises(error):
            await anext(adapter.generate("weights", CHAT.model_copy(update={"stream": True})))


async def test_fallback_circuit_and_schema():
    primary, standby = backend(1), backend(2)
    calls = []

    def respond(request):
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "weights"}]})
        calls.append(request.url.port)
        if request.url.port == 8001:
            return httpx.Response(503)
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        router = Router(client, settings(), Metrics())
        deadline = asyncio.get_running_loop().time() + 5
        model = Model(source="weights", name="alias", backend_id=1, fallback_id=2, active=True)
        for _ in range(4):
            attempt = await router.start(model, [primary, standby], CHAT, deadline)
            assert attempt.backend.id == 2 and attempt.first.text == "ok"
            await attempt.rest.aclose()
        assert calls.count(8001) == 3 and calls.count(8002) == 4
        assert not router.health[1].ready
        assert router.status(model, {1: primary, 2: standby}) == "ready"
        model.source = "another-model"
        with pytest.raises(HTTPException) as exc:
            await router.start(model, [primary, standby], CHAT, deadline)
        assert exc.value.status_code == 503


async def test_counter_rollover(monkeypatch):
    limiter = Limits(None)
    monkeypatch.setattr("app.runtime.time", lambda: 59)
    await limiter.charge("rpm:1", 1)
    with pytest.raises(HTTPException) as exc:
        await limiter.charge("rpm:1", 1)
    assert exc.value.headers["Retry-After"] == "1"
    monkeypatch.setattr("app.runtime.time", lambda: 60)
    await limiter.charge("rpm:1", 1)
