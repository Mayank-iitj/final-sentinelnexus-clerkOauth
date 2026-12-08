"""Pillar 2: Next-Gen Autonomous Runtime Defense (WAAP)."""
from __future__ import annotations

import hashlib
import re
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Any, Deque, Dict, List, Optional

_HIGH_RISK_BOT_AGENTS = ("sqlmap", "nikto", "masscan", "zgrab", "nuclei", "hydra", "dirbuster", "gobuster", "python-requests/")
_AI_AGENT_HEADER_KEYS = ("x-agent-id", "x-mcp-client", "x-openai-assistant", "x-anthropic-agent")
_APPROVED_SCRIPT_DEFAULT_HOSTS = ("self", "cdn.clerk.dev", "clerk.accounts.dev", "unpkg.com")


class BehavioralWAF:
    """Self-learning EWMA traffic baseline + anomaly detection per endpoint."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._profiles: Dict[str, Dict[str, float]] = {}

    def observe_and_score(self, *, path: str, payload_len: int, param_count: int) -> Dict[str, Any]:
        alpha = 0.15
        with self._lock:
            prof = self._profiles.get(path)
            if prof is None:
                self._profiles[path] = {
                    "samples": 1.0,
                    "avg_len": float(payload_len),
                    "avg_params": float(param_count),
                }
                return {"anomalous": False, "anomaly_score": 0.0, "baseline_samples": 1}

            samples = prof["samples"]
            avg_len = prof["avg_len"]
            avg_params = prof["avg_params"]
            score = 0.0
            reasons: List[str] = []

            if samples >= 5:
                if avg_len > 0 and payload_len > max(avg_len * 4.5, 2048):
                    score += 45.0
                    reasons.append(f"Payload size {payload_len}B deviates >4.5x from baseline {int(avg_len)}B")
                if param_count > max(avg_params * 3.0, 15):
                    score += 35.0
                    reasons.append(f"Parameter count {param_count} deviates from baseline {avg_params:.1f}")

            prof["samples"] = samples + 1.0
            prof["avg_len"] = (1 - alpha) * avg_len + alpha * payload_len
            prof["avg_params"] = (1 - alpha) * avg_params + alpha * param_count

            return {
                "anomalous": score >= 45.0,
                "anomaly_score": round(min(score, 100.0), 1),
                "reasons": reasons,
                "baseline_samples": int(prof["samples"]),
            }

    def snapshot(self) -> Dict[str, Dict[str, float]]:
        with self._lock:
            return {k: dict(v) for k, v in self._profiles.items()}


class BusinessLogicGuard:
    """Detects coupon abuse, negative/zero price manipulation, inventory hoarding & workflow skipping."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._coupon_uses: Dict[str, int] = defaultdict(int)
        self._workflow_state: Dict[str, str] = {}

    def evaluate(
        self,
        *,
        actor_id: str,
        action: str,
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        violations: List[str] = []
        price = payload.get("price")
        qty = payload.get("quantity")
        discount = payload.get("discount_percent")
        coupon = payload.get("coupon_code")
        step = payload.get("workflow_step")

        if isinstance(price, (int, float)) and price <= 0:
            violations.append("Price manipulation: non-positive price value submitted")
        if isinstance(qty, (int, float)) and (qty <= 0 or qty > 500):
            violations.append(f"Inventory hoarding / invalid quantity: {qty}")
        if isinstance(discount, (int, float)) and (discount < 0 or discount > 95):
            violations.append(f"Discount tampering: {discount}%")

        if isinstance(coupon, str) and coupon.strip():
            key = f"{actor_id}:{coupon.strip().lower()}"
            with self._lock:
                self._coupon_uses[key] += 1
                if self._coupon_uses[key] > 2:
                    violations.append(f"Coupon replay abuse detected for '{coupon}'")

        if step == "confirm_payment":
            with self._lock:
                prev = self._workflow_state.get(actor_id)
                if prev not in {"cart_validated", "checkout_initialized"}:
                    violations.append("Workflow skipping: confirm_payment attempted before checkout initialization")
        elif step in {"cart_validated", "checkout_initialized"}:
            with self._lock:
                self._workflow_state[actor_id] = str(step)

        return {
            "blocked": len(violations) > 0,
            "risk_score": min(100, len(violations) * 45),
            "violations": violations,
        }


class BotDDoSShield:
    """Fingerprinting, credential-stuffing & Layer-7 adaptive bot throttling."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)

    def inspect(
        self,
        *,
        ip: str,
        user_agent: str,
        headers: Dict[str, str],
        path: str,
    ) -> Dict[str, Any]:
        ua_low = (user_agent or "").lower()
        score = 0
        signals: List[str] = []

        if not ua_low:
            score += 40
            signals.append("Missing User-Agent")
        elif any(sig in ua_low for sig in _HIGH_RISK_BOT_AGENTS):
            score += 85
            signals.append(f"Automated offensive scanner signature: {user_agent[:60]}")

        h_low = {k.lower(): v for k, v in headers.items()}
        if "accept-language" not in h_low and "mozilla/" in ua_low:
            score += 20
            signals.append("Browser UA missing Accept-Language (headless/spoofed)")

        now = time.monotonic()
        with self._lock:
            dq = self._hits[f"{ip}:{path}"]
            while dq and dq[0] < now - 10.0:
                dq.popleft()
            dq.append(now)
            rate_10s = len(dq)

        if rate_10s > 25:
            score += 60
            signals.append(f"Burst velocity {rate_10s} req/10s")

        fp_seed = f"{ip}|{ua_low}|{h_low.get('accept', '')}|{h_low.get('accept-encoding', '')}"
        fingerprint = hashlib.sha256(fp_seed.encode()).hexdigest()[:16]
        action = "block" if score >= 80 else ("throttle" if score >= 45 else "allow")
        return {
            "fingerprint": fingerprint,
            "bot_score": min(100, score),
            "action": action,
            "signals": signals,
            "rate_10s": rate_10s,
        }


def check_api_authorization(
    *,
    actor_id: str,
    actor_role: str,
    resource_owner_id: str,
    required_role: str = "user",
    endpoint: str = "/",
) -> Dict[str, Any]:
    """OWASP API1 (BOLA/IDOR) & API5 (BFLA) runtime enforcement check."""
    role_rank = {"guest": 0, "user": 1, "analyst": 2, "admin": 3, "superadmin": 4}
    if role_rank.get(actor_role.lower(), 0) < role_rank.get(required_role.lower(), 1):
        return {
            "allowed": False,
            "violation": "BFLA",
            "reason": f"Role '{actor_role}' lacks '{required_role}' privilege for {endpoint}",
        }
    if actor_role.lower() not in {"admin", "superadmin"} and actor_id != resource_owner_id:
        return {
            "allowed": False,
            "violation": "BOLA",
            "reason": f"Actor '{actor_id}' attempted cross-tenant access to resource owned by '{resource_owner_id}'",
        }
    return {"allowed": True, "violation": None, "reason": "Authorized"}


class AIAgentGuardrails:
    """Rate and scope governance for automated AI agents, MCP clients, and API bots."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._agent_calls: Dict[str, Deque[float]] = defaultdict(deque)

    def evaluate(
        self,
        *,
        headers: Dict[str, str],
        requested_action: str,
        allowed_scopes: Optional[List[str]] = None,
        rpm_limit: int = 30,
    ) -> Dict[str, Any]:
        h_low = {k.lower(): v for k, v in headers.items()}
        agent_id = next((h_low[k] for k in _AI_AGENT_HEADER_KEYS if h_low.get(k)), "")
        is_non_human = bool(agent_id) or "bot" in h_low.get("user-agent", "").lower() or "mcp" in h_low.get("user-agent", "").lower()

        if not is_non_human:
            return {"is_ai_agent": False, "allowed": True, "reason": "Human/standard browser traffic"}

        aid = agent_id or h_low.get("user-agent", "anonymous-bot")[:48]
        now = time.monotonic()
        with self._lock:
            dq = self._agent_calls[aid]
            while dq and dq[0] < now - 60.0:
                dq.popleft()
            if len(dq) >= rpm_limit:
                return {"is_ai_agent": True, "agent_id": aid, "allowed": False, "reason": f"AI Agent RPM quota exceeded ({rpm_limit}/min)"}
            dq.append(now)

        if allowed_scopes is not None and requested_action not in allowed_scopes:
            return {
                "is_ai_agent": True,
                "agent_id": aid,
                "allowed": False,
                "reason": f"Scope violation: '{requested_action}' outside allowed agent scopes {allowed_scopes}",
            }
        return {"is_ai_agent": True, "agent_id": aid, "allowed": True, "reason": "Within AI agent scope and rate quota"}


class ClientSideMonitor:
    """Monitors third-party browser JS, SRI integrity, Magecart scripts, and CSP violation reports."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._csp_reports: List[Dict[str, Any]] = []
        self._script_alerts: List[Dict[str, Any]] = []

    def inspect_scripts(self, scripts: List[Dict[str, Any]]) -> Dict[str, Any]:
        alerts: List[Dict[str, Any]] = []
        for sc in scripts:
            src = str(sc.get("src") or "")
            sri = str(sc.get("integrity") or "")
            if src.startswith("http"):
                trusted = any(host in src for host in _APPROVED_SCRIPT_DEFAULT_HOSTS)
                if not trusted and not sri.startswith(("sha256-", "sha384-", "sha512-")):
                    alerts.append(
                        {
                            "src": src,
                            "risk": "high",
                            "kind": "unverified_third_party_script",
                            "detail": "External script lacks Subresource Integrity (SRI) hash (Magecart/formjacking risk)",
                        }
                    )
        with self._lock:
            self._script_alerts.extend(alerts)
            self._script_alerts = self._script_alerts[-200:]
        return {"checked": len(scripts), "alerts": alerts}

    def ingest_csp_report(self, report: Dict[str, Any]) -> Dict[str, Any]:
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "blocked_uri": str(report.get("blocked-uri") or report.get("blockedURI") or ""),
            "violated_directive": str(report.get("violated-directive") or report.get("effectiveDirective") or ""),
            "document_uri": str(report.get("document-uri") or report.get("documentURI") or ""),
        }
        with self._lock:
            self._csp_reports.append(entry)
            self._csp_reports = self._csp_reports[-200:]
        return entry

    def summary(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "recent_csp_violations": list(reversed(self._csp_reports[-25:])),
                "script_alerts": list(reversed(self._script_alerts[-25:])),
            }


_WAAP_BEHAVIORAL = BehavioralWAF()
_WAAP_LOGIC = BusinessLogicGuard()
_WAAP_BOT = BotDDoSShield()
_WAAP_AGENT_GUARD = AIAgentGuardrails()
_CLIENT_MONITOR = ClientSideMonitor()


def get_waap_components() -> Dict[str, Any]:
    return {
        "behavioral": _WAAP_BEHAVIORAL,
        "logic": _WAAP_LOGIC,
        "bot": _WAAP_BOT,
        "ai_agent": _WAAP_AGENT_GUARD,
        "client_monitor": _CLIENT_MONITOR,
    }
