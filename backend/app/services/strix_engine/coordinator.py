"""Multi-Agent Graph Coordinator with Real-Time Event Emission (ported from Strix)."""
from __future__ import annotations

import asyncio
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

ACTIVE_STATUSES = frozenset({"running", "waiting", "budget_paused"})
TERMINAL_STATUSES = frozenset({"completed", "stopped", "crashed", "failed"})


class AgentCoordinator:
    """Tracks the Strix multi-agent tree, shared notes, test objects, and pause/stop controls."""

    def __init__(
        self,
        *,
        run_id: str,
        max_turns: int = 16,
        on_event: Optional[Callable[[str, Dict[str, Any]], None]] = None,
    ) -> None:
        self.run_id = run_id
        self.max_turns = max_turns
        self._on_event = on_event
        self._lock = threading.RLock()

        self.agents: Dict[str, Dict[str, Any]] = {}
        self.messages: List[Dict[str, Any]] = []
        self.notes: List[Dict[str, Any]] = []
        self.test_objects: List[Dict[str, Any]] = []
        self.execution_log: List[Dict[str, Any]] = []

        self.paused = False
        self.stopped = False
        self._resume_event = asyncio.Event()
        self._resume_event.set()
        self.turns_used = 0

    def _emit(self, event_type: str, payload: Dict[str, Any]) -> None:
        if self._on_event is not None:
            try:
                self._on_event(event_type, payload)
            except Exception:
                pass

    def log(self, message: str, *, agent_id: str = "root", level: str = "info") -> None:
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "agent_id": agent_id,
            "level": level,
            "message": message,
        }
        with self._lock:
            self.execution_log.append(entry)
        self._emit("log", entry)

    def create_agent(
        self,
        *,
        name: str,
        role: str,
        parent_id: Optional[str] = "root",
        skills: Optional[List[str]] = None,
        task: str = "",
        agent_id: Optional[str] = None,
    ) -> str:
        aid = agent_id or f"agent-{uuid.uuid4().hex[:6]}"
        now = datetime.now(timezone.utc).isoformat()
        node = {
            "id": aid,
            "name": name,
            "role": role,
            "parent_id": parent_id,
            "skills": list(skills or []),
            "task": task,
            "status": "running",
            "summary": "",
            "findings_count": 0,
            "open_items": [],
            "recommendations": [],
            "created_at": now,
            "updated_at": now,
        }
        with self._lock:
            self.agents[aid] = node
        self._emit("agent_update", dict(node))
        self.log(f"Spawned {name} ({role})", agent_id=aid)
        return aid

    def set_status(self, agent_id: str, status: str, *, error: str = "") -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            node = self.agents.get(agent_id)
            if not node:
                return
            node["status"] = status
            node["updated_at"] = now
            if error:
                node["error"] = error
            snap = dict(node)
        self._emit("agent_update", snap)

    def complete_agent(
        self,
        agent_id: str,
        *,
        summary: str,
        findings_count: int = 0,
        open_items: Optional[List[str]] = None,
        recommendations: Optional[List[str]] = None,
        status: str = "completed",
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            node = self.agents.get(agent_id)
            if not node:
                return
            node["status"] = status
            node["summary"] = summary
            node["findings_count"] = findings_count
            node["open_items"] = list(open_items or [])
            node["recommendations"] = list(recommendations or [])
            node["updated_at"] = now
            snap = dict(node)
        self._emit("agent_update", snap)
        self.log(f"{snap['name']} finished ({status}): {summary[:140]}", agent_id=agent_id)

    def send_message(self, *, from_id: str, to_id: str, content: str, priority: str = "normal") -> None:
        msg = {
            "id": uuid.uuid4().hex[:8],
            "from_id": from_id,
            "to_id": to_id,
            "priority": priority,
            "content": content,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        with self._lock:
            self.messages.append(msg)
        self._emit("agent_message", msg)

    def add_note(self, *, author_id: str, category: str, content: str) -> Dict[str, Any]:
        note = {
            "id": uuid.uuid4().hex[:8],
            "author_id": author_id,
            "category": category,
            "content": content,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        with self._lock:
            self.notes.append(note)
        self._emit("note", note)
        return note

    def register_test_object(self, *, kind: str, identifier: str, metadata: Optional[Dict[str, Any]] = None) -> None:
        obj = {
            "kind": kind,
            "identifier": identifier,
            "metadata": dict(metadata or {}),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        with self._lock:
            if any(o["kind"] == kind and o["identifier"] == identifier for o in self.test_objects):
                return
            self.test_objects.append(obj)
        self._emit("test_object", obj)

    def consume_turn(self) -> bool:
        with self._lock:
            if self.stopped or self.turns_used >= self.max_turns:
                return False
            self.turns_used += 1
            return True

    def pause(self) -> None:
        with self._lock:
            self.paused = True
            self._resume_event.clear()
        self.log("Run paused by operator", level="warning")

    def resume(self) -> None:
        with self._lock:
            self.paused = False
            self._resume_event.set()
        self.log("Run resumed by operator", level="info")

    def stop(self) -> None:
        with self._lock:
            self.stopped = True
            self.paused = False
            self._resume_event.set()
            for aid, node in self.agents.items():
                if node["status"] in ACTIVE_STATUSES:
                    node["status"] = "stopped"
                    node["updated_at"] = datetime.now(timezone.utc).isoformat()
        self.log("Run stopped by operator", level="warning")

    async def wait_if_paused(self) -> bool:
        """Wait while paused. Returns False if stopped."""
        if self.stopped:
            return False
        if not self.paused:
            return True
        await self._resume_event.wait()
        return not self.stopped

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "agents": [dict(a) for a in self.agents.values()],
                "messages": list(self.messages[-100:]),
                "notes": list(self.notes[-100:]),
                "test_objects": list(self.test_objects[-200:]),
                "execution_log": list(self.execution_log[-300:]),
                "turns_used": self.turns_used,
                "max_turns": self.max_turns,
                "paused": self.paused,
                "stopped": self.stopped,
            }
