"""Coverage Ledger & Machine-Observed Gap Auditor (Strix coverage.py port)."""
from __future__ import annotations

import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

VALID_OUTCOMES = (
    "reported",
    "no_issue_found",
    "ruled_out",
    "not_applicable",
    "needs_follow_up",
)

OUTCOME_LABELS: Dict[str, str] = {
    "reported": "Finding reported",
    "no_issue_found": "No issue identified",
    "ruled_out": "Ruled out",
    "not_applicable": "Not applicable",
    "needs_follow_up": "Requires further review",
}

SKILL_PHRASINGS: Dict[str, tuple[str, ...]] = {
    "agentic_system_security": ("agentic", "agent tool", "mcp", "confused deputy", "tool invocation"),
    "argument_injection": ("argument injection", "option injection", "argv"),
    "authentication_jwt": ("authentication", "jwt", "session", "token"),
    "broken_function_level_authorization": ("function level authorization", "authorization", "access control", "privilege escalation", "bfla"),
    "browser_security": ("browser", "postmessage", "xs leak", "service worker", "cors"),
    "business_logic": ("business logic", "logic flaw"),
    "csrf": ("csrf", "cross site request forgery"),
    "header_injection": ("header injection", "host header", "crlf", "security headers"),
    "http_request_smuggling": ("request smuggling", "desync"),
    "idor": ("idor", "object level authorization", "bola", "direct object reference"),
    "information_disclosure": ("information disclosure", "information leak", "sensitive data", "data exposure", "secret"),
    "insecure_deserialization": ("deserialization",),
    "insecure_file_uploads": ("file upload",),
    "llm_prompt_injection": ("prompt injection",),
    "mass_assignment": ("mass assignment", "parameter binding"),
    "nosql_injection": ("nosql",),
    "open_redirect": ("redirect", "open redirect"),
    "path_traversal_lfi_rfi": ("path traversal", "directory traversal", "file inclusion", "lfi", "rfi"),
    "prototype_pollution": ("prototype pollution",),
    "race_conditions": ("race condition", "toctou"),
    "rce": ("rce", "remote code execution", "code execution", "command injection"),
    "semantic_confusion": ("semantic confusion", "parser differential", "normalization"),
    "sql_injection": ("sql injection", "sqli"),
    "ssrf": ("ssrf", "server side request forgery"),
    "ssti": ("ssti", "template injection"),
    "subdomain_takeover": ("subdomain takeover",),
    "weak_password_detection": ("password", "credential", "brute force"),
    "xss": ("xss", "cross site scripting", "script injection"),
    "xxe": ("xxe", "xml external entity", "xml entity"),
}


def _skill_matches_row(skill_name: str, row: Dict[str, Any]) -> bool:
    bare = skill_name.split("/")[-1]
    phrasings = SKILL_PHRASINGS.get(bare, (bare.replace("_", " "),))
    haystack = " ".join(
        str(row.get(k, "") or "") for k in ("surface", "vulnerability_class", "technique", "evidence")
    ).lower()
    for phrase in phrasings:
        words = phrase.lower().split()
        if words and all(w in haystack for w in words):
            return True
    return False


class CoverageLedger:
    """Tracks agent-reported coverage alongside machine-observed execution facts."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._entries: List[Dict[str, Any]] = []

    def record(
        self,
        *,
        surface: str,
        vulnerability_class: str,
        outcome: str,
        evidence: str = "",
        agent_id: str = "root",
        agent_name: str = "Orchestrator",
        finding_ids: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        norm_outcome = outcome if outcome in VALID_OUTCOMES else "needs_follow_up"
        entry = {
            "id": uuid.uuid4().hex[:8],
            "surface": surface,
            "vulnerability_class": vulnerability_class,
            "outcome": norm_outcome,
            "outcome_label": OUTCOME_LABELS[norm_outcome],
            "evidence": evidence[:400],
            "agent_id": agent_id,
            "agent_name": agent_name,
            "finding_ids": list(finding_ids or []),
            "source": "agent_reported",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        with self._lock:
            self._entries.append(entry)
        return entry

    def entries(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(e) for e in self._entries]

    def build_document(
        self,
        *,
        carried_vulnerability_skills: List[str],
        agents_snapshot: List[Dict[str, Any]],
        run_status: str,
        findings_count: int,
    ) -> Dict[str, Any]:
        rows = self.entries()
        incomplete_agents = [
            a for a in agents_snapshot
            if a.get("status") in {"crashed", "stopped", "running", "waiting", "failed"}
        ]
        complete = (
            run_status == "completed"
            and len(incomplete_agents) == 0
        )

        gaps: List[Dict[str, Any]] = []
        covered_skills: List[str] = []
        for skill in carried_vulnerability_skills:
            bare = skill.split("/")[-1]
            if any(_skill_matches_row(bare, r) for r in rows):
                covered_skills.append(bare)
            else:
                gaps.append(
                    {
                        "skill": bare,
                        "reason": f"Carried vulnerability skill '{bare}' has no matching coverage ledger entry.",
                        "source": "machine_observed",
                    }
                )

        summary_by_outcome: Dict[str, int] = {k: 0 for k in VALID_OUTCOMES}
        for r in rows:
            summary_by_outcome[r["outcome"]] = summary_by_outcome.get(r["outcome"], 0) + 1

        return {
            "schema_version": 1,
            "complete": complete and len(gaps) == 0,
            "run_status": run_status,
            "findings_count": findings_count,
            "summary": {
                "total_entries": len(rows),
                "by_outcome": summary_by_outcome,
                "covered_skills_count": len(covered_skills),
                "gap_count": len(gaps),
            },
            "agent_reported": rows,
            "machine_observed": {
                "source": "machine_observed",
                "agents_total": len(agents_snapshot),
                "incomplete_agents": [a.get("name") for a in incomplete_agents],
                "carried_skills": [s.split("/")[-1] for s in carried_vulnerability_skills],
                "covered_skills": covered_skills,
            },
            "gaps": gaps,
        }
