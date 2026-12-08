from __future__ import annotations

import base64
import json
import time

import pytest


@pytest.fixture(autouse=True)
def _disable_live_llm(monkeypatch):
    from app.services.llm_service import LLMService
    from app.api.v1.endpoints import strix as strix_ep

    monkeypatch.setattr(
        LLMService,
        "generate_chat_response",
        lambda self, *args, **kwargs: "Error: mocked offline in tests",
    )
    monkeypatch.setattr(strix_ep._orchestrator.llm, "_available", False, raising=False)


def test_strix_skills_and_jwt_endpoints(client):
    r = client.get("/api/v1/strix/skills")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] >= 60
    assert "vulnerabilities" in body["categories"]
    assert "deep" in body["scan_modes"]

    hdr = base64.urlsafe_b64encode(json.dumps({"alg": "none"}).encode()).decode().rstrip("=")
    pld = base64.urlsafe_b64encode(json.dumps({"sub": "u1"}).encode()).decode().rstrip("=")
    jwt_res = client.post("/api/v1/strix/jwt/analyze", json={"token": f"{hdr}.{pld}."})
    assert jwt_res.status_code == 200
    assert jwt_res.json()["valid_structure"] is True
    assert len(jwt_res.json()["issues"]) >= 1


def test_strix_run_lifecycle_and_sarif_export(client):
    sample_tok = "sk_" + "live_" + "1234567890abcdef1234567890abcdef"
    payload = {
        "target": "repo://sentinel-api-demo",
        "scan_mode": "quick",
        "source_code": f"API_KEY = '{sample_tok}'\nresult = eval(user_input)\n",
        "requested_skills": ["sql_injection", "xss"],
    }
    launch = client.post("/api/v1/strix/runs", json=payload)
    assert launch.status_code == 200
    run_id = launch.json()["run_id"]

    # Wait briefly for async background pipeline to complete
    final = None
    for _ in range(30):
        res = client.get(f"/api/v1/strix/runs/{run_id}")
        assert res.status_code == 200
        final = res.json()
        if final["status"] in {"completed", "failed", "stopped"}:
            break
        time.sleep(0.1)

    assert final is not None
    assert final["status"] == "completed"
    assert len(final["findings"]) >= 1
    assert final["threat_model"] is not None
    assert final["coverage"]["schema_version"] == 1

    # SSE stream replays history and terminates cleanly on completed run
    stream_res = client.get(f"/api/v1/strix/runs/{run_id}/stream")
    assert stream_res.status_code == 200
    assert "event: completed" in stream_res.text

    # SARIF 2.1.0 export
    sarif_res = client.get(f"/api/v1/strix/runs/{run_id}/sarif")
    assert sarif_res.status_code == 200
    assert sarif_res.json()["version"] == "2.1.0"

    # Markdown report export
    md_res = client.get(f"/api/v1/strix/runs/{run_id}/report")
    assert md_res.status_code == 200
    assert "SentinelNexus Strix Assessment Report" in md_res.text


def test_upgraded_blue_team_and_red_team_endpoints(client):
    blue = client.post(
        "/api/v1/ai-agents/blue-team/remediate",
        json={"finding_type": "sql_injection", "severity": "critical", "context": "/api/users", "technique": "sql_inference"},
    )
    assert blue.status_code == 200
    assert "patch_code" in blue.json()
    assert "iac_update" in blue.json()

    # SSRF guard should safely block metadata target in Red Team launch
    red = client.post(
        "/api/v1/ai-agents/red-team/launch",
        json={"target_endpoint": "http://169.254.169.254/latest/meta-data/"},
    )
    assert red.status_code == 200
    assert red.json()["status"] == "blocked"
