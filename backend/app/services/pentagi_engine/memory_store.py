"""Episodic Vector Memory & Semantic Guides Store (PentAGI Memorist + Vector Store)."""
from __future__ import annotations

import json
import math
import os
import re
import threading
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from loguru import logger

_DEFAULT_MEMORY_PATH = Path(
    os.environ.get(
        "PENTAGI_MEMORY_FILE",
        str(Path(__file__).resolve().parents[3] / "pentagi_data" / "memory.json"),
    )
)

_TOKEN_RE = re.compile(r"[a-z0-9_.-]{2,}")


def _tokenize(text: str) -> List[str]:
    return _TOKEN_RE.findall(text.lower())


class EpisodicMemoryStore:
    """TF-IDF cosine-similarity long-term memory for findings, guides, and dead ends."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path or _DEFAULT_MEMORY_PATH
        self._lock = threading.RLock()
        self._records: List[Dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        if not self.path.is_file():
            self._seed_defaults()
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                self._records = data
        except Exception as err:
            logger.debug(f"Failed loading PentAGI memory store: {err}")
            self._seed_defaults()

    def _seed_defaults(self) -> None:
        self._records = [
            {
                "id": "guide-jwt-none",
                "kind": "guide",
                "target": "global",
                "title": "JWT Weak Signing & Missing Expiration Audit",
                "content": "Inspect JWT headers for alg=none, empty signatures, and missing exp/aud claims before testing privilege escalation.",
                "tags": ["jwt", "oauth", "auth", "clerk", "auth0"],
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
            {
                "id": "guide-ssrf-cloud",
                "kind": "guide",
                "target": "global",
                "title": "Cloud Metadata & SSRF Parameter Discovery",
                "content": "Check webhook, callback, url, dest, and proxy parameters for SSRF; validate DNS rebinding and RFC1918 egress blocks.",
                "tags": ["ssrf", "aws", "cloud", "webhook", "fastapi"],
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
            {
                "id": "guide-cors-creds",
                "kind": "guide",
                "target": "global",
                "title": "Permissive CORS with Credentials",
                "content": "Flag Access-Control-Allow-Origin: * or reflected Origin combined with Access-Control-Allow-Credentials: true.",
                "tags": ["cors", "headers", "nextjs", "api"],
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
        ]
        self._persist()

    def _persist(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._records, indent=2), encoding="utf-8")
            tmp.replace(self.path)
        except Exception as err:
            logger.debug(f"Failed persisting PentAGI memory: {err}")

    def store(
        self,
        *,
        kind: str,
        title: str,
        content: str,
        target: str = "global",
        tags: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        entry = {
            "id": f"mem-{uuid.uuid4().hex[:8]}",
            "kind": kind,  # finding | guide | dead_end | episodic
            "target": target,
            "title": title[:200],
            "content": content[:2000],
            "tags": list(tags or []),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        with self._lock:
            self._records.append(entry)
            if len(self._records) > 2000:
                self._records = self._records[-2000:]
            self._persist()
        return entry

    def search(self, query: str, *, limit: int = 5, kind: Optional[str] = None) -> List[Dict[str, Any]]:
        q_tokens = _tokenize(query)
        with self._lock:
            pool = [r for r in self._records if kind is None or r.get("kind") == kind]
            if not pool:
                return []
            if not q_tokens:
                return [dict(r, score=1.0) for r in reversed(pool[-limit:])]

            docs_tokens = [
                _tokenize(f"{r.get('title', '')} {r.get('content', '')} {' '.join(r.get('tags') or [])} {r.get('target', '')}")
                for r in pool
            ]
            n_docs = len(pool)
            df: Counter[str] = Counter()
            for toks in docs_tokens:
                for t in set(toks):
                    df[t] += 1

            def _tfidf_vec(toks: List[str]) -> Dict[str, float]:
                tf = Counter(toks)
                vec: Dict[str, float] = {}
                for term, cnt in tf.items():
                    idf = math.log((n_docs + 1) / (df.get(term, 0) + 1)) + 1.0
                    vec[term] = (1.0 + math.log(cnt)) * idf
                return vec

            q_vec = _tfidf_vec(q_tokens)
            q_norm = math.sqrt(sum(v * v for v in q_vec.values())) or 1.0

            scored: List[tuple[float, Dict[str, Any]]] = []
            for r, toks in zip(pool, docs_tokens):
                d_vec = _tfidf_vec(toks)
                d_norm = math.sqrt(sum(v * v for v in d_vec.values())) or 1.0
                dot = sum(q_vec[t] * d_vec.get(t, 0.0) for t in q_vec)
                sim = dot / (q_norm * d_norm)
                if sim > 0.0:
                    scored.append((sim, dict(r, score=round(sim, 4))))

            scored.sort(key=lambda x: x[0], reverse=True)
            return [item for _, item in scored[:limit]]

    def list_recent(self, *, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            return list(reversed(self._records[-limit:]))


_MEMORY_STORE = EpisodicMemoryStore()


def get_memory_store() -> EpisodicMemoryStore:
    return _MEMORY_STORE
