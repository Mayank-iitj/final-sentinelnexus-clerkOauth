"""LLM Provider Circuit-Breaker & Failover Wrapper (ported from PentAGI failover.go)."""
from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, List, Optional

from loguru import logger

from app.services.llm_service import LLMService


class FailoverLLM:
    """Wraps LLMService with circuit-breaker tracking and failover switch notifications."""

    def __init__(
        self,
        llm_service: Optional[LLMService] = None,
        *,
        failure_threshold: int = 3,
        cooldown_seconds: float = 60.0,
        on_switch: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> None:
        self.llm = llm_service or LLMService()
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self.on_switch = on_switch
        self._lock = threading.RLock()
        self._consecutive_failures = 0
        self._circuit_open_until = 0.0
        self.switch_events: List[Dict[str, Any]] = []

    @property
    def is_available(self) -> bool:
        return bool(getattr(self.llm, "_available", False))

    @property
    def circuit_open(self) -> bool:
        with self._lock:
            return time.monotonic() < self._circuit_open_until

    def _record_success(self) -> None:
        with self._lock:
            self._consecutive_failures = 0
            self._circuit_open_until = 0.0

    def _record_failure(self, reason: str) -> None:
        with self._lock:
            self._consecutive_failures += 1
            if self._consecutive_failures >= self.failure_threshold:
                self._circuit_open_until = time.monotonic() + self.cooldown_seconds
                ev = {
                    "from": getattr(self.llm, "default_model", "primary"),
                    "to": "deterministic_fallback",
                    "reason": reason[:200],
                    "cooldown_s": self.cooldown_seconds,
                }
                self.switch_events.append(ev)
                if self.on_switch:
                    try:
                        self.on_switch(ev)
                    except Exception:
                        pass

    def generate(
        self,
        messages: List[Dict[str, str]],
        *,
        persona_override: Optional[str] = None,
        use_fast_model: bool = True,
    ) -> Optional[str]:
        if not self.is_available or self.circuit_open:
            return None
        try:
            resp = self.llm.generate_chat_response(
                messages=messages,
                persona_override=persona_override,
                use_fast_model=use_fast_model,
            )
            if not resp or resp.startswith("Error:"):
                self._record_failure(resp or "Empty response")
                return None
            self._record_success()
            return resp
        except Exception as err:
            logger.debug(f"FailoverLLM call error: {err}")
            self._record_failure(str(err))
            return None
