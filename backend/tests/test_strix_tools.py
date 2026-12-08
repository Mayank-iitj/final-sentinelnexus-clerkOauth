from __future__ import annotations

import base64
import json
import pytest

from app.services.strix_engine.compaction import compact_messages, estimate_tokens
from app.services.strix_engine.recon_tools import decode_jwt_unverified, fingerprint_response
from app.services.strix_engine.url_safety import is_in_scope, validate_scan_target
from app.services.strix_engine.verifier import CounterevidenceVerifier


def test_url_safety_blocks_metadata_and_private_hosts():
    ok, _, reason = validate_scan_target("http://169.254.169.254/latest/meta-data/")
    assert ok is False and "metadata" in reason.lower()

    ok_local, _, _ = validate_scan_target("http://localhost:8000", allow_private_targets=False)
    assert ok_local is False

    ok_dev, url_dev, _ = validate_scan_target("http://localhost:8000/api/", allow_private_targets=True)
    assert ok_dev is True and url_dev == "http://localhost:8000/api"

    assert is_in_scope("https://api.example.com/v1/users", "https://example.com") is True
    assert is_in_scope("https://evil.org/phish", "https://example.com") is False


def test_jwt_analyzer_and_fingerprinting():
    hdr = base64.urlsafe_b64encode(json.dumps({"alg": "none", "typ": "JWT"}).encode()).decode().rstrip("=")
    pld = base64.urlsafe_b64encode(json.dumps({"sub": "admin"}).encode()).decode().rstrip("=")
    res = decode_jwt_unverified(f"{hdr}.{pld}.")
    assert res["valid_structure"] is True
    assert any("none" in issue.lower() for issue in res["issues"])
    assert any("exp" in issue.lower() for issue in res["issues"])

    fp = fingerprint_response(
        {"Server": "cloudflare", "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Credentials": "true"},
        "<script id='__NEXT_DATA__'>{}</script>",
        "https://app.example.com",
    )
    assert "Next.js" in fp["tech_stack"]
    assert "Cloudflare" in fp["tech_stack"]
    assert fp["cors_misconfig"] is True


def test_compaction_triggers_when_over_budget():
    msgs = [{"role": "user", "content": f"Turn {i}: " + ("A" * 400)} for i in range(10)]
    assert estimate_tokens(msgs) > 500
    compacted = compact_messages(msgs, llm_service=None, max_tokens_budget=400, keep_recent=3)
    assert len(compacted) == 4
    assert "<conversation-checkpoint>" in compacted[0]["content"]


def test_counterevidence_verifier_and_cvss():
    verifier = CounterevidenceVerifier(llm_service=None)
    res = verifier.verify_candidates(
        [
            {"finding_type": "sql_injection", "endpoint": "/api/items", "evidence": "SQL syntax error near '1'"},
            {"finding_type": "xss", "endpoint": "/search", "evidence": ""},
        ]
    )
    assert len(res["confirmed"]) == 1
    assert res["confirmed"][0]["cvss_score"] >= 7.0
    assert res["confirmed"][0]["patch_code"]
    assert len(res["open_proof_gaps"]) == 1
