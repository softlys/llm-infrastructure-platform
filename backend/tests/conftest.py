import secrets

import httpx
import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import Settings
from app.db import Base
from app.main import create_app


@pytest.fixture
def password():
    return secrets.token_urlsafe(24)


@pytest.fixture
async def api(tmp_path, password, monkeypatch):
    cfg = Settings(
        mode="development",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'test.db'}",
        redis_url=None,
        admin_password=password,
        admin_email="admin@example.test",
        allowed_backend_hosts="localhost,127.0.0.1",
        max_concurrency=1,
        timeout_seconds=10,
        otel_exporter_otlp_endpoint=None,
    )
    engine = create_async_engine(cfg.database_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await engine.dispose()
    monkeypatch.setattr("app.observability.gpu_devices", lambda: [])
    app = create_app(cfg)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://gateway"
        ) as client,
    ):
        yield client, app.state.runtime


@pytest.fixture
async def client(api, password):
    client, _ = api
    login = await client.post(
        "/v1/auth/login", json={"email": "admin@example.test", "password": password}
    )
    assert login.status_code == 200
    client.headers["Authorization"] = "Bearer " + login.json()["access_token"]
    return client
