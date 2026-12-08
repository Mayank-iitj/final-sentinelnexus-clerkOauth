from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Dict

from pymongo.database import Database

from app.db.repositories import find_many_docs
from app.models.governance import Vendor
from app.models.scan import Scan
from app.models.threat import ThreatPrediction


class TrustScoreEngine:
    """Calculates the Universal AI Trust Score™ (0-1000)."""

    @staticmethod
    def _calculate_time_decay(timestamp: datetime) -> float:
        if not timestamp:
            return 1.0
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        days_old = (datetime.now(timezone.utc) - timestamp).days
        return math.pow(0.5, max(0, days_old) / 30.0)

    @staticmethod
    def calculate_score(db: Database, user_id: str) -> Dict[str, Any]:
        SEC_MAX = 400
        VEN_MAX = 200
        COM_MAX = 200
        THR_MAX = 200

        scans = find_many_docs(db, "scans", Scan, {"user_id": user_id})
        security_penalty = 0.0
        for scan in scans:
            decay = TrustScoreEngine._calculate_time_decay(scan.created_at)
            if scan.risk_level == "critical":
                security_penalty += 100 * decay
            elif scan.risk_level == "high":
                security_penalty += 35 * decay
            elif scan.risk_level == "medium":
                security_penalty += 10 * decay
            elif scan.risk_level == "low":
                security_penalty += 2 * decay
        security_penalty = min(SEC_MAX, security_penalty)

        vendors = find_many_docs(db, "vendors", Vendor, {"user_id": user_id})
        vendor_penalty = 0.0
        if vendors:
            total_weight = sum(getattr(v, "criticality", 1.0) for v in vendors)
            if total_weight > 0:
                weighted_score = sum(v.trust_score * getattr(v, "criticality", 1.0) for v in vendors) / total_weight
                vendor_deficit = max(0, 800 - weighted_score)
                vendor_penalty = min(VEN_MAX, math.pow(vendor_deficit / 100.0, 1.5) * 20)

        try:
            threats = find_many_docs(db, "threat_predictions", ThreatPrediction, {"user_id": user_id, "is_active": True})
            threat_penalty = min(THR_MAX, sum(t.confidence_score for t in threats) * 10)
        except Exception:
            threat_penalty = 0

        compliance_penalty = 0
        final_score = int(
            (SEC_MAX - security_penalty)
            + (VEN_MAX - vendor_penalty)
            + (COM_MAX - compliance_penalty)
            + (THR_MAX - threat_penalty)
        )
        final_score = max(0, min(1000, final_score))
        status = "Excellent" if final_score >= 850 else "Good" if final_score >= 700 else "Fair" if final_score >= 500 else "Poor"

        return {
            "trust_score": final_score,
            "status": status,
            "breakdown": {
                "security_posture": int(SEC_MAX - security_penalty),
                "vendor_risk": int(VEN_MAX - vendor_penalty),
                "compliance": int(COM_MAX - compliance_penalty),
                "threat_intel": int(THR_MAX - threat_penalty),
            },
            "recent_changes": [
                {"factor": "Code Security", "impact": f"-{int(security_penalty)}" if security_penalty > 0 else "0"},
                {"factor": "Vendor Risk", "impact": f"-{int(vendor_penalty)}" if vendor_penalty > 0 else "0"},
            ],
        }
