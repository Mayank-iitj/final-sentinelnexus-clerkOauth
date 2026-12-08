"""Pillar 4 & 5: Sub-Second Containment, RCA, Deception Honeytokens, DLP, CSPM/TLS & IAM."""
from __future__ import annotations

import re
import socket
import ssl
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from loguru import logger


class ContainmentEngine:
    """Sub-second threat containment: JWT/token revocation, IP quarantine, account locks & RCA."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._revoked_tokens: set[str] = set()
        self._quarantined_ips: Dict[str, Dict[str, Any]] = {}
        self._locked_accounts: Dict[str, Dict[str, Any]] = {}
        self._incidents: List[Dict[str, Any]] = []

    def contain(
        self,
        *,
        ip: Optional[str] = None,
        token_id: Optional[str] = None,
        account_id: Optional[str] = None,
        reason: str = "Automated threat containment",
        entry_vector: str = "HTTP API",
    ) -> Dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        actions: List[str] = []
        with self._lock:
            if ip:
                self._quarantined_ips[ip] = {"ip": ip, "reason": reason, "timestamp": now}
                actions.append(f"Quarantined IP {ip}")
            if token_id:
                self._revoked_tokens.add(token_id)
                actions.append(f"Revoked token {token_id[:16]}...")
            if account_id:
                self._locked_accounts[account_id] = {"account_id": account_id, "reason": reason, "timestamp": now}
                actions.append(f"Locked account {account_id}")

            incident = {
                "incident_id": f"inc-{uuid.uuid4().hex[:8]}",
                "timestamp": now,
                "reason": reason,
                "actions": actions,
                "status": "contained",
                "rca": self.build_rca(entry_vector=entry_vector, ip=ip, account_id=account_id, reason=reason),
            }
            self._incidents.append(incident)
        return incident

    def release(self, *, ip: Optional[str] = None, account_id: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            if ip:
                self._quarantined_ips.pop(ip, None)
            if account_id:
                self._locked_accounts.pop(account_id, None)
        return {"released_ip": ip, "released_account": account_id}

    def is_ip_quarantined(self, ip: str) -> bool:
        with self._lock:
            return ip in self._quarantined_ips

    def is_token_revoked(self, token_id: str) -> bool:
        with self._lock:
            return token_id in self._revoked_tokens

    @staticmethod
    def build_rca(*, entry_vector: str, ip: Optional[str], account_id: Optional[str], reason: str) -> Dict[str, Any]:
        return {
            "entry_vector": entry_vector,
            "source_ip": ip or "unknown",
            "targeted_identity": account_id or "anonymous",
            "attack_chain": [
                f"1. Initial access probe via {entry_vector} from {ip or 'external client'}",
                f"2. Behavioral/policy trigger: {reason}",
                "3. Sub-second autonomous containment applied (quarantine / token revocation)",
            ],
            "executive_summary": (
                f"SentinelNexus detected '{reason}' arriving via {entry_vector} "
                f"and executed automated sub-second containment to prevent lateral movement or data exfiltration."
            ),
        }

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "quarantined_ips": list(self._quarantined_ips.values()),
                "revoked_token_count": len(self._revoked_tokens),
                "locked_accounts": list(self._locked_accounts.values()),
                "recent_incidents": list(reversed(self._incidents[-25:])),
            }


class DeceptionEngine:
    """Deception & Honeytokens: decoy endpoints and canary tokens that trap attackers."""

    def __init__(self, containment: ContainmentEngine) -> None:
        self.containment = containment
        self._lock = threading.RLock()
        self._honeytokens: Dict[str, Dict[str, Any]] = {}
        self._trap_hits: List[Dict[str, Any]] = []

    def issue_honeytoken(self, *, label: str, placement: str = "/.env.backup") -> Dict[str, Any]:
        token = f"snx_canary_{uuid.uuid4().hex[:20]}"
        entry = {
            "token": token,
            "label": label,
            "placement": placement,
            "hits": 0,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        with self._lock:
            self._honeytokens[token] = entry
        return entry

    def record_trap_hit(self, *, trap_path: str, ip: str, user_agent: str, canary_token: Optional[str] = None) -> Dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            if canary_token and canary_token in self._honeytokens:
                self._honeytokens[canary_token]["hits"] += 1
            hit = {
                "hit_id": f"trap-{uuid.uuid4().hex[:8]}",
                "trap_path": trap_path,
                "ip": ip,
                "user_agent": user_agent[:120],
                "canary_token": canary_token,
                "timestamp": now,
            }
            self._trap_hits.append(hit)

        incident = self.containment.contain(
            ip=ip,
            token_id=canary_token,
            reason=f"Deception honeytoken triggered at {trap_path}",
            entry_vector=f"Decoy Endpoint {trap_path}",
        )
        return {"hit": hit, "containment": incident}

    def list_state(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "honeytokens": list(self._honeytokens.values()),
                "trap_hits": list(reversed(self._trap_hits[-30:])),
            }


class DLPScanner:
    """Runtime Response DLP & PII/PCI/PHI Redaction Engine."""

    _RULES = (
        ("credit_card", re.compile(r"\b(?:4[0-9]{12}(?:[0-9]{3})?|5[1-5][0-9]{14}|3[47][0-9]{13})\b"), "[REDACTED_PCI_PAN]"),
        ("ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED_SSN]"),
        ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
        ("stripe_live_key", re.compile(r"\bsk_live_[0-9a-zA-Z]{16,}\b"), "[REDACTED_STRIPE_KEY]"),
        ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    )

    @classmethod
    def inspect_and_redact(cls, text: str) -> Dict[str, Any]:
        redacted = text
        findings: List[Dict[str, Any]] = []
        for kind, pat, mask in cls._RULES:
            matches = pat.findall(redacted)
            if matches:
                findings.append({"data_class": kind, "count": len(matches)})
                redacted = pat.sub(mask, redacted)
        return {
            "leak_detected": len(findings) > 0,
            "findings": findings,
            "redacted_text": redacted,
        }


def audit_cloud_tls_posture(*, host: str, iam_policies: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """CSPM / TLS Certificate & IAM Posture Auditor."""
    clean_host = re.sub(r"^https?://", "", host.strip()).split("/")[0].split(":")[0]
    tls_info: Dict[str, Any] = {"host": clean_host, "tls_checked": False, "issues": []}
    if clean_host and "." in clean_host:
        try:
            ctx = ssl.create_default_context()
            with socket.create_connection((clean_host, 443), timeout=3.5) as sock:
                with ctx.wrap_socket(sock, server_hostname=clean_host) as ssock:
                    cert = ssock.getpeercert() or {}
                    tls_info = {
                        "host": clean_host,
                        "tls_checked": True,
                        "protocol": ssock.version(),
                        "notAfter": cert.get("notAfter"),
                        "issues": [],
                    }
                    if ssock.version() in {"TLSv1", "TLSv1.1"}:
                        tls_info["issues"].append(f"Deprecated TLS version {ssock.version()}")
        except Exception as err:
            tls_info["issues"].append(f"TLS handshake note: {str(err)[:120]}")

    iam_findings: List[Dict[str, Any]] = []
    for pol in iam_policies or []:
        stmt = str(pol)
        if '"*"' in stmt or "'*'" in stmt or "AdministratorAccess" in stmt:
            iam_findings.append({"policy": pol.get("name", "unnamed"), "severity": "high", "issue": "Over-privileged wildcard/admin IAM policy"})

    return {
        "tls": tls_info,
        "iam_findings": iam_findings,
        "posture_score": max(20, 100 - len(tls_info["issues"]) * 15 - len(iam_findings) * 25),
    }


def audit_identities(identities: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Identity & Access Governance: flags stale admins, missing MFA, and over-privileged service accounts."""
    findings: List[Dict[str, Any]] = []
    for ident in identities:
        uid = ident.get("id") or ident.get("email") or "unknown"
        role = str(ident.get("role", "user")).lower()
        days_inactive = int(ident.get("days_inactive") or 0)
        mfa = bool(ident.get("mfa_enabled", True))
        is_service = bool(ident.get("is_service_account", False))

        if role in {"admin", "superadmin"} and days_inactive > 30:
            findings.append({"identity": uid, "severity": "high", "issue": f"Stale admin account inactive for {days_inactive} days", "recommended_action": "Downgrade or revoke role"})
        if not mfa and not is_service:
            findings.append({"identity": uid, "severity": "high", "issue": "MFA disabled on interactive user account", "recommended_action": "Enforce MFA"})
        if is_service and role in {"admin", "superadmin"}:
            findings.append({"identity": uid, "severity": "critical", "issue": "Over-privileged non-human service account with admin privileges", "recommended_action": "Scope to least-privilege"})

    return {"audited_count": len(identities), "risks": findings}


_CONTAINMENT = ContainmentEngine()
_DECEPTION = DeceptionEngine(_CONTAINMENT)


def get_ir_components() -> Dict[str, Any]:
    return {"containment": _CONTAINMENT, "deception": _DECEPTION}
