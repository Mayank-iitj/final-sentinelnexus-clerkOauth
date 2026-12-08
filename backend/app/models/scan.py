from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional

from pydantic import Field

from app.models._base import MongoDoc, utcnow


class Scan(MongoDoc):
    created_at: datetime = Field(default_factory=utcnow)
    user_id: Optional[str] = None
    project_id: Optional[str] = None

    target: str
    scan_type: str = "code"
    status: str = "queued"

    pii_risk_score: int = 0
    risk_level: str = "low"
    cvss_max_score: Optional[float] = None
    finding_count: int = 0
    duration_ms: Optional[int] = None

    trust_score: Optional[int] = None
    compliance_frameworks: Optional[Dict[str, Any]] = None

    is_archived: bool = False
    meta: Dict[str, Any] = Field(default_factory=dict)
    result: Optional[str] = None
