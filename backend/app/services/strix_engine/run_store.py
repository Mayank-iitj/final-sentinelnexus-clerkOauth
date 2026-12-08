"""Real-Time Run State Store, Disk Persistence & SSE Event Bus."""
from __future__ import annotations

import asyncio
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional

from loguru import logger

_DEFAULT_RUNS_DIR = Path(
    os.environ.get(
        "STRIX_RUNS_DIR",
        str(Path(__file__).resolve().parents[3] / "strix_runs"),
    )
)


class StrixRunStore:
    """Manages active/completed Strix runs, SSE subscribers, and JSON artifacts."""

    def __init__(self, runs_dir: Optional[Path] = None) -> None:
        self.runs_dir = runs_dir or _DEFAULT_RUNS_DIR
        self._lock = threading.RLock()
        self._runs: Dict[str, Dict[str, Any]] = {}
        self._coordinators: Dict[str, Any] = {}
        self._tasks: Dict[str, asyncio.Task[Any]] = {}
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        self._events: Dict[str, List[Dict[str, Any]]] = {}
        self._subscribers: Dict[str, List[tuple[asyncio.AbstractEventLoop, asyncio.Queue[Optional[Dict[str, Any]]]]]] = {}
        self._hydrate_existing()

    def _hydrate_existing(self) -> None:
        if not self.runs_dir.is_dir():
            return
        for run_file in sorted(self.runs_dir.glob("*/run_state.json")):
            try:
                data = json.loads(run_file.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("run_id"):
                    self._runs[data["run_id"]] = data
            except Exception as err:
                logger.debug(f"Skipping unreadable Strix run file {run_file}: {err}")

    def create_run(self, run_record: Dict[str, Any], coordinator: Any) -> None:
        run_id = run_record["run_id"]
        with self._lock:
            self._runs[run_id] = run_record
            self._coordinators[run_id] = coordinator
            self._events[run_id] = []
        self.persist_run(run_id)

    def update_run(self, run_id: str, updates: Dict[str, Any], *, persist: bool = False) -> Optional[Dict[str, Any]]:
        with self._lock:
            run = self._runs.get(run_id)
            if run is None:
                return None
            run.update(updates)
            run["updated_at"] = datetime.now(timezone.utc).isoformat()
            snap = dict(run)
        if persist:
            self.persist_run(run_id)
        return snap

    def get_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            run = self._runs.get(run_id)
            if run is None:
                disk_file = self.runs_dir / run_id / "run_state.json"
                if disk_file.is_file():
                    try:
                        loaded = json.loads(disk_file.read_text(encoding="utf-8"))
                        if isinstance(loaded, dict):
                            self._runs[run_id] = loaded
                            run = loaded
                    except Exception:
                        pass
            if run is None:
                return None
            snap = dict(run)
            coord = self._coordinators.get(run_id)
            if coord is not None:
                coord_snap = coord.snapshot()
                snap["agents"] = coord_snap["agents"]
                snap["notes"] = coord_snap["notes"]
                snap["test_objects"] = coord_snap["test_objects"]
                snap["execution_log"] = coord_snap["execution_log"]
                snap["turns_used"] = coord_snap["turns_used"]
                snap["max_turns"] = coord_snap["max_turns"]
                snap["paused"] = coord_snap["paused"]
                snap["stopped"] = coord_snap["stopped"]
            return snap

    def get_coordinator(self, run_id: str) -> Any:
        with self._lock:
            return self._coordinators.get(run_id)

    def list_runs(self, *, user_id: Optional[str] = None, limit: int = 30) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._runs.values())
        if user_id:
            items = [r for r in items if not r.get("user_id") or r.get("user_id") == user_id]
        items.sort(key=lambda r: r.get("created_at", ""), reverse=True)
        return [
            {
                "run_id": r["run_id"],
                "target": r.get("target"),
                "scan_mode": r.get("scan_mode"),
                "status": r.get("status"),
                "phase": r.get("phase"),
                "finding_count": len(r.get("findings") or []),
                "cvss_max": r.get("cvss_max"),
                "coverage_complete": (r.get("coverage") or {}).get("complete"),
                "created_at": r.get("created_at"),
                "updated_at": r.get("updated_at"),
            }
            for r in items[:limit]
        ]

    def attach_task(self, run_id: str, task: asyncio.Task[Any]) -> None:
        with self._lock:
            self._tasks[run_id] = task

        def _cleanup(done: asyncio.Task[Any]) -> None:
            with self._lock:
                if self._tasks.get(run_id) is done:
                    self._tasks.pop(run_id, None)

        task.add_done_callback(_cleanup)

    async def aclose(self, timeout: float = 2.0) -> None:
        """Drain or cancel pending run and Redis SSE tasks bound to the closing loop."""
        try:
            current_loop = asyncio.get_running_loop()
        except RuntimeError:
            current_loop = None

        with self._lock:
            candidates = list(self._bg_tasks) + list(self._tasks.values())
        pending = [
            t for t in candidates
            if not t.done() and (current_loop is None or t.get_loop() is current_loop)
        ]
        if not pending:
            return
        _, still_pending = await asyncio.wait(pending, timeout=timeout)
        for t in still_pending:
            t.cancel()
        if still_pending:
            await asyncio.gather(*still_pending, return_exceptions=True)

    def publish_event(self, run_id: str, event_type: str, data: Dict[str, Any]) -> None:
        event = {
            "event": event_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": data,
        }
        with self._lock:
            buf = self._events.setdefault(run_id, [])
            buf.append(event)
            if len(buf) > 500:
                del buf[: len(buf) - 500]
            subs = list(self._subscribers.get(run_id, []))

        for loop, queue in subs:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, event)
            except Exception:
                pass

        try:
            from app.core.sse_redis import is_sse_redis_enabled_for_current_loop, publish_sse_event

            if is_sse_redis_enabled_for_current_loop():
                loop = asyncio.get_running_loop()
                t = loop.create_task(publish_sse_event(f"strix:run:{run_id}", event))
                with self._lock:
                    self._bg_tasks.add(t)

                def _discard_bg(done: asyncio.Task[Any]) -> None:
                    with self._lock:
                        self._bg_tasks.discard(done)

                t.add_done_callback(_discard_bg)
        except RuntimeError:
            pass

    def close_stream(self, run_id: str) -> None:
        with self._lock:
            subs = list(self._subscribers.get(run_id, []))
        for loop, queue in subs:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, None)
            except Exception:
                pass

    async def subscribe(self, run_id: str) -> AsyncIterator[Dict[str, Any]]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[Optional[Dict[str, Any]]] = asyncio.Queue()
        with self._lock:
            history = list(self._events.get(run_id, []))
            run = self._runs.get(run_id)
            is_terminal = bool(run and run.get("status") in {"completed", "failed", "stopped"})
            if not is_terminal:
                self._subscribers.setdefault(run_id, []).append((loop, queue))

        try:
            for ev in history:
                yield ev
            if is_terminal:
                return
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield item
        finally:
            with self._lock:
                subs = self._subscribers.get(run_id, [])
                self._subscribers[run_id] = [(l, q) for (l, q) in subs if q is not queue]

    def persist_run(self, run_id: str) -> None:
        snap = self.get_run(run_id)
        if snap is None:
            return
        try:
            run_dir = self.runs_dir / run_id
            run_dir.mkdir(parents=True, exist_ok=True)
            tmp = run_dir / "run_state.json.tmp"
            target = run_dir / "run_state.json"
            tmp.write_text(json.dumps(snap, indent=2, default=str), encoding="utf-8")
            tmp.replace(target)
            if snap.get("sarif"):
                (run_dir / "findings.sarif").write_text(
                    json.dumps(snap["sarif"], indent=2, default=str),
                    encoding="utf-8",
                )
        except Exception as err:
            logger.warning(f"Failed persisting Strix run {run_id}: {err}")


_STORE = StrixRunStore()


def get_run_store() -> StrixRunStore:
    return _STORE
