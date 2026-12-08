from __future__ import annotations

from app.services.enterprise_defense.governance_compliance import build_compliance_package
from app.services.enterprise_defense.ir_and_posture import DLPScanner, audit_identities
from app.services.enterprise_defense.onboarding_discovery import catalog_apis, generate_onboarding_bundle
from app.services.enterprise_defense.waap_engine import check_api_authorization


def test_pillar1_onboarding_and_api_catalog():
    bundle = generate_onboarding_bundle(target_domain="https://app.example.com/v1")
    assert bundle["domain"] == "app.example.com"
    assert "kubernetes_sidecar" in bundle["configs"]
    assert "ebpf_daemonset" in bundle["configs"]

    cat = catalog_apis(
        openapi_spec={"paths": {"/api/v1/users": {"get": {"security": [{"bearer": []}]}}, "/api/v0/legacy": {"get": {"deprecated": True}}}},
        observed_paths=[{"method": "POST", "path": "/api/internal/debug"}, {"method": "GET", "path": "/ws/live"}],
        graphql_sdl="type Query { user(id: ID!): User }",
        grpc_proto="rpc StreamTelemetry (Req) returns (Resp);",
    )
    assert cat["shadow_apis"] >= 1
    assert cat["zombie_apis"] >= 1
    assert any(a["protocol"] == "GraphQL" for a in cat["apis"])
    assert any(a["protocol"] == "gRPC" for a in cat["apis"])
    assert any(a["protocol"] == "WebSocket" for a in cat["apis"])


def test_pillar2_to_pillar6_api_end_to_end(client):
    # Overview
    ov = client.get("/api/v1/defense/overview")
    assert ov.status_code == 200

    # Pillar 1: SBOM CycloneDX
    sbom = client.post(
        "/api/v1/defense/discovery/sbom",
        json={"manifest_text": "fastapi==0.115.6\n", "project_name": "snx", "check_osv": False},
    )
    assert sbom.status_code == 200
    assert sbom.json()["bomFormat"] == "CycloneDX"
    assert sbom.json()["summary"]["component_count"] == 1

    # Pillar 2: WAAP Business Logic + BOLA + Bot + AI Agent Guard + Client SRI
    waap = client.post(
        "/api/v1/defense/waap/evaluate",
        json={
            "path": "/api/v1/checkout",
            "payload": {"price": -50, "workflow_step": "confirm_payment"},
            "headers": {"User-Agent": "sqlmap/1.7", "X-Agent-Id": "agent-bot-1"},
            "actor_id": "u1",
            "actor_role": "user",
            "resource_owner_id": "u2",
            "allowed_agent_scopes": ["/api/v1/read"],
        },
    )
    assert waap.status_code == 200
    wbody = waap.json()
    assert wbody["blocked"] is True
    assert wbody["business_logic"]["blocked"] is True
    assert wbody["api_authorization"]["violation"] == "BOLA"
    assert wbody["bot_shield"]["action"] == "block"
    assert wbody["ai_agent_guard"]["allowed"] is False

    sri = client.post(
        "/api/v1/defense/waap/client-scripts",
        json={"scripts": [{"src": "https://evil-cdn.example/magecart.js"}]},
    )
    assert sri.status_code == 200
    assert len(sri.json()["alerts"]) == 1

    # Pillar 3: Virtual Patching + Canary + Rollback + Auto-PR + Secrets Hygiene
    vp = client.post(
        "/api/v1/defense/self-healing/virtual-patches",
        json={"cve_or_finding": "CVE-2026-0001", "path_pattern": "/api/*", "blocked_pattern": r"\$\{jndi:", "mode": "canary"},
    )
    assert vp.status_code == 200
    pid = vp.json()["patch_id"]
    can = client.post(f"/api/v1/defense/self-healing/virtual-patches/{pid}/canary")
    assert can.status_code == 200 and can.json()["canary_passed"] is True
    rb = client.post(f"/api/v1/defense/self-healing/virtual-patches/{pid}/rollback")
    assert rb.status_code == 200 and rb.json()["status"] == "rolled_back"

    pr = client.post(
        "/api/v1/defense/self-healing/auto-pr",
        json={"original_code": "eval(x)\n", "patched_code": "ast.literal_eval(x)\n"},
    )
    assert pr.status_code == 200 and "-eval(x)" in pr.json()["unified_diff"]

    demo_stripe_tok = "sk_" + "live_" + "1234567890abcdef1234567890abcdef"
    sec = client.post(
        "/api/v1/defense/self-healing/secrets-hygiene",
        json={"text": f"STRIPE='{demo_stripe_tok}'", "auto_rotate": True},
    )
    assert sec.status_code == 200 and sec.json()["secrets_detected"] >= 1

    # Pillar 4 & 5: Honeytoken Trap + Containment + Release + DLP + Identity Governance
    ht = client.post("/api/v1/defense/deception/honeytokens", json={"label": "aws-trap"})
    assert ht.status_code == 200
    tok = ht.json()["token"]
    trap = client.get(
        f"/api/v1/defense/trap/admin-keys?token={tok}",
        headers={"X-Forwarded-For": "203.0.113.77"},
    )
    assert trap.status_code == 200 and trap.json()["status"] == "decoy_logged"
    assert trap.json()["quarantined_ip"] == "203.0.113.77"
    rel = client.post("/api/v1/defense/ir/release", json={"ip": "203.0.113.77"})
    assert rel.status_code == 200 and rel.json()["released_ip"] == "203.0.113.77"

    dlp = DLPScanner.inspect_and_redact("ssn=123-45-6789 email=alice@corp.com")
    assert dlp["leak_detected"] is True
    assert "[REDACTED_SSN]" in dlp["redacted_text"]

    iam = audit_identities([{"email": "old@corp.com", "role": "admin", "days_inactive": 90, "mfa_enabled": False}])
    assert len(iam["risks"]) >= 2

    # Pillar 6: Autonomy Policy + 7-Framework Compliance
    pol = client.post("/api/v1/defense/governance/autonomy", json={"mode": "autopilot", "confidence_threshold": 0.9, "data_residency": "EU"})
    assert pol.status_code == 200 and pol.json()["data_residency"] == "EU"

    comp = build_compliance_package()
    assert comp["total_frameworks"] == 7
    assert check_api_authorization(actor_id="u1", actor_role="user", resource_owner_id="u1")["allowed"] is True
