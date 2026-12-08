"""Semantic Vulnerability Deduplication (Strix LLM Judge + Deterministic Fallback)."""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from loguru import logger

from app.services.dedup import fingerprint
from app.services.llm_service import LLMService

DEDUPE_SYSTEM_PROMPT = """You are an expert vulnerability report deduplication judge.
Determine if a candidate vulnerability report describes the SAME vulnerability as any existing report.

SAME VULNERABILITY means:
- Same root cause and affected component/endpoint/parameter/file
- Would be fixed by the same code change/patch

NOT DUPLICATES if:
- Different endpoints or parameters even with the same vulnerability class
- Different auth boundaries (authenticated vs unauthenticated)
- Different CVE or package/ecosystem

Respond ONLY with JSON:
{"is_duplicate": false, "duplicate_id": "", "confidence": 0.9, "reason": "..."}"""


def _extract_json(text: str) -> Optional[Dict[str, Any]]:
    raw = text.strip()
    if "```" in raw:
        raw = raw.split("```json")[-1].split("```")[0].strip()
    start = raw.find("{")
    end = raw.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        parsed = json.loads(raw[start : end + 1])
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


class SemanticDeduplicator:
    """Combines deterministic SHA-256 fingerprinting with Strix's LLM semantic judge."""

    def __init__(self, llm_service: Optional[LLMService] = None, use_llm: bool = True) -> None:
        self.llm = llm_service
        self.use_llm = use_llm

    @staticmethod
    def deterministic_key(finding: Dict[str, Any]) -> str:
        target = str(finding.get("target") or finding.get("endpoint") or "")
        ftype = str(finding.get("finding_type") or finding.get("cwe") or finding.get("title") or "")
        evidence = str(
            finding.get("parameter")
            or finding.get("endpoint")
            or finding.get("evidence")
            or finding.get("poc_description")
            or ""
        )
        return fingerprint(
            scan_target=target,
            finding_type=ftype,
            evidence=evidence,
            line_number=finding.get("line_number"),
        )

    def _semantic_check_llm(
        self, candidate: Dict[str, Any], existing: List[Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        if not self.use_llm or self.llm is None or not getattr(self.llm, "_available", False):
            return None
        if not existing:
            return None

        compact_existing = [
            {
                "id": e.get("id"),
                "title": e.get("title"),
                "finding_type": e.get("finding_type"),
                "endpoint": e.get("endpoint"),
                "method": e.get("method"),
                "parameter": e.get("parameter"),
                "cve": e.get("cve"),
                "technical_analysis": str(e.get("technical_analysis", ""))[:400],
            }
            for e in existing[-15:]
        ]
        compact_candidate = {
            "title": candidate.get("title"),
            "finding_type": candidate.get("finding_type"),
            "endpoint": candidate.get("endpoint"),
            "method": candidate.get("method"),
            "parameter": candidate.get("parameter"),
            "cve": candidate.get("cve"),
            "technical_analysis": str(candidate.get("technical_analysis", ""))[:400],
        }
        prompt = (
            f"Candidate:\n{json.dumps(compact_candidate)}\n\n"
            f"Existing reports:\n{json.dumps(compact_existing)}"
        )
        try:
            resp = self.llm.generate_chat_response(
                messages=[{"role": "user", "content": prompt}],
                persona_override=DEDUPE_SYSTEM_PROMPT,
                use_fast_model=True,
            )
            if resp.startswith("Error:"):
                return None
            return _extract_json(resp)
        except Exception as err:
            logger.debug(f"Semantic dedupe LLM call skipped: {err}")
            return None

    def deduplicate(self, candidates: List[Dict[str, Any]]) -> Dict[str, Any]:
        kept: List[Dict[str, Any]] = []
        dropped: List[Dict[str, Any]] = []
        seen_hashes: Dict[str, str] = {}

        for item in candidates:
            fp = self.deterministic_key(item)
            item["fingerprint"] = fp
            if fp in seen_hashes:
                dropped.append(
                    {
                        "id": item.get("id"),
                        "title": item.get("title"),
                        "duplicate_of": seen_hashes[fp],
                        "reason": "Exact deterministic fingerprint match",
                    }
                )
                continue

            # Only invoke LLM judge when a candidate shares the same finding_type or CWE
            same_class = [
                k for k in kept
                if (
                    k.get("finding_type") == item.get("finding_type")
                    or (k.get("cwe") and k.get("cwe") == item.get("cwe"))
                )
            ]
            if same_class:
                verdict = self._semantic_check_llm(item, same_class)
                if verdict and verdict.get("is_duplicate") and float(verdict.get("confidence", 0)) >= 0.75:
                    dropped.append(
                        {
                            "id": item.get("id"),
                            "title": item.get("title"),
                            "duplicate_of": verdict.get("duplicate_id", same_class[0].get("id")),
                            "reason": verdict.get("reason", "Semantic LLM duplicate"),
                        }
                    )
                    continue

            seen_hashes[fp] = str(item.get("id") or fp[:8])
            kept.append(item)

        return {
            "unique_findings": kept,
            "duplicates_removed": dropped,
            "total_input": len(candidates),
            "total_unique": len(kept),
        }
