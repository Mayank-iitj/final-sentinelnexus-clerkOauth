"""Adviser & Reflector Self-Healing Agents (ported from PentAGI prompts/adviser & reflector)."""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from app.services.pentagi_engine.failover import FailoverLLM


class ReflectorAgent:
    """Repairs malformed JSON / unstructured LLM completion outputs into valid schema dicts/lists."""

    @staticmethod
    def repair_json(raw_text: str, *, expected_type: str = "object") -> Any:
        if not raw_text:
            return {} if expected_type == "object" else []
        cleaned = raw_text.strip()
        if "```" in cleaned:
            parts = cleaned.split("```")
            for chunk in parts:
                c = chunk.lstrip("jsonJSON").strip()
                if c.startswith("{") or c.startswith("["):
                    cleaned = c
                    break

        open_ch, close_ch = ("{", "}") if expected_type == "object" else ("[", "]")
        s = cleaned.find(open_ch)
        e = cleaned.rfind(close_ch)
        if s != -1 and e > s:
            try:
                parsed = json.loads(cleaned[s : e + 1])
                if (expected_type == "object" and isinstance(parsed, dict)) or (
                    expected_type == "array" and isinstance(parsed, list)
                ):
                    return parsed
            except json.JSONDecodeError:
                pass
        return {} if expected_type == "object" else []


class AdviserAgent:
    """Strategic solution optimization adviser invoked when subtasks stall or yield zero findings."""

    def __init__(self, llm: Optional[FailoverLLM] = None) -> None:
        self.llm = llm

    def advise(
        self,
        *,
        goal: str,
        target: str,
        completed_subtasks: List[Dict[str, Any]],
        tech_stack: List[str],
        findings_count: int,
    ) -> Dict[str, Any]:
        if self.llm and self.llm.is_available and not self.llm.circuit_open:
            prompt = (
                f"Goal: {goal}\nTarget: {target}\nTech: {tech_stack}\n"
                f"Completed subtasks: {[s.get('title') for s in completed_subtasks]}\n"
                f"Findings so far: {findings_count}\n"
                f"Recommend 1-2 concrete next pivot subtasks or tool strategies. "
                f'Return JSON: {{"recommendation": "...", "suggested_subtasks": [{{"title": "...", "kind": "intel|auth|probe|sast"}}]}}'
            )
            raw = self.llm.generate(
                messages=[{"role": "user", "content": prompt}],
                persona_override="You are PentAGI Technical Solution Optimization Adviser. Output valid JSON only.",
            )
            if raw:
                parsed = ReflectorAgent.repair_json(raw, expected_type="object")
                if isinstance(parsed, dict) and parsed.get("recommendation"):
                    return {
                        "source": "llm_adviser",
                        "recommendation": str(parsed["recommendation"]),
                        "suggested_subtasks": parsed.get("suggested_subtasks") or [],
                    }

        # Deterministic tactical pivot fallback
        pivots: List[Dict[str, str]] = []
        if findings_count == 0:
            pivots.append({"title": "Pivot to API Schema & Auth Boundary Enumeration", "kind": "auth"})
        if tech_stack:
            pivots.append({"title": f"Cross-reference {tech_stack[0]} CVEs via Sploitus/OSV", "kind": "intel"})
        return {
            "source": "deterministic_adviser",
            "recommendation": "Pivot from generic probes to stack-specific CVE correlation and authentication/logic boundary testing.",
            "suggested_subtasks": pivots,
        }
