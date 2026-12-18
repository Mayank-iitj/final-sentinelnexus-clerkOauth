"""Real-Time PostgreSQL Event Bus & LISTEN/NOTIFY Watcher."""
from __future__ import annotations

import asyncio
import json
import select
import threading
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Dict, List, Optional

from loguru import logger


class RealtimePostgresBus:
    """Broadcasts DB mutations in real time via SSE queues and PostgreSQL LISTEN/NOTIFY."""

    CHANNEL = "sentinel_events"

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._subscribers: Dict[str, List[tuple[asyncio.AbstractEventLoop, asyncio.Queue[Dict[str, Any]]]]] = {}
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        self._stop_event = threading.Event()
        self._watch_thread: Optional[threading.Thread] = None
        self._listener_active: bool = False

    def publish(
        self,
        event_type: str,
        *,
        user_id: Optional[str] = None,
        collection: str = "",
        data: Optional[Dict[str, Any]] = None,
    ) -> None:
        payload = {
            "event": event_type,
            "collection": collection,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": data or {},
        }
        self._dispatch_local(user_id=user_id, payload=payload)

        try:
            from app.core.sse_redis import is_sse_redis_enabled_for_current_loop, publish_sse_event

            if is_sse_redis_enabled_for_current_loop():
                loop = asyncio.get_running_loop()
                channel = f"pg:events:{user_id or 'global'}"
                t = loop.create_task(publish_sse_event(channel, payload))
                with self._lock:
                    self._bg_tasks.add(t)
                t.add_done_callback(lambda done: self._discard_task(done))
        except RuntimeError:
            pass

    def _dispatch_local(self, *, user_id: Optional[str], payload: Dict[str, Any]) -> None:
        targets = [user_id, "*"] if user_id else ["*"]
        with self._lock:
            subs: List[tuple[asyncio.AbstractEventLoop, asyncio.Queue[Dict[str, Any]]]] = []
            for key in targets:
                subs.extend(self._subscribers.get(key, []))

        for loop, q in subs:
            try:
                if not loop.is_closed():
                    loop.call_soon_threadsafe(q.put_nowait, payload)
            except Exception:
                pass

    def _discard_task(self, task: asyncio.Task[Any]) -> None:
        with self._lock:
            self._bg_tasks.discard(task)

    async def subscribe(self, user_id: str) -> AsyncIterator[Dict[str, Any]]:
        loop = asyncio.get_running_loop()
        q: asyncio.Queue[Dict[str, Any]] = asyncio.Queue()
        with self._lock:
            self._subscribers.setdefault(user_id, []).append((loop, q))
        try:
            yield {
                "event": "connected",
                "collection": "system",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "data": {"user_id": user_id, "pg_listener": self._listener_active},
            }
            while True:
                try:
                    item = await asyncio.wait_for(q.get(), timeout=20.0)
                    yield item
                except asyncio.TimeoutError:
                    yield {
                        "event": "heartbeat",
                        "collection": "system",
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "data": {"ok": True},
                    }
        finally:
            with self._lock:
                cur = self._subscribers.get(user_id, [])
                self._subscribers[user_id] = [(l, x) for (l, x) in cur if x is not q]

    def _listen_loop(self, dsn: str) -> None:
        import psycopg2

        # psycopg2 expects libpq URI without +psycopg2
        clean_dsn = dsn.replace("postgresql+psycopg2://", "postgresql://", 1)
        while not self._stop_event.is_set():
            conn = None
            try:
                conn = psycopg2.connect(clean_dsn)
                conn.set_isolation_level(psycopg2.extensions.ISOLATION_LEVEL_AUTOCOMMIT)
                cur = conn.cursor()
                cur.execute(f"LISTEN {self.CHANNEL};")
                self._listener_active = True
                while not self._stop_event.is_set():
                    if select.select([conn], [], [], 1.0) == ([], [], []):
                        continue
                    conn.poll()
                    while conn.notifies:
                        notify = conn.notifies.pop(0)
                        try:
                            msg = json.loads(notify.payload)
                            self._dispatch_local(
                                user_id=msg.get("user_id"),
                                payload={
                                    "event": msg.get("event", "db_update"),
                                    "collection": msg.get("collection", ""),
                                    "timestamp": msg.get("timestamp", datetime.now(timezone.utc).isoformat()),
                                    "data": msg.get("data") or {},
                                },
                            )
                        except Exception:
                            pass
            except Exception as err:
                self._listener_active = False
                if self._stop_event.wait(3.0):
                    break
                logger.debug(f"PostgreSQL LISTEN reconnect loop: {err}")
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass

    def start_listener(self, database_url: str) -> None:
        if not database_url or database_url.startswith("sqlite"):
            self._listener_active = False
            return
        with self._lock:
            if self._watch_thread is not None and self._watch_thread.is_alive():
                return
            self._stop_event.clear()
            self._watch_thread = threading.Thread(
                target=self._listen_loop,
                args=(database_url,),
                name="postgres-listen-notify",
                daemon=True,
            )
            self._watch_thread.start()

    def stop_listener(self) -> None:
        self._stop_event.set()
        self._listener_active = False
        with self._lock:
            t = self._watch_thread
            self._watch_thread = None
        if t is not None and t.is_alive():
            t.join(timeout=2.0)

    async def aclose(self) -> None:
        self.stop_listener()
        with self._lock:
            tasks = [t for t in self._bg_tasks if not t.done()]
        if tasks:
            _, pending = await asyncio.wait(tasks, timeout=1.5)
            for t in pending:
                t.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "listener_active": self._listener_active,
                "subscriber_count": sum(len(v) for v in self._subscribers.values()),
            }


realtime_bus = RealtimePostgresBus()
