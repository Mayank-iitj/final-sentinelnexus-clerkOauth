from __future__ import annotations

from app.services.strix_engine.coverage import CoverageLedger
from app.services.strix_engine.sarif import build_sarif_report, stride_legs_for_cwe
from app.services.strix_engine.semantic_dedupe import SemanticDeduplicator
from app.services.strix_engine.skills_registry import SkillRegistry
from app.services.strix_engine.threat_model import ThreatModelStore, normalize_target_identity


def test_skill_registry_loads_strix_playbooks():
    reg = SkillRegistry()
    skills = reg.list_skills()
    assert len(skills) >= 60
    assert reg.resolve("vulnerabilities/sql_injection") is not None
    assert reg.resolve("frameworks/fastapi") is not None
    assert reg.resolve("analysis/counterevidence") is not None
    body = reg.load_body("analysis/counterevidence", coverage_tools=True)
    assert body is not None and "open_proof_gap" in body


def test_threat_model_normalization_and_amendments():
    assert normalize_target_identity("https://Example.com/api/") == normalize_target_identity("https://example.com:443/api")
    assert normalize_target_identity("git@github.com:org/repo.git") == normalize_target_identity("https://github.com/org/repo")

    store = ThreatModelStore()
    store.record(
        target="https://app.example.com",
        overview="Multi-tenant SaaS API",
        trust_boundaries=["Public internet -> API Gateway"],
        attack_surface=[{"endpoint": "/api/v1/login", "auth": "none"}],
        severity_calibration={"critical": "RCE or cross-tenant data access"},
    )
    amended = store.amend(
        target="https://app.example.com:443/",
        section="trust_boundaries",
        addition="API Gateway -> Internal Redis",
        author_agent="recon-1",
    )
    assert amended is not None
    assert "API Gateway -> Internal Redis" in amended["trust_boundaries"]
    assert len(amended["amendments"]) == 1


def test_coverage_ledger_and_gap_auditor():
    ledger = CoverageLedger()
    ledger.record(
        surface="/api/v1/users",
        vulnerability_class="SQL Injection",
        outcome="no_issue_found",
        evidence="Parameterized queries verified across query params",
    )
    doc = ledger.build_document(
        carried_vulnerability_skills=["vulnerabilities/sql_injection", "vulnerabilities/ssrf"],
        agents_snapshot=[{"name": "root", "status": "completed"}],
        run_status="completed",
        findings_count=0,
    )
    assert doc["summary"]["covered_skills_count"] == 1
    assert doc["summary"]["gap_count"] == 1
    assert doc["gaps"][0]["skill"] == "ssrf"
    assert doc["complete"] is False


def test_semantic_dedupe_deterministic_fallback():
    deduper = SemanticDeduplicator(llm_service=None, use_llm=False)
    candidates = [
        {"id": "f1", "title": "SQLi in login", "finding_type": "sql_injection", "endpoint": "/login", "parameter": "user"},
        {"id": "f2", "title": "SQL injection login", "finding_type": "sql_injection", "endpoint": "/login", "parameter": "user"},
        {"id": "f3", "title": "SQLi in search", "finding_type": "sql_injection", "endpoint": "/search", "parameter": "q"},
    ]
    res = deduper.deduplicate(candidates)
    assert res["total_unique"] == 2
    assert len(res["duplicates_removed"]) == 1


def test_sarif_210_and_stride_tagging():
    assert stride_legs_for_cwe("CWE-89") == ("T",)
    assert stride_legs_for_cwe("CWE-639") == ("E",)
    findings = [
        {
            "id": "vuln-1",
            "title": "SQL Injection in /api/items",
            "finding_type": "sql_injection",
            "severity": "critical",
            "cvss_score": 9.8,
            "cwe": "CWE-89",
            "endpoint": "/api/items",
            "method": "GET",
            "parameter": "id",
            "description": "Unsanitized id parameter concatenated into SQL.",
            "code_locations": [
                {
                    "file": "backend/app/routes.py",
                    "start_line": 12,
                    "end_line": 12,
                    "fix_after": "cursor.execute('SELECT * FROM items WHERE id = %s', (item_id,))",
                }
            ],
        }
    ]
    sarif = build_sarif_report(findings)
    assert sarif["version"] == "2.1.0"
    run = sarif["runs"][0]
    rule = run["tool"]["driver"]["rules"][0]
    assert rule["id"] == "CWE-89"
    assert "stride:T" in rule["properties"]["tags"]
    assert run["results"][0]["fixes"][0]["artifactChanges"][0]["artifactLocation"]["uri"] == "backend/app/routes.py"
