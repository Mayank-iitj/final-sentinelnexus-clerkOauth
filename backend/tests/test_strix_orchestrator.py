from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path

import pytest

from app.services.strix_engine.orchestrator import StrixOrchestrator
from app.services.strix_engine.run_store import StrixRunStore


class _OfflineLLM:
    _available = False


@pytest.mark.asyncio
async def test_orchestrator_end_to_end_source_and_jwt_with_sse(tmp_path: Path):
    store = StrixRunStore(runs_dir=tmp_path)
    orch = StrixOrchestrator(run_store=store, llm_service=_OfflineLLM())  # type: ignore[arg-type]

    hdr = base64.urlsafe_b64encode(json.dumps({"alg": "none"}).encode()).decode().rstrip("=")
    pld = base64.urlsafe_b64encode(json.dumps({"sub": "admin"}).encode()).decode().rstrip("=")
    weak_jwt = f"{hdr}.{pld}."

    sample_tok = "sk_" + "live_" + "1234567890abcdef1234567890abcdef"
    vulnerable_code = (
        "import os\n"
        f"API_KEY = '{sample_tok}'\n"
        "def run_cmd(user_input):\n"
        "    return eval(user_input)\n"
    )

    run = orch.launch_run(
        target="repo://sentinel-test-app",
        scan_mode="quick",
        source_code=vulnerable_code,
        jwt_token=weak_jwt,
    )
    run_id = run["run_id"]

    events = []
    async for ev in store.subscribe(run_id):
        events.append(ev["event"])

    final_run = store.get_run(run_id)
    assert final_run is not None
    assert final_run["status"] == "completed"
    assert final_run["threat_model"] is not None
    assert len(final_run["agents"]) >= 6
    assert len(final_run["findings"]) >= 2
    assert final_run["sarif"]["version"] == "2.1.0"
    assert final_run["coverage"]["schema_version"] == 1
    assert "completed" in events
    assert (tmp_path / run_id / "findings.sarif").is_file()
