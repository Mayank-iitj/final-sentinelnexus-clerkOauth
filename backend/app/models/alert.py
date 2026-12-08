from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional

from pydantic import Field

from app.models._base import MongoDoc, utcnow


class Alert(MongoDoc):
    created_at: datetime = Field(default_factory=utcnow)
    user_id: Optional[str] = None
    scan_id: Optional[str] = None

    alert_type: str = "code_finding"
    severity: str = "medium"
    cvss_score: Optional[float] = None
    title: str
    description: Optional[str] = None
    link: Optional[str] = None

    is_read: bool = False
    meta: Dict[str, Any] = Field(default_factory=dict)
