"""Exercise optional services only when the operator explicitly supplies their URLs."""

import asyncio
import os
import secrets

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from redis.asyncio import Redis
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import Settings
from app.contracts import Chat
from app.db import Backend
from app.inference.adapters import Compatible
from app.main import create_app
from app.runtime import Limits


@pytest.mark.integration
def test_sqlite_migration_round_trip(tmp_path, monkeypatch):
    cfg = Config("alembic.ini")
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path / 'migrate.db'}")
    monkeypatch.setenv("MODE", "development")
    command.upgrade(cfg, "head")
    command.check(cfg)
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


@pytest.mark.infra
async def test_real_postgres(monkeypatch):
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to an empty, disposable PostgreSQL database")
    engine = create_async_engine(url)
    async with engine.connect() as conn:
        assert not await conn.run_sync(lambda c: inspect(c).get_table_names()), (
            "An empty database is required"
        )
    await engine.dispose()
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("MODE", "development")
    cfg = Config("alembic.ini")
    await asyncio.to_thread(command.upgrade, cfg, "head")
    await asyncio.to_thread(command.check, cfg)
    password = secrets.token_urlsafe(24)
    app = create_app(
        Settings(
            database_url=url,
            admin_email="admin@example.test",
            admin_password=password,
            redis_url=None,
        )
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://gateway"
        ) as client,
    ):
        auth = await client.post(
            "/v1/auth/login", json={"email": "admin@example.test", "password": password}
        )
        client.headers["Authorization"] = "Bearer " + auth.json()["access_token"]
        assert (await client.post("/v1/keys", json={"name": "Test key"})).status_code == 201
        assert (await client.get("/v1/keys")).json()[0]["tokens"] == 0
        result = await client.post(
            "/v1/chat/completions",
            json={"model": "tiny-ngram", "messages": [{"role": "user", "content": "The gateway"}]},
        )
        assert result.status_code == 200
        assert (await client.get("/v1/overview")).json()["tokens"] == result.json()["usage"][
            "total_tokens"
        ]


@pytest.mark.infra
async def test_distributed_quota():
    url = os.getenv("TEST_REDIS_URL")
    if not url:
        pytest.skip("Set TEST_REDIS_URL to an isolated Redis instance")
    key = "test:" + secrets.token_hex(16)
    async with Redis.from_url(url) as first, Redis.from_url(url) as second:
        charged = await asyncio.gather(
            *(Limits(r).charge(key, 1, 3600) for r in [first, second]), return_exceptions=True
        )
        assert charged.count(None) == 1
        assert sum(isinstance(e, HTTPException) and e.status_code == 429 for e in charged) == 1


@pytest.mark.hardware
async def test_real_inference():
    url = os.getenv("TEST_BACKEND_URL")
    source = os.getenv("TEST_BACKEND_MODEL")
    if not url or not source:
        pytest.skip("Set TEST_BACKEND_URL and TEST_BACKEND_MODEL to opt into real inference")
    deployment = Backend(
        kind="openai",
        base_url=url,
        secret_ref=os.getenv("TEST_BACKEND_SECRET_REF"),
        usage=os.getenv("TEST_STREAM_USAGE", "1") == "1",
    )
    cfg = Settings(allowed_backend_hosts=httpx.URL(url).host)
    async with httpx.AsyncClient(timeout=90, trust_env=False) as client:
        adapter = Compatible(client, deployment, cfg)
        assert source in await adapter.models()
        for stream in (False, True):
            chat = Chat.model_validate(
                {
                    "model": "check",
                    "messages": [{"role": "user", "content": "Reply with the word ready."}],
                    "stream": stream,
                    "max_tokens": 32,
                }
            )
            deltas = [d async for d in adapter.generate(source, chat)]
            assert any(d.text for d in deltas)
