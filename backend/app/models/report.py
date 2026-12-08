from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional

from pydantic import Field

from app.models._base import MongoDoc, utcnow


class Report(MongoDoc):
    created_at: datetime = Field(default_factory=utcnow)
    scan_id: str = ""
    user_id: str
    format: str = "pdf"
    status: str = "generating"
    file_path: Optional[str] = None
    file_size_bytes: Optional[int] = None
    finding_count: int = 0
    max_cvss: Optional[float] = None
    error_message: Optional[str] = None
    meta: Dict[str, Any] = Field(default_factory=dict)
