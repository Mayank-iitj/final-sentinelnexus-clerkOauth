"""Notification Service (MongoDB + Real-Time SSE Broadcast)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pymongo.database import Database

from app.db.realtime import realtime_bus
from app.db.repositories import count_docs, insert_many_docs, update_many_docs
from app.models.alert import Alert

_SEVERITY_ORDER = {"critical": 4, "high": 3, "medium": 2, "low": 1, "none": 0}


def create_alerts_from_scan(
    db: Database,
    *,
    scan_id: str,
    user_id: str,
    target: str,
    findings: List[Dict[str, Any]],
    threshold_severity: str = "high",
) -> int:
    """Persist Alert documents for findings at or above threshold_severity and push real-time SSE."""
    threshold = _SEVERITY_ORDER.get(threshold_severity.lower(), 3)
    to_insert: List[Alert] = []

    alert_type_map = {
        "prompt_injection": "prompt_injection",
        "jailbreak_attempt": "prompt_injection",
        "pii_exfiltration_attempt": "prompt_injection",
        "system_prompt_leakage": "prompt_injection",
        "credit_card_number": "pii",
        "social_security_number": "pii",
        "email_address": "pii",
        "iban_number": "pii",
        "passport_number": "pii",
        "phone_number": "pii",
    }

    for f in findings:
        sev = f.get("severity", "low").lower()
        if _SEVERITY_ORDER.get(sev, 0) < threshold:
            continue

        cvss_score: Optional[float] = f.get("cvss_score")
        finding_type = f.get("finding_type", "unknown")
        cwe = f.get("cwe", "")
        message = f.get("message", "")

        title = f"[{sev.upper()}] {finding_type.replace('_', ' ').title()} detected"
        if cwe:
            title += f" ({cwe})"

        description = (
            f"A <b>{sev}</b> severity finding was detected in scan target "
            f"<i>{target[:120]}</i>.\n\n"
            f"Finding: {message}\n"
            f"CVSS v3.1 Score: {cvss_score:.1f}"
            if cvss_score
            else f"Finding: {message}"
        )

        to_insert.append(
            Alert(
                user_id=user_id,
                scan_id=scan_id,
                alert_type=alert_type_map.get(finding_type, "code_finding"),
                severity=sev,
                cvss_score=cvss_score,
                title=title,
                description=description if isinstance(description, str) else str(description),
                link=f"/scans/{scan_id}",
                is_read=False,
                meta={
                    "finding_type": finding_type,
                    "cvss_vector": f.get("cvss_vector", ""),
                    "target": target,
                },
            )
        )

    if to_insert:
        insert_many_docs(db, "alerts", to_insert)
        realtime_bus.publish(
            "new_alerts",
            user_id=user_id,
            collection="alerts",
            data={
                "created": len(to_insert),
                "unread": get_unread_count(db, user_id=user_id),
                "scan_id": scan_id,
            },
        )

    return len(to_insert)


def get_unread_count(db: Database, *, user_id: str) -> int:
    return count_docs(db, "alerts", {"user_id": user_id, "is_read": False})


def mark_all_read(db: Database, *, user_id: str) -> int:
    """Mark all unread alerts for user as read. Returns documents updated."""
    updated = update_many_docs(db, "alerts", {"user_id": user_id, "is_read": False}, {"is_read": True})
    realtime_bus.publish(
        "alerts_read",
        user_id=user_id,
        collection="alerts",
        data={"unread": 0},
    )
    return updated
