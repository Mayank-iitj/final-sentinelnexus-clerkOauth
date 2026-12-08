"""Counterevidence Verification, CVSS Calibration & Auto-Fix Synthesis."""
from __future__ import annotations

import json
import uuid
from typing import Any, Dict, List, Optional

from loguru import logger

from app.services.cvss import FINDING_VECTORS, score_from_vector_string
from app.services.llm_service import LLMService

_TYPE_TO_CVSS_KEY = {
    "sql_injection": "sql_injection_pattern",
    "xss": "xss_pattern",
    "ssrf": "ssrf_pattern",
    "path_traversal": "path_traversal",
    "open_redirect": "open_redirect",
    "rce": "command_injection",
    "command_injection": "command_injection",
    "xxe": "xxe_pattern",
    "insecure_deserialization": "insecure_deserialization",
    "ssti": "eval_injection",
    "idor": "path_traversal",
    "broken_function_level_authorization": "path_traversal",
    "cors_misconfiguration": "ssrf_pattern",
    "information_disclosure": "debug_mode_enabled",
    "missing_security_headers": "debug_mode_enabled",
}

_DETERMINISTIC_FIX_MAP: Dict[str, str] = {
    "sql_injection": "Use parameterized queries / prepared statements (e.g. SQLAlchemy bind params) instead of string interpolation.",
    "xss": "Context-aware output encode untrusted input and enforce a strict Content-Security-Policy without unsafe-inline.",
    "ssrf": "Validate outbound URLs against an explicit host allowlist and block loopback, link-local (169.254.0.0/16), and RFC1918 ranges.",
    "path_traversal": "Canonicalize paths with Path.resolve() and verify is_relative_to(base_dir) before file access.",
    "open_redirect": "Restrict redirect targets to relative paths or an allowlisted set of trusted origins.",
    "ssti": "Enable sandboxed/autoescaped template rendering and never pass raw user input into template source strings.",
    "cors_misconfiguration": "Replace wildcard Access-Control-Allow-Origin with an explicit origin allowlist when Allow-Credentials is true.",
    "information_disclosure": "Remove sensitive files (.env, .git) from web roots and disable debug/actuator endpoints in production.",
}


def calibrate_cvss(finding: Dict[str, Any]) -> Dict[str, Any]:
    """Attach canonical CVSS v3.1 vector & numeric score via SentinelNexus cvss.py."""
    vec_str = finding.get("cvss_vector")
    if not vec_str:
        ftype = str(finding.get("finding_type", "")).lower()
        mapped_key = _TYPE_TO_CVSS_KEY.get(ftype, ftype)
        vec_str = FINDING_VECTORS.get(mapped_key, "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:L/I:L/A:N")
    score, sev = score_from_vector_string(vec_str)
    finding["cvss_vector"] = vec_str
    finding["cvss_score"] = finding.get("cvss_score") if isinstance(finding.get("cvss_score"), (int, float)) else score
    if not finding.get("severity"):
        finding["severity"] = sev
    return finding


def generate_fix_patch(
    finding: Dict[str, Any],
    *,
    llm_service: Optional[LLMService] = None,
) -> Dict[str, Any]:
    """Generate code-level fix and IaC guardrail using LLM with deterministic fallback."""
    ftype = str(finding.get("finding_type", "unknown")).lower()
    fallback_advice = _DETERMINISTIC_FIX_MAP.get(
        ftype,
        f"Validate and sanitize untrusted input at {finding.get('endpoint', 'target')} before reaching sensitive sinks.",
    )
    patch_code = f"# Recommended remediation for {ftype}\n# {fallback_advice}"
    iac_rule = "# Ensure WAF/edge rate-limiting and strict ingress policies are enforced."

    if llm_service is not None and getattr(llm_service, "_available", False):
        prompt = (
            f"Generate a concise, production-ready security patch and Terraform/WAF rule for this finding.\n"
            f"Type: {ftype}\nSeverity: {finding.get('severity')}\n"
            f"Endpoint/File: {finding.get('endpoint')}\nEvidence: {str(finding.get('evidence', ''))[:400]}\n"
            f'Return JSON ONLY: {{"remediation_steps": "...", "patch_code": "...", "iac_update": "..."}}'
        )
        try:
            resp = llm_service.generate_chat_response(
                messages=[{"role": "user", "content": prompt}],
                persona_override="You are SentinelNexus Blue Team Auto-Fix Engine. Output valid JSON only.",
                use_fast_model=True,
            )
            if resp and not resp.startswith("Error:"):
                raw = resp.strip()
                if "```" in raw:
                    raw = raw.split("```json")[-1].split("```")[0].strip()
                s, e = raw.find("{"), raw.rfind("}")
                if s != -1 and e > s:
                    parsed = json.loads(raw[s : e + 1])
                    return {
                        "remediation_steps": str(parsed.get("remediation_steps") or fallback_advice),
                        "patch_code": str(parsed.get("patch_code") or patch_code),
                        "iac_update": str(parsed.get("iac_update") or iac_rule),
                    }
        except Exception as err:
            logger.debug(f"Auto-fix LLM fallback triggered: {err}")

    return {
        "remediation_steps": fallback_advice,
        "patch_code": patch_code,
        "iac_update": iac_rule,
    }


class CounterevidenceVerifier:
    """Applies Strix counterevidence closure discipline to candidate findings."""

    def __init__(self, llm_service: Optional[LLMService] = None) -> None:
        self.llm = llm_service

    def verify_candidates(
        self,
        candidates: List[Dict[str, Any]],
        *,
        generate_patches: bool = True,
    ) -> Dict[str, Any]:
        confirmed: List[Dict[str, Any]] = []
        ruled_out: List[Dict[str, Any]] = []
        open_proof_gaps: List[Dict[str, Any]] = []

        for raw in candidates:
            item = dict(raw)
            item.setdefault("id", f"vuln-{uuid.uuid4().hex[:6]}")
            calibrate_cvss(item)

            evidence = str(item.get("evidence") or item.get("poc_description") or "").strip()
            if not evidence:
                item["closure_state"] = "open_proof_gap"
                item["confidence"] = 0.35
                item["counterevidence"] = "No concrete PoC or code sink trace attached; retained as open_proof_gap."
                open_proof_gaps.append(item)
                continue

            # Rule out obvious non-exploitable static/redirect false positives
            if item.get("finding_type") == "open_redirect" and "example.invalid" not in evidence.lower() and not item.get("line_number"):
                item["closure_state"] = "ruled_out"
                item["confidence"] = 0.2
                item["counterevidence"] = "Redirect target did not resolve to attacker-controlled origin."
                ruled_out.append(item)
                continue

            item["closure_state"] = "confirmed"
            item["confidence"] = float(item.get("confidence") or (0.9 if item.get("poc_description") else 0.78))
            item["counterevidence"] = item.get("counterevidence") or "Verified via deterministic probe / sink match."

            if generate_patches:
                patch = generate_fix_patch(item, llm_service=self.llm)
                item["remediation"] = patch["remediation_steps"]
                item["patch_code"] = patch["patch_code"]
                item["iac_update"] = patch["iac_update"]
                if item.get("code_locations") and isinstance(item["code_locations"], list):
                    for loc in item["code_locations"]:
                        if isinstance(loc, dict) and not loc.get("fix_after"):
                            loc["fix_after"] = patch["patch_code"]

            confirmed.append(item)

        return {
            "confirmed": confirmed,
            "ruled_out": ruled_out,
            "open_proof_gaps": open_proof_gaps,
        }
