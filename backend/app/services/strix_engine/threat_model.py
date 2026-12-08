"""Run-scoped Threat Model engine with target identity normalization."""
from __future__ import annotations

import re
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

_DEFAULT_PORTS = {"http": "80", "https": "443"}

REQUIRED_SECTIONS = (
    "overview",
    "trust_boundaries",
    "attack_surface",
    "severity_calibration",
)


def _remote_authority(target: str) -> str:
    candidate = target if "://" in target else f"//{target}"
    parts = urlsplit(candidate)
    host = (parts.hostname or "").lower()
    if not host:
        return ""
    scheme = (parts.scheme or "https").lower()
    port = str(parts.port) if parts.port else _DEFAULT_PORTS.get(scheme, "")
    return f"{host}:{port}" if port else host


def normalize_target_identity(target: str) -> str:
    """Collapse URLs, hosts/ports, and git remotes onto a canonical target key."""
    candidate = target.strip()
    if not candidate:
        return "unknown"
    scp_style = re.match(r"^(?:[^@/]+@)?(?P<host>[^:/]+):(?P<path>.+)$", candidate)
    if scp_style and "://" not in candidate:
        candidate = f"https://{scp_style['host']}/{scp_style['path'].lstrip('/')}"
    elif "://" in candidate:
        scheme = candidate.split("://", 1)[0].lower()
        if scheme in {"ssh", "git"}:
            candidate = f"https://{candidate.split('://', 1)[1]}"
    authority = _remote_authority(candidate)
    if not authority:
        return re.sub(r"\s+", " ", candidate.lower()).strip()
    parsed = urlsplit(candidate if "://" in candidate else f"//{candidate}")
    path = parsed.path.rstrip("/")
    return f"{authority}{path}".removesuffix(".git")


class ThreatModelStore:
    """Thread-safe per-run store for normalized threat models and amendments."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._models: Dict[str, Dict[str, Any]] = {}

    def record(
        self,
        *,
        target: str,
        overview: str,
        trust_boundaries: List[str],
        attack_surface: List[Dict[str, Any]],
        severity_calibration: Dict[str, str],
        attacker_profiles: Optional[List[str]] = None,
        critical_assets: Optional[List[str]] = None,
        author_agent: str = "root",
    ) -> Dict[str, Any]:
        key = normalize_target_identity(target)
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            model = {
                "target": target,
                "target_identity": key,
                "overview": overview,
                "trust_boundaries": list(trust_boundaries),
                "attack_surface": list(attack_surface),
                "severity_calibration": dict(severity_calibration),
                "attacker_profiles": list(attacker_profiles or ["Unauthenticated Internet Attacker", "Authenticated Low-Privilege User"]),
                "critical_assets": list(critical_assets or []),
                "amendments": [],
                "author_agent": author_agent,
                "created_at": now,
                "updated_at": now,
            }
            self._models[key] = model
            return dict(model)

    def amend(
        self,
        *,
        target: str,
        section: str,
        addition: str,
        author_agent: str = "worker",
    ) -> Optional[Dict[str, Any]]:
        key = normalize_target_identity(target)
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            model = self._models.get(key)
            if model is None:
                return None
            model["amendments"].append(
                {
                    "section": section,
                    "addition": addition,
                    "author_agent": author_agent,
                    "timestamp": now,
                }
            )
            if section == "trust_boundaries" and addition not in model["trust_boundaries"]:
                model["trust_boundaries"].append(addition)
            elif section == "critical_assets" and addition not in model["critical_assets"]:
                model["critical_assets"].append(addition)
            model["updated_at"] = now
            return dict(model)

    def get(self, target: str) -> Optional[Dict[str, Any]]:
        key = normalize_target_identity(target)
        with self._lock:
            m = self._models.get(key)
            return dict(m) if m is not None else None

    def all_models(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(m) for m in self._models.values()]
