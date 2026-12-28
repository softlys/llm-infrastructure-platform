import asyncio
import json
import secrets

import pytest
from sqlalchemy import select

from app.db import ApiKey, Login, User

pytestmark = pytest.mark.integration
CHAT = "/v1/chat/completions"
BODY = {
    "model": "tiny-ngram",
    "messages": [{"role": "user", "content": "The gateway"}],
    "temperature": 0,
}


async def test_probes_contract_and_input_boundaries(api):
    client, _ = api
    for path in ("/health/live", "/health/ready"):
        result = await client.get(path)
        assert result.json() == {"status": "ok"}
        assert len(result.headers["x-request-id"]) == 32
    assert (await client.get("/v1/models")).status_code == 401
    assert CHAT in (await client.get("/openapi.json")).json()["paths"]
    invalid = secrets.token_urlsafe(16)
    login = await client.post(
        "/v1/auth/login", json={"email": "admin@example.test", "password": invalid}
    )
    assert login.status_code == 401 and invalid not in login.text
    malformed = await client.post("/v1/auth/login", json={"email": "invalid", "password": invalid})
    assert malformed.status_code == 422 and invalid not in malformed.text

    async def huge():
        for _ in range(3):
            yield b"x" * 500000

    assert (await client.post(CHAT, content=huge())).status_code == 413


async def test_key_scope_rotation_and_usage(client, api, password):
    _, rt = api
    created = await client.post("/v1/keys", json={"name": "build"})
    key = created.json()
    headers = {"Authorization": "Bearer " + key["secret"]}
    async with rt.sessions() as s:
        assert key["secret"] != (await s.scalar(select(ApiKey.digest)))
        assert (await s.scalar(select(User.password_hash))).startswith("$argon2")
        assert password not in (await s.scalar(select(User.password_hash)))
        assert (await s.scalar(select(Login.digest))) not in client.headers["Authorization"]
    assert (await client.get("/v1/users", headers=headers)).status_code == 403
    assert (await client.post("/v1/keys", json={"name": "new"}, headers=headers)).status_code == 403
    assert (await client.get("/v1/models", headers=headers)).json()["data"][0]["id"] == "tiny-ngram"
    result = await client.post(CHAT, json=BODY, headers=headers)
    assert result.status_code == 200
    assert result.json()["choices"][0]["message"]["content"].startswith("Routes")
    listed = await client.get("/v1/keys")
    assert key["secret"] not in listed.text
    assert listed.json()[0]["requests"] == 1
    assert listed.json()[0]["tokens"] == result.json()["usage"]["total_tokens"]
    for _ in range(2):
        assert (await client.delete(f"/v1/keys/{key['id']}")).status_code == 204
    assert (await client.post(CHAT, json=BODY, headers=headers)).status_code == 401
    assert {event["action"] for event in (await client.get("/v1/audit")).json()} >= {
        "key.created",
        "key.revoked",
    }


async def test_rbac_model_visibility_history_and_disabled_sessions(client):
    account = {"email": "research@example.test", "password": secrets.token_urlsafe(16)}
    user = (await client.post("/v1/users", json={**account, "role": "user", "rpm": 1})).json()
    token = (await client.post("/v1/auth/login", json=account)).json()["access_token"]
    headers = {"Authorization": "Bearer " + token}
    assert (await client.get("/v1/users", headers=headers)).status_code == 403
    assert (await client.patch("/v1/users/1", json={"active": False})).status_code == 409
    await client.patch("/v1/registry/1", json={"admin_only": True})
    assert (await client.get("/v1/registry", headers=headers)).json() == []
    assert (await client.post(CHAT, json=BODY, headers=headers)).status_code == 404
    assert (await client.post(CHAT, json=BODY)).status_code == 200
    assert (await client.get("/v1/history", headers=headers)).json()["total"] == 0
    await client.patch("/v1/registry/1", json={"admin_only": False})
    assert (await client.post(CHAT, json=BODY, headers=headers)).status_code == 200
    limited = await client.post(CHAT, json=BODY, headers=headers)
    assert limited.status_code == 429 and int(limited.headers["Retry-After"]) > 0
    assert (await client.get("/v1/overview", headers=headers)).json()["requests"] == 1
    assert (await client.get("/v1/overview")).json()["requests"] == 2
    await client.patch(f"/v1/users/{user['id']}", json={"active": False})
    assert (await client.get("/v1/auth/me", headers=headers)).status_code == 401


async def test_stream_and_ledger(client):
    result = await client.post(
        CHAT, json={**BODY, "stream": True, "stream_options": {"include_usage": True}}
    )
    assert result.headers["content-type"].startswith("text/event-stream")
    assert result.text.endswith("data: [DONE]\n\n")
    chunks = [
        json.loads(line[6:]) for line in result.text.splitlines() if line.startswith("data: {")
    ]
    tokens = chunks[-1]["usage"]
    assert chunks[-2]["choices"][0]["finish_reason"] == "stop"
    assert tokens["prompt_tokens"] == 2
    assert tokens["completion_tokens"] == len(chunks) - 3
    history = (await client.get("/v1/history?status=success&model=tiny-ngram&size=1")).json()
    assert history["items"][0]["request_id"] == result.headers["x-request-id"]
    assert "The gateway" not in json.dumps(history)
    stats = (await client.get("/v1/overview?minutes=120")).json()
    assert len(stats["series"]) == 60
    assert sum(row["tokens"] for row in stats["series"]) == tokens["total_tokens"]
    assert stats["in_flight"] == 0 and stats["p95_latency_ms"] > 0
    assert (
        'gateway_requests_total{model="tiny-ngram",status="200"} 1.0'
        in (await client.get("/metrics")).text
    )


async def test_concurrent_admission_and_daily_budget(client, api, monkeypatch):
    _, rt = api
    await client.patch("/v1/users/1", json={"daily_quota": 1})
    entered = asyncio.Event()
    release = asyncio.Event()
    start = rt.router.start

    async def hold(*args):
        entered.set()
        await release.wait()
        return await start(*args)

    monkeypatch.setattr(rt.router, "start", hold)
    task = asyncio.create_task(client.post(CHAT, json={**BODY, "stream": True}))
    async with asyncio.timeout(5):
        await entered.wait()
    busy = await client.post(CHAT, json=BODY)
    release.set()
    assert busy.status_code == 429
    assert (await task).status_code == 200
    assert (await client.post(CHAT, json=BODY)).status_code == 429
    assert rt.in_flight == 0


async def test_registry_and_backend_transitions(client):
    assert (
        await client.post(
            "/v1/backends",
            json={"name": "unsafe", "kind": "vllm", "base_url": "http://cloud.invalid/v1"},
        )
    ).status_code == 422
    route = {"name": "Standby", "kind": "ngram", "temperature": False}
    bid = (await client.post("/v1/backends", json=route)).json()["id"]
    assert (await client.post("/v1/backends", json=route)).status_code == 409
    assert (await client.post(f"/v1/backends/{bid}/probe")).json()["models"] == ["tiny-ngram"]
    model = {"name": "test", "backend_id": bid, "source": "tiny-ngram", "context_length": 64}
    assert (
        await client.post("/v1/registry", json={**model, "fallback_id": bid})
    ).status_code == 422
    registered = (await client.post("/v1/registry", json=model)).json()
    assert registered["status"] == "ready"
    assert (await client.post(CHAT, json={**BODY, "model": "test"})).status_code == 422
    assert (
        await client.post(CHAT, json={**BODY, "model": "test", "max_tokens": 12})
    ).status_code == 422
    await client.patch("/v1/registry/1", json={"fallback_id": bid})
    await client.patch("/v1/backends/1", json={"active": False})
    res = await client.post(CHAT, json={"model": "tiny-ngram", "messages": BODY["messages"]})
    assert res.status_code == 200
    assert (await client.get("/v1/history?status=success")).json()["items"][0][
        "backend"
    ] == "Standby"
    await client.patch(f"/v1/backends/{bid}", json={"active": False})
    assert (await client.post(CHAT, json=BODY)).status_code == 503
    await client.patch("/v1/registry/1", json={"active": False})
    assert (await client.post(CHAT, json=BODY)).status_code == 404


async def test_password_change_invalidates_sessions(client, password):
    new = secrets.token_urlsafe()
    assert (
        await client.post(
            "/v1/auth/password", json={"current_password": password, "new_password": new}
        )
    ).status_code == 204
    assert (await client.get("/v1/auth/me")).status_code == 401
    new_login = await client.post(
        "/v1/auth/login", json={"email": "admin@example.test", "password": new}
    )
    client.headers["Authorization"] = "Bearer " + new_login.json()["access_token"]
    assert (await client.post("/v1/auth/logout")).status_code == 204
    assert (await client.get("/v1/auth/me")).status_code == 401
