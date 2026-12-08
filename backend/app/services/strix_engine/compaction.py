"""Provider-agnostic Context Compaction (ported from Strix strix/llm/compaction.py)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from loguru import logger

from app.services.llm_service import LLMService

SUMMARY_INSTRUCTIONS = """You are compacting an autonomous security-testing agent's conversation so it fits the model context window.
Produce a dense, factual security checkpoint without losing any finding, URL, parameter, payload, secret, or dead end.

Return Markdown with these sections:
## Objective
## Vulnerabilities & Findings
## Credentials & Secrets
## System & Recon Details
## Work State
## Failed Attempts & Dead Ends
## Next Move"""


def estimate_tokens(messages: List[Dict[str, Any]]) -> int:
    total_chars = sum(len(str(m.get("content", ""))) + 16 for m in messages)
    return max(1, total_chars // 4)


def compact_messages(
    messages: List[Dict[str, Any]],
    *,
    llm_service: Optional[LLMService] = None,
    max_tokens_budget: int = 12000,
    keep_recent: int = 4,
) -> List[Dict[str, Any]]:
    """Compact older turns into a structured security checkpoint when over budget."""
    if len(messages) <= max(keep_recent + 2, 6):
        return messages
    if estimate_tokens(messages) <= max_tokens_budget:
        return messages

    head = messages[:-keep_recent]
    tail = messages[-keep_recent:]
    transcript = "\n\n".join(
        f"[{m.get('role', 'user').upper()}]: {str(m.get('content', ''))[:2000]}"
        for m in head
    )

    summary_text: Optional[str] = None
    if llm_service is not None and getattr(llm_service, "_available", False):
        try:
            resp = llm_service.generate_chat_response(
                messages=[{"role": "user", "content": f"Compact this engagement log:\n\n{transcript[:16000]}"}],
                persona_override=SUMMARY_INSTRUCTIONS,
                use_fast_model=True,
            )
            if resp and not resp.startswith("Error:"):
                summary_text = resp
        except Exception as err:
            logger.debug(f"LLM compaction failed, using deterministic summary: {err}")

    if not summary_text:
        lines = [
            f"- [{m.get('role', 'user')}] {str(m.get('content', '')).splitlines()[0][:180]}"
            for m in head
            if str(m.get("content", "")).strip()
        ]
        summary_text = "## Compacted Security Checkpoint\n" + "\n".join(lines[:25])

    checkpoint = {
        "role": "system",
        "content": f"<conversation-checkpoint>\n{summary_text}\n</conversation-checkpoint>",
    }
    return [checkpoint, *tail]
