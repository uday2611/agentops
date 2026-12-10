import json
import logging
from datetime import datetime, timezone
from functools import lru_cache

from cryptography.fernet import Fernet
from fastapi import HTTPException
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import JSON, create_engine, event
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, sessionmaker


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")
    database_url: str = "sqlite:///./agentops.db"
    redis_url: str = ""
    jwt_secret: str = "development-only-change-this-signing-key"
    encryption_key: str = ""
    production: bool = False
    cors_origins: str = "http://localhost:5173"
    ollama_url: str = "http://localhost:11434"
    inline_worker: bool = True
    otlp_endpoint: str = ""


settings = Settings()
if settings.production:
    default_secrets = {Settings.model_fields["jwt_secret"].default, "local-only-agentops-signing-secret-change-me"}
    if len(settings.jwt_secret) < 32 or settings.jwt_secret in default_secrets:
        raise ValueError("Configure a unique JWT_SECRET")
    if not settings.encryption_key or not settings.redis_url or settings.inline_worker:
        raise ValueError("Production requires ENCRYPTION_KEY, REDIS_URL and INLINE_WORKER=false")
    Fernet(settings.encryption_key.encode())

engine = create_engine(settings.database_url, pool_pre_ping=True)
if settings.production and engine.dialect.name != "postgresql":
    raise ValueError("Production requires a PostgreSQL DATABASE_URL")
if engine.dialect.name == "sqlite":
    @event.listens_for(engine, "connect")
    def enable_sqlite_constraints(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA journal_mode=WAL")

Session = sessionmaker(engine, expire_on_commit=False)
Structured = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    pass


def now():
    return datetime.now(timezone.utc)


def aware(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def db_session():
    with Session() as db:
        yield db


def cipher():
    if not settings.encryption_key:
        raise HTTPException(503, "Configure ENCRYPTION_KEY before saving provider credentials")
    return Fernet(settings.encryption_key.encode())


@lru_cache
def redis_client():
    if settings.redis_url:
        from redis import Redis
        return Redis.from_url(settings.redis_url, socket_connect_timeout=1, socket_timeout=2)


logger = logging.getLogger("agentops")


def log_event(event_type, **attributes):
    logger.info(json.dumps({"event": event_type, **attributes}))


def notify_execution(workspace_id, execution_id):
    client = redis_client()
    if client:
        try:
            client.publish(f"agentops:{workspace_id}", execution_id)
        except Exception:
            log_event("redis_unavailable")
