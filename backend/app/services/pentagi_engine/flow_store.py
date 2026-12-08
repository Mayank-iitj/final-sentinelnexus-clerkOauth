"""PentAGI Real-Time Flow Store, Cross-Worker Disk Hydration & SSE Pub/Sub."""
from __future__ import annotations

import asyncio
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional

from loguru import logger

from app.core.sse_redis import is_sse_redis_enabled_for_current_loop, publish_sse_event

_DEFAULT_FLOWS_DIR = Path(
    os.environ.get(
        "PENTAGI_RUNS_DIR",
        str(Path(__file__).resolve().parents[3] / "pentagi_runs"),
    )
)


class PentagiFlowStore:
    """Manages hierarchical Flow -> Task -> Subtask state, SSE streams, and disk persistence."""

    def __init__(self, flows_dir: Optional[Path] = None) -> None:
        self.flows_dir = flows_dir or _DEFAULT_FLOWS_DIR
        self._lock = threading.RLock()
        self._flows: Dict[str, Dict[str, Any]] = {}
        self._controls: Dict[str, Dict[str, Any]] = {}
        self._tasks: Dict[str, asyncio.Task[Any]] = {}
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        self._events: Dict[str, List[Dict[str, Any]]] = {}
        self._subscribers: Dict[str, List[tuple[asyncio.AbstractEventLoop, asyncio.Queue[Optional[Dict[str, Any]]]]]] = {}
        self._hydrate_existing()

    def _hydrate_existing(self) -> None:
        if not self.flows_dir.is_dir():
            return
        for fpath in sorted(self.flows_dir.glob("*/flow_state.json")):
            try:
                data = json.loads(fpath.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("flow_id"):
                    self._flows[data["flow_id"]] = data
            except Exception as err:
                logger.debug(f"Skipping unreadable PentAGI flow file {fpath}: {err}")

    def create_flow(self, record: Dict[str, Any]) -> None:
        fid = record["flow_id"]
        ev = asyncio.Event()
        ev.set()
        with self._lock:
            self._flows[fid] = record
            self._events[fid] = []
            self._controls[fid] = {"paused": False, "stopped": False, "resume_event": ev}
        self.persist_flow(fid)

    def update_flow(self, flow_id: str, updates: Dict[str, Any], *, persist: bool = False) -> Optional[Dict[str, Any]]:
        with self._lock:
            flow = self._flows.get(flow_id)
            if flow is None:
                return None
            flow.update(updates)
            flow["updated_at"] = datetime.now(timezone.utc).isoformat()
            snap = dict(flow)
        if persist:
            self.persist_flow(flow_id)
        return snap

    def get_flow(self, flow_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            flow = self._flows.get(flow_id)
            if flow is None:
                disk = self.flows_dir / flow_id / "flow_state.json"
                if disk.is_file():
                    try:
                        loaded = json.loads(disk.read_text(encoding="utf-8"))
                        if isinstance(loaded, dict):
                            self._flows[flow_id] = loaded
                            flow = loaded
                    except Exception:
                        pass
            return dict(flow) if flow is not None else None

    def list_flows(self, *, user_id: Optional[str] = None, limit: int = 30) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._flows.values())
        if user_id:
            items = [f for f in items if not f.get("user_id") or f.get("user_id") == user_id]
        items.sort(key=lambda r: r.get("created_at", ""), reverse=True)
        return [
            {
                "flow_id": f["flow_id"],
                "target": f.get("target"),
                "goal": f.get("goal"),
                "status": f.get("status"),
                "subtasks_total": len(f.get("subtasks") or []),
                "subtasks_completed": sum(1 for s in (f.get("subtasks") or []) if s.get("status") == "completed"),
                "finding_count": len(f.get("findings") or []),
                "created_at": f.get("created_at"),
                "updated_at": f.get("updated_at"),
            }
            for f in items[:limit]
        ]

    def attach_task(self, flow_id: str, task: asyncio.Task[Any]) -> None:
        with self._lock:
            self._tasks[flow_id] = task

        def _cleanup(done: asyncio.Task[Any]) -> None:
            with self._lock:
                if self._tasks.get(flow_id) is done:
                    self._tasks.pop(flow_id, None)

        task.add_done_callback(_cleanup)

    async def aclose(self, timeout: float = 2.0) -> None:
        """Drain or cancel pending flow and Redis SSE tasks bound to the closing loop."""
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

    def pause(self, flow_id: str) -> bool:
        with self._lock:
            ctrl = self._controls.get(flow_id)
            if not ctrl:
                return False
            ctrl["paused"] = True
            ctrl["resume_event"].clear()
        self.update_flow(flow_id, {"status": "paused"})
        self.publish_event(flow_id, "log", {"message": "Flow paused by operator", "level": "warning"})
        return True

    def resume(self, flow_id: str) -> bool:
        with self._lock:
            ctrl = self._controls.get(flow_id)
            if not ctrl:
                return False
            ctrl["paused"] = False
            ctrl["resume_event"].set()
        self.update_flow(flow_id, {"status": "running"})
        self.publish_event(flow_id, "log", {"message": "Flow resumed by operator", "level": "info"})
        return True

    def stop(self, flow_id: str) -> bool:
        with self._lock:
            ctrl = self._controls.get(flow_id)
            if not ctrl:
                return False
            ctrl["stopped"] = True
            ctrl["paused"] = False
            ctrl["resume_event"].set()
        self.update_flow(flow_id, {"status": "stopped"}, persist=True)
        self.publish_event(flow_id, "stopped", {"flow_id": flow_id})
        self.close_stream(flow_id)
        return True

    async def wait_if_paused(self, flow_id: str) -> bool:
        with self._lock:
            ctrl = self._controls.get(flow_id)
            if not ctrl:
                return True
            if ctrl["stopped"]:
                return False
            paused = ctrl["paused"]
            ev = ctrl["resume_event"]
        if not paused:
            return True
        await ev.wait()
        with self._lock:
            return not self._controls.get(flow_id, {}).get("stopped", False)

    def publish_event(self, flow_id: str, event_type: str, data: Dict[str, Any]) -> None:
        ev = {
            "event": event_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": data,
        }
        with self._lock:
            buf = self._events.setdefault(flow_id, [])
            buf.append(ev)
            if len(buf) > 500:
                del buf[: len(buf) - 500]
            subs = list(self._subscribers.get(flow_id, []))

        for loop, q in subs:
            try:
                loop.call_soon_threadsafe(q.put_nowait, ev)
            except Exception:
                pass

        try:
            if is_sse_redis_enabled_for_current_loop():
                loop = asyncio.get_running_loop()
                t = loop.create_task(publish_sse_event(f"pentagi:flow:{flow_id}", ev))
                with self._lock:
                    self._bg_tasks.add(t)

                def _discard_bg(done: asyncio.Task[Any]) -> None:
                    with self._lock:
                        self._bg_tasks.discard(done)

                t.add_done_callback(_discard_bg)
        except RuntimeError:
            pass

    def close_stream(self, flow_id: str) -> None:
        with self._lock:
            subs = list(self._subscribers.get(flow_id, []))
        for loop, q in subs:
            try:
                loop.call_soon_threadsafe(q.put_nowait, None)
            except Exception:
                pass

    async def subscribe(self, flow_id: str) -> AsyncIterator[Dict[str, Any]]:
        loop = asyncio.get_running_loop()
        q: asyncio.Queue[Optional[Dict[str, Any]]] = asyncio.Queue()
        with self._lock:
            history = list(self._events.get(flow_id, []))
            flow = self._flows.get(flow_id)
            is_terminal = bool(flow and flow.get("status") in {"completed", "failed", "stopped"})
            if not is_terminal:
                self._subscribers.setdefault(flow_id, []).append((loop, q))

        try:
            for item in history:
                yield item
            if is_terminal:
                return
            while True:
                item = await q.get()
                if item is None:
                    break
                yield item
        finally:
            with self._lock:
                subs = self._subscribers.get(flow_id, [])
                self._subscribers[flow_id] = [(l, x) for (l, x) in subs if x is not q]

    def persist_flow(self, flow_id: str) -> None:
        snap = self.get_flow(flow_id)
        if snap is None:
            return
        try:
            fdir = self.flows_dir / flow_id
            fdir.mkdir(parents=True, exist_ok=True)
            tmp = fdir / "flow_state.json.tmp"
            target = fdir / "flow_state.json"
            tmp.write_text(json.dumps(snap, indent=2, default=str), encoding="utf-8")
            tmp.replace(target)
        except Exception as err:
            logger.warning(f"Failed persisting PentAGI flow {flow_id}: {err}")


_FLOW_STORE = PentagiFlowStore()


def get_flow_store() -> PentagiFlowStore:
    return _FLOW_STORE
