from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional

from pydantic import Field

from app.models._base import MongoDoc, utcnow


class Project(MongoDoc):
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    name: str
    description: Optional[str] = None
    owner_id: str
    is_archived: bool = False
    risk_level: str = "low"
    scan_count: int = 0
    open_finding_count: int = 0
    meta: Dict[str, Any] = Field(default_factory=dict)
