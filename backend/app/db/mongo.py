"""Resilient, Always-Up MongoDB Connection Manager & Index Bootstrap."""
from __future__ import annotations

import os
import sys
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from loguru import logger
from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

from app.core.config import get_settings


def _is_test_runtime() -> bool:
    return (
        os.environ.get("TESTING") == "1"
        or os.environ.get("SENTINEL_USE_MONGOMOCK") == "1"
        or "pytest" in sys.modules
    )


class MongoConnectionManager:
    """Thread-safe pooled MongoDB manager with keepalive watchdog and auto-reconnect."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._client: Optional[Any] = None
        self._db: Optional[Database] = None
        self._mode: str = "uninitialized"  # mongodb | mongomock | uninitialized
        self._healthy: bool = False
        self._last_latency_ms: Optional[float] = None
        self._last_ping_at: Optional[str] = None
        self._last_error: Optional[str] = None
        self._replica_set: Optional[str] = None
        self._reconnect_count: int = 0
        self._indexes_ensured: bool = False

        self._stop_event = threading.Event()
        self._watchdog_thread: Optional[threading.Thread] = None

    def _resolve_db_name(self, uri: str, fallback: str) -> str:
        try:
            # Extract path segment if URI includes /dbname before ?query
            without_scheme = uri.split("://", 1)[-1]
            slash_idx = without_scheme.find("/")
            if slash_idx != -1:
                path_part = without_scheme[slash_idx + 1 :].split("?", 1)[0].strip("/")
                if path_part:
                    return path_part
        except Exception:
            pass
        return fallback

    def _build_client(self, *, force_mock: bool = False) -> tuple[Any, str]:
        settings = get_settings()
        uri = settings.active_mongo_uri
        if not uri and not _is_test_runtime():
            raise RuntimeError("MONGODB_URI is not configured")

        if force_mock or os.environ.get("SENTINEL_USE_MONGOMOCK") == "1":
            import mongomock

            return mongomock.MongoClient(), "mongomock"

        timeout_ms = 500 if _is_test_runtime() else 5000
        client = MongoClient(
            uri or "mongodb://localhost:27017",
            maxPoolSize=50,
            minPoolSize=5 if not _is_test_runtime() else 1,
            maxIdleTimeMS=45_000,
            serverSelectionTimeoutMS=timeout_ms,
            connectTimeoutMS=timeout_ms,
            socketTimeoutMS=15_000,
            heartbeatFrequencyMS=5_000,
            retryWrites=True,
            retryReads=True,
            appname="SentinelNexus",
        )
        try:
            client.admin.command("ping")
            return client, "mongodb"
        except Exception as err:
            if _is_test_runtime():
                try:
                    client.close()
                except Exception:
                    pass
                import mongomock

                logger.info(f"MongoDB unreachable in test mode ({err}); using mongomock")
                return mongomock.MongoClient(), "mongomock"
            raise

    def connect(self, *, force_reconnect: bool = False) -> Database:
        with self._lock:
            if self._db is not None and not force_reconnect:
                return self._db

            if self._client is not None and force_reconnect:
                try:
                    self._client.close()
                except Exception:
                    pass
                self._client = None
                self._db = None
                self._reconnect_count += 1

            settings = get_settings()
            uri = settings.active_mongo_uri
            db_name = settings.MONGODB_DB_NAME or "sentinel_nexus"
            if uri:
                db_name = self._resolve_db_name(uri, db_name)

            client, mode = self._build_client()
            db = client[db_name]
            self._client = client
            self._db = db
            self._mode = mode
            self._healthy = True
            self._last_error = None
            self._last_ping_at = datetime.now(timezone.utc).isoformat()
            if mode == "mongodb":
                try:
                    hello = client.admin.command("hello")
                    self._replica_set = hello.get("setName")
                except Exception:
                    self._replica_set = None
            self.ensure_indexes(db)
            return db

    def get_db(self) -> Database:
        with self._lock:
            if self._db is not None:
                return self._db
        return self.connect()

    def ensure_indexes(self, db: Optional[Database] = None) -> None:
        target_db = db or self.get_db()
        try:
            # Unique & lookup indexes across all 13 collections
            for coll_name in (
                "users",
                "projects",
                "scans",
                "alerts",
                "reports",
                "payments",
                "ai_assets",
                "runtime_policies",
                "audit_trails",
                "vendors",
                "threat_predictions",
                "dark_web_mentions",
                "deepfake_events",
            ):
                target_db[coll_name].create_index([("id", ASCENDING)], unique=True, background=True)

            target_db["users"].create_index([("email", ASCENDING)], unique=True, background=True)
            target_db["users"].create_index([("username", ASCENDING)], unique=True, background=True)
            target_db["users"].create_index(
                [("oauth_provider", ASCENDING), ("oauth_provider_id", ASCENDING)],
                name="uq_user_oauth",
                unique=True,
                partialFilterExpression={
                    "oauth_provider": {"$type": "string"},
                    "oauth_provider_id": {"$type": "string"},
                },
                background=True,
            )

            target_db["projects"].create_index([("owner_id", ASCENDING), ("is_archived", ASCENDING), ("created_at", DESCENDING)], background=True)
            target_db["scans"].create_index([("user_id", ASCENDING), ("is_archived", ASCENDING), ("created_at", DESCENDING)], background=True)
            target_db["scans"].create_index([("project_id", ASCENDING), ("created_at", DESCENDING)], background=True)
            target_db["alerts"].create_index([("user_id", ASCENDING), ("is_read", ASCENDING), ("created_at", DESCENDING)], background=True)
            target_db["reports"].create_index([("scan_id", ASCENDING), ("user_id", ASCENDING), ("created_at", DESCENDING)], background=True)
            target_db["payments"].create_index([("transaction_id", ASCENDING)], unique=True, background=True)
            target_db["payments"].create_index([("user_id", ASCENDING), ("created_at", DESCENDING)], background=True)
            target_db["ai_assets"].create_index([("user_id", ASCENDING)], background=True)
            target_db["audit_trails"].create_index([("user_id", ASCENDING), ("created_at", DESCENDING)], background=True)
            target_db["vendors"].create_index([("user_id", ASCENDING)], background=True)
            target_db["threat_predictions"].create_index([("user_id", ASCENDING), ("is_active", ASCENDING)], background=True)
            target_db["dark_web_mentions"].create_index([("user_id", ASCENDING)], background=True)
            target_db["deepfake_events"].create_index([("user_id", ASCENDING)], background=True)

            self._indexes_ensured = True
        except Exception as err:
            logger.warning(f"MongoDB index creation warning: {err}")

    def ping(self) -> bool:
        t0 = time.monotonic()
        try:
            db = self.get_db()
            db.client.admin.command("ping")
            elapsed = round((time.monotonic() - t0) * 1000.0, 2)
            with self._lock:
                self._healthy = True
                self._last_latency_ms = elapsed
                self._last_ping_at = datetime.now(timezone.utc).isoformat()
                self._last_error = None
            return True
        except Exception as err:
            with self._lock:
                self._healthy = False
                self._last_error = str(err).splitlines()[0]
            return False

    def _watchdog_loop(self, interval_s: float) -> None:
        while not self._stop_event.wait(interval_s):
            if not self.ping():
                try:
                    logger.warning("MongoDB watchdog detected drop; attempting auto-reconnect")
                    self.connect(force_reconnect=True)
                except Exception as err:
                    with self._lock:
                        self._healthy = False
                        self._last_error = str(err).splitlines()[0]

    def start_watchdog(self, interval_s: float = 15.0) -> None:
        with self._lock:
            if self._watchdog_thread is not None and self._watchdog_thread.is_alive():
                return
            self._stop_event.clear()
            self._watchdog_thread = threading.Thread(
                target=self._watchdog_loop,
                args=(interval_s,),
                name="mongo-keepalive-watchdog",
                daemon=True,
            )
            self._watchdog_thread.start()

    def stop_watchdog(self) -> None:
        self._stop_event.set()
        with self._lock:
            t = self._watchdog_thread
            self._watchdog_thread = None
        if t is not None and t.is_alive():
            t.join(timeout=2.0)

    def close(self) -> None:
        self.stop_watchdog()
        with self._lock:
            if self._client is not None:
                try:
                    self._client.close()
                except Exception:
                    pass
                self._client = None
            self._db = None
            self._healthy = False
            self._mode = "uninitialized"

    def health_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "connected": self._healthy,
                "mode": self._mode,
                "latency_ms": self._last_latency_ms,
                "replica_set": self._replica_set,
                "reconnect_count": self._reconnect_count,
                "indexes_ensured": self._indexes_ensured,
                "last_ping_at": self._last_ping_at,
                "last_error": self._last_error,
            }


mongo_manager = MongoConnectionManager()
