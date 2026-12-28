import asyncio

import pytest
from starlette.requests import ClientDisconnect

from app.access import bootstrap
from app.contracts import Chat
from app.db import Backend, Model, Usage
from app.generation import Generation, TrackedStream
from app.inference.adapters import Local
from app.inference.routing import Attempt

pytestmark = pytest.mark.integration


async def test_production_restart_disables_local_routes(api, client):
    _, rt = api
    rt.settings = rt.settings.model_copy(update={"mode": "production"})
    rt.router.settings = rt.settings
    await bootstrap(rt)
    assert (await client.get("/v1/models")).json()["data"] == []
    assert (await client.get("/v1/backends")).json()[0]["healthy"] is False
    assert (await client.patch("/v1/backends/1", json={"active": True})).status_code == 422
    assert (await client.patch("/v1/registry/1", json={"active": True})).status_code == 422
    async with rt.sessions() as s:
        assert not (await s.get(Model, 1)).active
        assert not (await s.get(Backend, 1)).active


async def test_revision_and_metadata_filters(client):
    b = await client.post(
        "/v1/backends",
        json={
            "name": "Test",
            "kind": "vllm",
            "active": False,
            "base_url": "http://localhost:9000/v1",
            "streaming": False,
        },
    )
    bid = b.json()["id"]
    template = {"backend_id": bid, "name": "Platform", "source": "org/model"}
    assert (
        await client.post(
            "/v1/registry", json={**template, "source": "https://provider.invalid/model"}
        )
    ).status_code == 422
    entry = (await client.post("/v1/registry", json=template)).json()
    assert entry["source_kind"] == "huggingface"
    assert not entry["capabilities"]["streaming"]
    path = f"/v1/registry/{entry['id']}"
    updated = (
        await client.patch(path, json={"version": "2", "source": "/models/checkpoint"})
    ).json()
    assert updated["source_kind"] == "local"
    versions = (await client.get(path + "/versions")).json()
    assert [r["config"]["version"] for r in versions] == ["2", "1"]
    assert versions[-1]["config"]["source"] == "org/model"
    invalid = await client.patch("/v1/registry/1", json={"source": "unknown"})
    assert invalid.status_code == 422
    assert (await client.get("/v1/resources")).json()["gpus"] == []
    assert (await client.get("/v1/settings")).json()["demo_enabled"]


@pytest.mark.parametrize("spec", ["2.3", "2.4"])
async def test_disconnect_before_content_releases_capacity_and_records_cancellation(api, spec):
    _, rt = api
    async with rt.sessions() as s:
        backend = await s.get(Backend, 1)
    chat = Chat.model_validate(
        {
            "model": "tiny-ngram",
            "messages": [{"role": "user", "content": "The gateway"}],
            "stream": True,
        }
    )
    row = Usage(
        request_id="f" * 32,
        user_id=1,
        model=chat.model,
        backend=backend.name,
        status=499,
        prompt_tokens=2,
        stream=True,
    )
    rt.in_flight = 1
    rt.metrics.in_flight.inc()
    generation = Generation(rt, row, asyncio.get_running_loop().time() + 5)
    iterator = Local().generate(chat.model, chat)
    generation.attempt = Attempt(backend, await anext(iterator), iterator)
    response = TrackedStream(generation, True)
    sent = asyncio.Event()

    async def send(message):
        if message["type"] == "http.response.body":
            # 2.4 signals connection loss through send(), older ASGI servers
            # deliver http.disconnect concurrently. Stall the first body write
            # until cancellation so a very short response cannot win the race.
            if spec == "2.4":
                raise BrokenPipeError
            sent.set()
            await asyncio.Event().wait()

    async def receive():
        await sent.wait()
        return {"type": "http.disconnect"}

    scope = {"type": "http", "asgi": {"spec_version": spec}}
    async with asyncio.timeout(5):
        if spec == "2.4":
            with pytest.raises(ClientDisconnect):
                await response(scope, receive, send)
        else:
            await response(scope, receive, send)
    assert row.status == 499
    assert rt.in_flight == 0
    async with rt.sessions() as s:
        recorded = await s.get(Usage, row.request_id)
        assert recorded.status == 499
