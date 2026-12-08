"""ChainAST Byte-Size-Aware Conversation Summarizer (ported from PentAGI pkg/cast)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Optional

from loguru import logger

BodyPairType = Literal["completion", "request_response", "summarization"]


def _msg_bytes(msg: Dict[str, Any]) -> int:
    total = len(str(msg.get("role", "")).encode("utf-8"))
    total += len(str(msg.get("content", "")).encode("utf-8"))
    if msg.get("tool_calls"):
        total += len(str(msg["tool_calls"]).encode("utf-8"))
    return total


@dataclass
class BodyPair:
    pair_type: BodyPairType
    ai_message: Dict[str, Any]
    tool_messages: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def size_bytes(self) -> int:
        return _msg_bytes(self.ai_message) + sum(_msg_bytes(m) for m in self.tool_messages)

    def to_messages(self) -> List[Dict[str, Any]]:
        return [self.ai_message, *self.tool_messages]


@dataclass
class ChainHeader:
    system_message: Optional[Dict[str, Any]] = None
    human_message: Optional[Dict[str, Any]] = None

    @property
    def size_bytes(self) -> int:
        total = 0
        if self.system_message:
            total += _msg_bytes(self.system_message)
        if self.human_message:
            total += _msg_bytes(self.human_message)
        return total

    def to_messages(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        if self.system_message:
            out.append(self.system_message)
        if self.human_message:
            out.append(self.human_message)
        return out


@dataclass
class ChainSection:
    header: ChainHeader
    body: List[BodyPair] = field(default_factory=list)

    @property
    def size_bytes(self) -> int:
        return self.header.size_bytes + sum(bp.size_bytes for bp in self.body)

    def to_messages(self) -> List[Dict[str, Any]]:
        msgs = self.header.to_messages()
        for bp in self.body:
            msgs.extend(bp.to_messages())
        return msgs


class ChainAST:
    """Hierarchical ChainAST with repair (`force=True`) and QA-section-preserving summarization."""

    def __init__(self, sections: Optional[List[ChainSection]] = None) -> None:
        self.sections: List[ChainSection] = sections or []

    @property
    def size_bytes(self) -> int:
        return sum(s.size_bytes for s in self.sections)

    def messages(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for s in self.sections:
            out.extend(s.to_messages())
        return out

    @classmethod
    def from_messages(cls, raw_messages: List[Dict[str, Any]], *, force: bool = True) -> "ChainAST":
        sections: List[ChainSection] = []
        current_header = ChainHeader()
        current_body: List[BodyPair] = []

        def _flush_section() -> None:
            nonlocal current_header, current_body
            if current_header.system_message or current_header.human_message or current_body:
                sections.append(ChainSection(header=current_header, body=current_body))
            current_header = ChainHeader()
            current_body = []

        i = 0
        n = len(raw_messages)
        while i < n:
            msg = dict(raw_messages[i])
            role = str(msg.get("role", "user")).lower()
            if role == "system":
                if current_body or current_header.human_message or current_header.system_message:
                    _flush_section()
                current_header.system_message = msg
                i += 1
            elif role == "user":
                if current_body:
                    _flush_section()
                if current_header.human_message is not None and force:
                    prev = str(current_header.human_message.get("content", ""))
                    current_header.human_message = {
                        "role": "user",
                        "content": f"{prev}\n\n{msg.get('content', '')}".strip(),
                    }
                else:
                    current_header.human_message = msg
                i += 1
            elif role == "assistant":
                tool_msgs: List[Dict[str, Any]] = []
                j = i + 1
                while j < n and str(raw_messages[j].get("role", "")).lower() == "tool":
                    tool_msgs.append(dict(raw_messages[j]))
                    j += 1
                if msg.get("tool_calls") and not tool_msgs and force:
                    tool_msgs.append(
                        {"role": "tool", "content": "the call was not handled, please try again"}
                    )
                pair_type: BodyPairType = "request_response" if (tool_msgs or msg.get("tool_calls")) else "completion"
                if "<chain-summary>" in str(msg.get("content", "")):
                    pair_type = "summarization"
                current_body.append(BodyPair(pair_type=pair_type, ai_message=msg, tool_messages=tool_msgs))
                i = j
            elif role == "tool":
                # Orphan tool response
                if not force:
                    raise ValueError("Unexpected tool message without preceding assistant message")
                i += 1
            else:
                i += 1

        _flush_section()
        return cls(sections=sections)


def summarize_chain(
    raw_messages: List[Dict[str, Any]],
    *,
    max_bytes: int = 32_000,
    keep_qa_sections: int = 2,
    summarizer_fn: Optional[Any] = None,
) -> List[Dict[str, Any]]:
    """Summarize older ChainAST sections while unconditionally preserving last `keep_qa_sections`."""
    ast = ChainAST.from_messages(raw_messages, force=True)
    if ast.size_bytes <= max_bytes or len(ast.sections) <= keep_qa_sections:
        return ast.messages()

    cutoff = max(0, len(ast.sections) - keep_qa_sections)
    preserved = ast.sections[cutoff:]
    summarized_sections: List[ChainSection] = []

    for sec in ast.sections[:cutoff]:
        if len(sec.body) <= 1 and sec.size_bytes <= max_bytes // max(1, len(ast.sections)):
            summarized_sections.append(sec)
            continue

        # Protect last body pair when possible or summarize older pairs
        raw_text = "\n".join(
            f"[{m.get('role')}]: {str(m.get('content', ''))[:600]}"
            for m in sec.to_messages()
        )
        summary = None
        if summarizer_fn is not None:
            try:
                summary = summarizer_fn(raw_text)
            except Exception as err:
                logger.debug(f"ChainAST summarizer fallback: {err}")

        if not summary:
            lines = [ln[:200] for ln in raw_text.splitlines() if ln.strip()][:12]
            summary = "<chain-summary>\n" + "\n".join(lines) + "\n</chain-summary>"
        elif "<chain-summary>" not in summary:
            summary = f"<chain-summary>\n{summary}\n</chain-summary>"

        summarized_sections.append(
            ChainSection(
                header=sec.header,
                body=[BodyPair(pair_type="summarization", ai_message={"role": "assistant", "content": summary})],
            )
        )

    return ChainAST(sections=[*summarized_sections, *preserved]).messages()
