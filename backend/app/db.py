"""The schema contains operational metadata only. Message bodies never enter SQL."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String, event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(UTC)


def timestamp() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), default=utcnow)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str]
    role: Mapped[str] = mapped_column(String(16))
    active: Mapped[bool] = mapped_column(default=True)
    rpm: Mapped[int] = mapped_column(default=60)
    daily_quota: Mapped[int] = mapped_column(default=1000)


class Login(Base):
    __tablename__ = "sessions"
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class ApiKey(Base):
    __tablename__ = "api_keys"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    prefix: Mapped[str]
    digest: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = timestamp()
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Backend(Base):
    __tablename__ = "backends"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    kind: Mapped[str]
    base_url: Mapped[str | None]
    secret_ref: Mapped[str | None]
    active: Mapped[bool] = mapped_column(default=True)
    streaming: Mapped[bool] = mapped_column(default=True)
    usage: Mapped[bool] = mapped_column(default=True)
    temperature: Mapped[bool] = mapped_column(default=True)


class Model(Base):
    __tablename__ = "models"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True)
    source: Mapped[str]
    version: Mapped[str]
    backend_id: Mapped[int] = mapped_column(ForeignKey("backends.id"))
    fallback_id: Mapped[int | None] = mapped_column(ForeignKey("backends.id"))
    context_length: Mapped[int]
    quantization: Mapped[str | None]
    admin_only: Mapped[bool] = mapped_column(default=False)
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = timestamp()


class Revision(Base):
    """Immutable registry snapshot recorded in the same transaction as the change."""

    __tablename__ = "model_revisions"
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = timestamp()
    model_id: Mapped[int] = mapped_column(ForeignKey("models.id"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    config: Mapped[dict[str, Any]] = mapped_column(JSON)

    @classmethod
    def capture(cls, model: Model, actor: int | None) -> "Revision":
        names = "name source version backend_id fallback_id context_length quantization admin_only active"
        return cls(
            model_id=model.id,
            user_id=actor,
            config={key: getattr(model, key) for key in names.split()},
        )


class Usage(Base):
    __tablename__ = "requests"
    __table_args__ = (
        Index("ix_usage_user_date", "user_id", "created_at"),
        Index("ix_usage_model_date", "model", "created_at"),
    )
    request_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    key_id: Mapped[int | None] = mapped_column(ForeignKey("api_keys.id"), index=True)
    model: Mapped[str]
    model_version: Mapped[str | None]
    usage_source: Mapped[str] = mapped_column(server_default="unknown")
    backend: Mapped[str | None]
    status: Mapped[int]
    latency_ms: Mapped[float]
    prompt_tokens: Mapped[int]
    completion_tokens: Mapped[int]
    stream: Mapped[bool]


class Audit(Base):
    __tablename__ = "audit"
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = timestamp()
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str]
    target: Mapped[str]
    request_id: Mapped[str]


type Sessions = async_sessionmaker[AsyncSession]


def create_sessions(url: str) -> Sessions:
    engine = create_async_engine(url, pool_pre_ping=True, hide_parameters=True)
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine.sync_engine, "connect")
        def foreign_keys(connection: Any, _: object) -> None:
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=10000")
            cursor.close()

    return async_sessionmaker(engine, expire_on_commit=False)
