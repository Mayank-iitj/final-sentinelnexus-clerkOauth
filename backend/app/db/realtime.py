"""Real-Time MongoDB Event Bus & Optional Replica-Set Change Stream Watcher."""
from __future__ import annotations

import asyncio
import threading
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Dict, List, Optional

from loguru import logger
from pymongo.database import Database


class RealtimeMongoBus:
    """Broadcasts DB mutations in real time via SSE queues and MongoDB Change Streams."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._subscribers: Dict[str, List[tuple[asyncio.AbstractEventLoop, asyncio.Queue[Dict[str, Any]]]]] = {}
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        self._stop_event = threading.Event()
        self._watch_thread: Optional[threading.Thread] = None
        self._change_stream_active: bool = False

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

        try:
            from app.core.sse_redis import is_sse_redis_enabled_for_current_loop, publish_sse_event

            if is_sse_redis_enabled_for_current_loop():
                loop = asyncio.get_running_loop()
                channel = f"mongo:events:{user_id or 'global'}"
                t = loop.create_task(publish_sse_event(channel, payload))
                with self._lock:
                    self._bg_tasks.add(t)
                t.add_done_callback(lambda done: self._discard_task(done))
        except RuntimeError:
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
                "data": {"user_id": user_id, "change_stream": self._change_stream_active},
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

    def _watch_loop(self, db: Database) -> None:
        resume_token = None
        while not self._stop_event.is_set():
            try:
                kwargs: Dict[str, Any] = {"full_document": "updateLookup", "max_await_time_ms": 1000}
                if resume_token is not None:
                    kwargs["resume_after"] = resume_token
                with db.watch(**kwargs) as stream:
                    self._change_stream_active = True
                    while not self._stop_event.is_set():
                        change = stream.try_next()
                        if change is None:
                            continue
                        resume_token = stream.resume_token
                        op = change.get("operationType", "update")
                        coll = (change.get("ns") or {}).get("coll", "")
                        doc = change.get("fullDocument") or {}
                        uid = doc.get("user_id") or doc.get("owner_id")
                        self.publish(
                            f"db_{op}",
                            user_id=str(uid) if uid else None,
                            collection=coll,
                            data={"id": doc.get("id"), "operation": op},
                        )
            except Exception as err:
                self._change_stream_active = False
                if self._stop_event.wait(3.0):
                    break
                logger.debug(f"MongoDB Change Stream reconnect loop: {err}")

    def start_change_stream(self, db: Database) -> None:
        try:
            hello = db.client.admin.command("hello")
            if not hello.get("setName"):
                self._change_stream_active = False
                return
        except Exception:
            self._change_stream_active = False
            return

        with self._lock:
            if self._watch_thread is not None and self._watch_thread.is_alive():
                return
            self._stop_event.clear()
            self._watch_thread = threading.Thread(
                target=self._watch_loop,
                args=(db,),
                name="mongo-change-stream",
                daemon=True,
            )
            self._watch_thread.start()

    def stop_change_stream(self) -> None:
        self._stop_event.set()
        self._change_stream_active = False
        with self._lock:
            t = self._watch_thread
            self._watch_thread = None
        if t is not None and t.is_alive():
            t.join(timeout=2.0)

    async def aclose(self) -> None:
        self.stop_change_stream()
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
                "change_stream_active": self._change_stream_active,
                "subscriber_count": sum(len(v) for v in self._subscribers.values()),
            }


realtime_bus = RealtimeMongoBus()
