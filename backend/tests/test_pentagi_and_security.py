from __future__ import annotations

import hashlib
import time
from pathlib import Path

import pytest

from app.core.rate_limit import check_memory_rate_limit
from app.services.pentagi_engine.adviser_reflector import AdviserAgent, ReflectorAgent
from app.services.pentagi_engine.chain_ast import ChainAST, summarize_chain
from app.services.pentagi_engine.exploit_intel import parse_dependencies_from_source
from app.services.pentagi_engine.failover import FailoverLLM
from app.services.pentagi_engine.flow_orchestrator import FlowOrchestrator
from app.services.pentagi_engine.flow_store import PentagiFlowStore
from app.services.pentagi_engine.knowledge_graph import KnowledgeGraph
from app.services.pentagi_engine.memory_store import EpisodicMemoryStore


class _FailingLLM:
    _available = True
    default_model = "primary"

    def generate_chat_response(self, *args, **kwargs):
        return "Error: upstream 503"


def test_chain_ast_repair_and_summarize():
    raw = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "goal 1"},
        {"role": "assistant", "content": "step 1 " + ("X" * 500), "tool_calls": [{"id": "1"}]},
        {"role": "user", "content": "goal 2"},
        {"role": "assistant", "content": "recent answer"},
    ]
    ast = ChainAST.from_messages(raw, force=True)
    assert len(ast.sections) == 2
    assert ast.sections[0].body[0].tool_messages[0]["role"] == "tool"

    summarized = summarize_chain(raw, max_bytes=200, keep_qa_sections=1)
    assert any("<chain-summary>" in str(m.get("content", "")) for m in summarized)
    assert summarized[-1]["content"] == "recent answer"


def test_failover_circuit_breaker_and_reflector_adviser():
    switches = []
    fo = FailoverLLM(_FailingLLM(), failure_threshold=2, cooldown_seconds=30, on_switch=switches.append)  # type: ignore[arg-type]
    assert fo.generate([{"role": "user", "content": "hi"}]) is None
    assert fo.generate([{"role": "user", "content": "hi"}]) is None
    assert fo.circuit_open is True
    assert len(switches) == 1

    repaired = ReflectorAgent.repair_json("```json\n{\"ok\": true}\n```", expected_type="object")
    assert repaired == {"ok": True}

    advice = AdviserAgent(None).advise(goal="test", target="https://app.example.com", completed_subtasks=[], tech_stack=["FastAPI"], findings_count=0)
    assert len(advice["suggested_subtasks"]) >= 1


def test_memory_store_knowledge_graph_and_dep_parser(tmp_path: Path):
    mem = EpisodicMemoryStore(path=tmp_path / "mem.json")
    mem.store(kind="finding", title="FastAPI SSRF via webhook", content="Validate outbound URLs against 169.254.169.254", target="https://api.example.com", tags=["fastapi", "ssrf"])
    hits = mem.search("ssrf webhook metadata", limit=2)
    assert len(hits) >= 1
    assert hits[0]["score"] > 0

    kg = KnowledgeGraph()
    kg.add_node(node_id="t1", node_type="target", label="api.example.com")
    kg.add_node(node_id="v1", node_type="vulnerability", label="SSRF")
    kg.add_edge(source="t1", target="v1", relation="VULNERABLE_TO")
    sub = kg.query_neighbors("t1", depth=1)
    assert len(sub["nodes"]) == 2
    assert "flowchart LR" in kg.to_mermaid()

    deps = parse_dependencies_from_source('fastapi==0.115.6\n"next": "^15.1.0"')
    assert ("PyPI", "fastapi", "0.115.6") in deps
    assert ("npm", "next", "15.1.0") in deps


@pytest.mark.asyncio
async def test_pentagi_flow_orchestrator_end_to_end(tmp_path: Path):
    fstore = PentagiFlowStore(flows_dir=tmp_path / "flows")
    mstore = EpisodicMemoryStore(path=tmp_path / "mem.json")
    orch = FlowOrchestrator(flow_store=fstore, memory_store=mstore, llm_service=None)

    flow = orch.launch_flow(
        target="repo://pentagi-demo",
        goal="Find code issues and verify",
        source_code="def bad(x):\n    return eval(x)\n",
    )
    fid = flow["flow_id"]
    events = []
    async for ev in fstore.subscribe(fid):
        events.append(ev["event"])

    done = fstore.get_flow(fid)
    assert done is not None
    assert done["status"] == "completed"
    assert len(done["findings"]) >= 1
    assert done["knowledge_graph"]["summary"]["node_count"] >= 2
    assert done["sarif"]["version"] == "2.1.0"
    assert "completed" in events


def test_rate_limiter_enforces_429_and_security_headers(client):
    # Verify sliding-window rate limiter enforces limit
    key = f"test-bucket-{time.monotonic()}"
    assert check_memory_rate_limit(key, times=2, seconds=60)[0] is True
    assert check_memory_rate_limit(key, times=2, seconds=60)[0] is True
    allowed, retry = check_memory_rate_limit(key, times=2, seconds=60)
    assert allowed is False and retry >= 1

    # Verify hardened headers on responses
    r = client.get("/health")
    assert r.headers.get("x-content-type-options") == "nosniff"
    assert r.headers.get("x-frame-options") == "DENY"
    assert r.headers.get("cross-origin-resource-policy") == "same-origin"
    assert r.headers.get("x-permitted-cross-domain-policies") == "none"


def test_pentagi_api_endpoints_and_security_hardening(client, monkeypatch):
    from app.services.llm_service import LLMService
    from app.api.v1.endpoints import pentagi as pg_ep

    monkeypatch.setattr(LLMService, "generate_chat_response", lambda *a, **kw: "Error: offline")
    monkeypatch.setattr(pg_ep._flow_orchestrator.llm, "_available", False, raising=False)

    # 1. PentAGI memory & flow endpoints
    mem_r = client.get("/api/v1/pentagi/memory")
    assert mem_r.status_code == 200
    assert len(mem_r.json()["items"]) >= 1

    launch = client.post(
        "/api/v1/pentagi/flows",
        json={"target": "repo://api-check", "goal": "Audit code", "source_code": "eval(x)"},
    )
    assert launch.status_code == 200
    fid = launch.json()["flow_id"]
    for _ in range(30):
        st = client.get(f"/api/v1/pentagi/flows/{fid}").json()
        if st["status"] in {"completed", "failed", "stopped"}:
            break
        time.sleep(0.1)
    assert st["status"] == "completed"
    assert client.get(f"/api/v1/pentagi/flows/{fid}/graph").status_code == 200
    assert client.get(f"/api/v1/pentagi/flows/{fid}/sarif").status_code == 200

    # 2. Git argument injection blocked by projects validator
    from app.api.v1.endpoints.projects import _validate_git_clone_url
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        _validate_git_clone_url("--upload-pack=id")
    assert exc.value.status_code == 400

    with pytest.raises(HTTPException) as exc2:
        _validate_git_clone_url("http://169.254.169.254/latest/meta-data/")
    assert exc2.value.status_code == 400


@pytest.mark.asyncio
async def test_limiter_and_sse_redis_loop_isolation(tmp_path: Path):
    import asyncio
    from app.core.rate_limit import (
        get_limiter_loop,
        is_limiter_ready,
        mark_limiter_ready,
        reset_limiter_ready,
    )
    from app.core.sse_redis import is_sse_redis_enabled_for_current_loop
    from app.services.strix_engine.run_store import StrixRunStore

    foreign_loop = asyncio.new_event_loop()
    try:
        mark_limiter_ready(foreign_loop)
        assert is_limiter_ready() is True
        assert get_limiter_loop() is foreign_loop
        # Running on pytest-asyncio's loop must NOT publish Redis SSE onto a foreign loop
        assert is_sse_redis_enabled_for_current_loop() is False

        store = StrixRunStore(runs_dir=tmp_path / "runs")
        fstore = PentagiFlowStore(flows_dir=tmp_path / "flows")
        store.publish_event("r1", "log", {"message": "isolated"})
        fstore.publish_event("f1", "log", {"message": "isolated"})
        assert len(store._bg_tasks) == 0
        assert len(fstore._bg_tasks) == 0

        await store.aclose()
        await fstore.aclose()
    finally:
        reset_limiter_ready()
        foreign_loop.close()


def test_db_operational_error_returns_sanitized_503(client):
    from fastapi.testclient import TestClient
    from sqlalchemy.exc import OperationalError
    from app.db.database import get_db
    from app.main import app

    base = app
    while not hasattr(base, "dependency_overrides") and hasattr(base, "app"):
        base = base.app

    def _broken_db():
        raise OperationalError("SELECT 1", {}, Exception("sensitive-db-tenant.supabase.com"))

    prev = base.dependency_overrides.get(get_db)
    base.dependency_overrides[get_db] = _broken_db
    try:
        res = client.get("/api/v1/dashboard/stats")
        assert res.status_code == 503
        body = res.json()
        assert body["detail"] == "Database service temporarily unavailable"
        assert "supabase" not in res.text
    finally:
        if prev is not None:
            base.dependency_overrides[get_db] = prev
        else:
            base.dependency_overrides.pop(get_db, None)
