"""Database Handle Exports for SentinelNexus (MongoDB)."""
from __future__ import annotations

from typing import Iterator

from pymongo.database import Database

from app.db.mongo import mongo_manager


def get_db_handle() -> Database:
    """Return the active pooled MongoDB Database handle (used by background tasks)."""
    return mongo_manager.get_db()


def get_db() -> Iterator[Database]:
    """FastAPI dependency yielding the active MongoDB Database handle."""
    yield mongo_manager.get_db()


def ensure_mongo_indexes() -> None:
    mongo_manager.ensure_indexes()
