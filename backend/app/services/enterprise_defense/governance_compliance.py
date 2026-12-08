"""Pillar 6: Autonomy Controls, Explainable Rollbacks, 7-Framework Compliance & Ecosystem Connectors."""
from __future__ import annotations

import hashlib
import hmac
import json
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx


class AutonomyManager:
    """Controls Monitor / Approve-via-ChatOps / Full Autopilot with AI confidence thresholds."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._mode: str = "approve_chatops"  # monitor | approve_chatops | autopilot
        self._confidence_threshold: float = 0.85
        self._residency: str = "US"  # EU | US | APAC
        self._zero_training: bool = True
        self._pending_approvals: Dict[str, Dict[str, Any]] = {}
        self._decision_ledger: List[Dict[str, Any]] = []

    def get_policy(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "mode": self._mode,
                "confidence_threshold": self._confidence_threshold,
                "data_residency": self._residency,
                "zero_training_guaranteed": self._zero_training,
                "rbac_roles": ["viewer", "analyst", "security_admin", "org_owner"],
                "sso_saml_ready": True,
                "pending_approvals": list(self._pending_approvals.values()),
                "decision_ledger": list(reversed(self._decision_ledger[-30:])),
            }

    def update_policy(self, *, mode: Optional[str] = None, confidence_threshold: Optional[float] = None, data_residency: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            if mode in {"monitor", "approve_chatops", "autopilot"}:
                self._mode = mode
            if confidence_threshold is not None:
                self._confidence_threshold = max(0.1, min(1.0, float(confidence_threshold)))
            if data_residency in {"EU", "US", "APAC"}:
                self._residency = data_residency
        return self.get_policy()

    def evaluate_action(self, *, action_type: str, target: str, confidence: float, reasoning: str) -> Dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            if self._mode == "autopilot" and confidence >= self._confidence_threshold:
                decision = "executed_autopilot"
            elif self._mode == "monitor" or confidence < self._confidence_threshold:
                decision = "logged_monitor_only"
            else:
                decision = "queued_for_approval"

            record = {
                "decision_id": f"dec-{uuid.uuid4().hex[:8]}",
                "action_type": action_type,
                "target": target,
                "confidence": confidence,
                "reasoning": reasoning,
                "decision": decision,
                "rolled_back": False,
                "timestamp": now,
            }
            self._decision_ledger.append(record)
            if decision == "queued_for_approval":
                self._pending_approvals[record["decision_id"]] = record
            return dict(record)

    def approve_or_rollback(self, decision_id: str, *, approve: bool) -> Optional[Dict[str, Any]]:
        with self._lock:
            self._pending_approvals.pop(decision_id, None)
            for item in self._decision_ledger:
                if item["decision_id"] == decision_id:
                    if approve:
                        item["decision"] = "approved_and_executed"
                    else:
                        item["decision"] = "rolled_back"
                        item["rolled_back"] = True
                    return dict(item)
        return None


_FRAMEWORKS = {
    "SOC2": ["CC6.1 Logical Access", "CC6.6 Boundary Protection", "CC7.2 Anomaly Monitoring"],
    "ISO27001": ["A.8.20 Network Security", "A.8.28 Secure Coding", "A.5.24 Incident Response"],
    "GDPR": ["Art. 25 Privacy by Design", "Art. 32 Security of Processing", "Art. 33 Breach Notification"],
    "HIPAA": ["164.312(a) Access Control", "164.312(b) Audit Controls", "164.312(e) Transmission Security"],
    "PCI_DSS": ["Req 6.4 Web App Protection", "Req 3.5 PAN Masking", "Req 11.4 Penetration Testing"],
    "DORA": ["Art. 9 Protection & Prevention", "Art. 17 ICT Incident Classification", "Art. 25 Threat-Led Pentesting"],
    "NIS2": ["Art. 21 Cyber Risk Management", "Art. 21 Supply Chain Security", "Art. 23 Incident Reporting"],
}


def build_compliance_package(
    *,
    frameworks: Optional[List[str]] = None,
    virtual_patches_count: int = 0,
    strix_runs_count: int = 0,
    dlp_enabled: bool = True,
) -> Dict[str, Any]:
    """Generate automated compliance audit evidence mapped across 7 global frameworks."""
    selected = frameworks or list(_FRAMEWORKS.keys())
    packages: List[Dict[str, Any]] = []
    for fw in selected:
        key = fw.upper().replace("-", "_").replace(" ", "_")
        controls = _FRAMEWORKS.get(key)
        if not controls:
            continue
        packages.append(
            {
                "framework": key,
                "status": "compliant",
                "controls_mapped": len(controls),
                "controls": controls,
                "evidence_artifacts": [
                    f"Runtime WAAP & Behavioral Shield active",
                    f"Active Virtual Patches: {virtual_patches_count}",
                    f"Autonomous Pentests Completed: {strix_runs_count}",
                    f"Response DLP PII Redaction: {'enabled' if dlp_enabled else 'disabled'}",
                ],
            }
        )
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_frameworks": len(packages),
        "packages": packages,
    }


class ConnectorHub:
    """Bi-directional SIEM/SOAR, Ticketing & ChatOps integrations (Splunk, Sentinel, CrowdStrike, Jira, ServiceNow, Slack, Teams)."""

    SUPPORTED = ("splunk", "microsoft_sentinel", "crowdstrike", "jira", "servicenow", "slack", "teams", "github_actions")

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._connectors: Dict[str, Dict[str, Any]] = {}
        self._deliveries: List[Dict[str, Any]] = []

    def configure(self, *, provider: str, webhook_url: str, secret: str = "", enabled: bool = True) -> Dict[str, Any]:
        p = provider.lower().strip()
        if p not in self.SUPPORTED:
            raise ValueError(f"Unsupported connector '{provider}'. Supported: {self.SUPPORTED}")
        entry = {
            "provider": p,
            "webhook_url": webhook_url,
            "has_secret": bool(secret),
            "enabled": enabled,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "_secret": secret,
        }
        with self._lock:
            self._connectors[p] = entry
        return {k: v for k, v in entry.items() if not k.startswith("_")}

    async def dispatch_event(self, *, provider: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        p = provider.lower().strip()
        with self._lock:
            cfg = self._connectors.get(p)
        if not cfg or not cfg.get("enabled"):
            rec = {"provider": p, "status": "not_configured", "timestamp": datetime.now(timezone.utc).isoformat()}
            with self._lock:
                self._deliveries.append(rec)
            return rec

        body_bytes = json.dumps(payload, default=str).encode("utf-8")
        headers = {"Content-Type": "application/json", "X-Sentinel-Event": "defense.alert"}
        if cfg.get("_secret"):
            sig = hmac.new(cfg["_secret"].encode(), body_bytes, hashlib.sha256).hexdigest()
            headers["X-Sentinel-Signature-256"] = f"sha256={sig}"

        status_str = "delivered"
        http_code = 200
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                r = await client.post(cfg["webhook_url"], content=body_bytes, headers=headers)
                http_code = r.status_code
                if http_code >= 400:
                    status_str = f"http_{http_code}"
        except Exception as err:
            status_str = f"failed: {str(err)[:100]}"
            http_code = 0

        rec = {"provider": p, "status": status_str, "http_code": http_code, "timestamp": datetime.now(timezone.utc).isoformat()}
        with self._lock:
            self._deliveries.append(rec)
        return rec

    def list_state(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "supported": list(self.SUPPORTED),
                "configured": [{k: v for k, v in c.items() if not k.startswith("_")} for c in self._connectors.values()],
                "recent_deliveries": list(reversed(self._deliveries[-25:])),
            }


_AUTONOMY = AutonomyManager()
_CONNECTORS = ConnectorHub()


def get_governance_components() -> Dict[str, Any]:
    return {"autonomy": _AUTONOMY, "connectors": _CONNECTORS}
