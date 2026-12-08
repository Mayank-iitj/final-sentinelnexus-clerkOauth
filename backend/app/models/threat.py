from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import Field

from app.models._base import MongoDoc, utcnow


class ThreatPrediction(MongoDoc):
    user_id: Optional[str] = None
    threat_type: str
    description: str
    confidence_score: float
    impact_level: str = "high"
    mitigation_strategy: Optional[str] = None
    is_active: bool = True
    created_at: datetime = Field(default_factory=utcnow)


class DarkWebMention(MongoDoc):
    user_id: Optional[str] = None
    asset_id: Optional[str] = None
    source_forum: Optional[str] = None
    snippet: str
    threat_actor: Optional[str] = None
    severity: str = "high"
    is_resolved: bool = False
    discovered_at: datetime = Field(default_factory=utcnow)
    created_at: datetime = Field(default_factory=utcnow)


class DeepfakeEvent(MongoDoc):
    user_id: Optional[str] = None
    media_url: Optional[str] = None
    content_hash: Optional[str] = None
    confidence_score: float
    analysis_details: Optional[str] = None
    status: str = "flagged"
    created_at: datetime = Field(default_factory=utcnow)
