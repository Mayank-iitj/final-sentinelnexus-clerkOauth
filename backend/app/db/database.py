"""Resilient SQLAlchemy + Azure Database for PostgreSQL engine and session manager."""
from __future__ import annotations

import time
from typing import Any, Dict, Generator, Optional

from loguru import logger
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, declarative_base, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings

settings = get_settings()

_db_url = settings.active_database_url or "sqlite:///./sentinel_nexus.db"
_is_sqlite = _db_url.startswith("sqlite")
_is_azure_pg = ".postgres.database.azure.com" in _db_url.lower()

_engine_kwargs: Dict[str, Any] = {
    "pool_pre_ping": True,
    "future": True,
}
if _is_sqlite:
    _engine_kwargs["connect_args"] = {"check_same_thread": False}
    if ":memory:" in _db_url:
        _engine_kwargs["poolclass"] = StaticPool
else:
    _engine_kwargs.update(
        {
            "pool_size": 10,
            "max_overflow": 20,
            "pool_recycle": 1800,
            "pool_timeout": 10,
            "connect_args": {"connect_timeout": 10},
        }
    )

engine = create_engine(_db_url, **_engine_kwargs)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)

Base = declarative_base()

_last_ping_error: Optional[str] = None
_last_latency_ms: Optional[float] = None


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_db_handle() -> Session:
    """Return a standalone SQLAlchemy Session for background workers."""
    return SessionLocal()


def init_db_tables() -> None:
    """Ensure all SQLAlchemy tables exist (used in dev/SQLite or initial bootstrap)."""
    Base.metadata.create_all(bind=engine)


def ping_db() -> bool:
    """Ping PostgreSQL/SQLite and record latency."""
    global _last_ping_error, _last_latency_ms
    t0 = time.perf_counter()
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        _last_latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        _last_ping_error = None
        return True
    except Exception as exc:
        _last_latency_ms = None
        _last_ping_error = str(exc).splitlines()[0]
        logger.warning(f"Database ping failed: {_last_ping_error}")
        return False


def db_health_status() -> Dict[str, Any]:
    """Return structured health diagnostics for /health and /api/v1/security/db-status."""
    ok = ping_db()
    if _is_sqlite:
        backend = "sqlite"
        mode = "sqlite"
    else:
        backend = "postgresql"
        mode = "azure_postgresql" if _is_azure_pg else "postgresql"

    return {
        "connected": ok,
        "backend": backend,
        "mode": mode,
        "ssl_enforced": _is_azure_pg or "sslmode=require" in _db_url.lower(),
        "latency_ms": _last_latency_ms,
        "error": _last_ping_error,
    }
