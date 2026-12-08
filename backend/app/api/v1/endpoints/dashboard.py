from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from fastapi import APIRouter, Depends
from pymongo import DESCENDING
from pymongo.database import Database

from app.api.v1.deps import get_current_active_user
from app.db.database import get_db
from app.db.repositories import count_docs, find_many_docs
from app.models.alert import Alert
from app.models.scan import Scan

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/stats")
def dashboard_stats(
    db: Database = Depends(get_db),
    user=Depends(get_current_active_user),
) -> Dict[str, Any]:
    """Returns live MongoDB-computed dashboard statistics for the authenticated user."""
    user_id = user.id
    now = datetime.now(timezone.utc)
    last_24h = now - timedelta(hours=24)
    last_7d = now - timedelta(days=7)

    scans_24h = count_docs(
        db,
        "scans",
        {"user_id": user_id, "created_at": {"$gte": last_24h}, "is_archived": False},
    )

    open_risks = count_docs(
        db,
        "alerts",
        {"user_id": user_id, "is_read": False, "severity": {"$in": ["high", "critical"]}},
    )

    unread_notifications = count_docs(db, "alerts", {"user_id": user_id, "is_read": False})

    scans_7d = find_many_docs(
        db,
        "scans",
        Scan,
        {
            "user_id": user_id,
            "created_at": {"$gte": last_7d},
            "is_archived": False,
            "status": "completed",
        },
    )
    if scans_7d:
        clean = sum(1 for s in scans_7d if (s.risk_level or "low") not in ("critical", "high"))
        compliance_score = round((clean / len(scans_7d)) * 100)
    else:
        compliance_score = 100

    all_alerts = find_many_docs(db, "alerts", Alert, {"user_id": user_id})
    sev_dist: Dict[str, int] = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    for a in all_alerts:
        sev = a.severity or "low"
        sev_dist[sev] = sev_dist.get(sev, 0) + 1

    recent_scans_rows = find_many_docs(
        db,
        "scans",
        Scan,
        {"user_id": user_id, "is_archived": False},
        sort=[("created_at", DESCENDING)],
        limit=5,
    )
    recent_scans = [
        {
            "scan_id": s.id,
            "target": s.target,
            "scan_type": s.scan_type,
            "risk_level": s.risk_level,
            "score": s.pii_risk_score,
            "cvss_max": s.cvss_max_score,
            "finding_count": s.finding_count,
            "created_at": s.created_at.isoformat() if s.created_at else "",
        }
        for s in recent_scans_rows
    ]

    recent_alerts_rows = find_many_docs(
        db,
        "alerts",
        Alert,
        {"user_id": user_id},
        sort=[("created_at", DESCENDING)],
        limit=5,
    )
    recent_alerts = [
        {
            "id": a.id,
            "title": a.title,
            "severity": a.severity,
            "cvss_score": a.cvss_score,
            "alert_type": a.alert_type,
            "is_read": a.is_read,
            "link": a.link,
            "created_at": a.created_at.isoformat() if a.created_at else "",
        }
        for a in recent_alerts_rows
    ]

    active_projects = count_docs(db, "projects", {"owner_id": user_id, "is_archived": False})
    total_scans = count_docs(db, "scans", {"user_id": user_id, "is_archived": False})

    return {
        "scans_last_24h": scans_24h,
        "total_scans": total_scans,
        "open_risks": open_risks,
        "unread_notifications": unread_notifications,
        "compliance_score": compliance_score,
        "severity_distribution": sev_dist,
        "active_projects": active_projects,
        "recent_scans": recent_scans,
        "recent_alerts": recent_alerts,
    }
