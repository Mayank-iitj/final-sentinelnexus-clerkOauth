"""Graphiti-Style Attack Knowledge Graph Engine (ported from PentAGI pkg/graphiti)."""
from __future__ import annotations

import threading
from typing import Any, Dict, List, Optional


class KnowledgeGraph:
    """In-memory queryable security knowledge graph with Mermaid export."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._nodes: Dict[str, Dict[str, Any]] = {}
        self._edges: List[Dict[str, Any]] = []
        self._edge_keys: set[tuple[str, str, str]] = set()

    def add_node(
        self,
        *,
        node_id: str,
        node_type: str,
        label: str,
        properties: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            existing = self._nodes.get(node_id)
            if existing:
                existing["properties"].update(properties or {})
                return dict(existing)
            node = {
                "id": node_id,
                "type": node_type,  # target | endpoint | technology | vulnerability | cve | exploit | patch | identity
                "label": label[:180],
                "properties": dict(properties or {}),
            }
            self._nodes[node_id] = node
            return dict(node)

    def add_edge(
        self,
        *,
        source: str,
        target: str,
        relation: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        key = (source, target, relation)
        with self._lock:
            if key in self._edge_keys:
                return
            self._edge_keys.add(key)
            self._edges.append(
                {
                    "source": source,
                    "target": target,
                    "relation": relation,
                    "metadata": dict(metadata or {}),
                }
            )

    def query_neighbors(self, node_id: str, *, depth: int = 1) -> Dict[str, Any]:
        with self._lock:
            visited = {node_id}
            frontier = {node_id}
            matched_edges: List[Dict[str, Any]] = []
            for _ in range(max(1, depth)):
                next_frontier: set[str] = set()
                for e in self._edges:
                    if e["source"] in frontier or e["target"] in frontier:
                        matched_edges.append(e)
                        if e["source"] not in visited:
                            visited.add(e["source"])
                            next_frontier.add(e["source"])
                        if e["target"] not in visited:
                            visited.add(e["target"])
                            next_frontier.add(e["target"])
                frontier = next_frontier
            return {
                "nodes": [self._nodes[nid] for nid in visited if nid in self._nodes],
                "edges": matched_edges,
            }

    def to_mermaid(self) -> str:
        with self._lock:
            lines = ["flowchart LR"]
            for nid, node in list(self._nodes.items())[:60]:
                safe_id = "".join(c if c.isalnum() or c == "_" else "_" for c in nid)
                safe_lbl = str(node["label"]).replace('"', "'")
                lines.append(f'  {safe_id}["{node["type"].upper()}: {safe_lbl}"]')
            for e in self._edges[:100]:
                s = "".join(c if c.isalnum() or c == "_" else "_" for c in e["source"])
                t = "".join(c if c.isalnum() or c == "_" else "_" for c in e["target"])
                lines.append(f"  {s} -->|{e['relation']}| {t}")
            return "\n".join(lines)

    def to_dict(self) -> Dict[str, Any]:
        with self._lock:
            counts_by_type: Dict[str, int] = {}
            for n in self._nodes.values():
                t = n["type"]
                counts_by_type[t] = counts_by_type.get(t, 0) + 1
            return {
                "nodes": list(self._nodes.values()),
                "edges": list(self._edges),
                "summary": {
                    "node_count": len(self._nodes),
                    "edge_count": len(self._edges),
                    "by_type": counts_by_type,
                },
                "mermaid": self.to_mermaid(),
            }
