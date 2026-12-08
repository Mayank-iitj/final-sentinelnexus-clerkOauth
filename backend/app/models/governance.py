from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import Field

from app.models._base import MongoDoc, utcnow


class AIAsset(MongoDoc):
    user_id: Optional[str] = None
    name: str
    asset_type: str
    provider: Optional[str] = None
    status: str = "active"
    risk_rating: str = "medium"
    compliance_status: str = "compliant"
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class RuntimePolicy(MongoDoc):
    user_id: Optional[str] = None
    name: str
    description: Optional[str] = None
    framework: str
    enforcement_mode: str = "audit"
    is_active: bool = True
    created_at: datetime = Field(default_factory=utcnow)


class AuditTrail(MongoDoc):
    user_id: Optional[str] = None
    action: str
    resource_type: str
    resource_id: str
    status: str
    details: Optional[str] = None
    ip_address: Optional[str] = None
    created_at: datetime = Field(default_factory=utcnow)


class Vendor(MongoDoc):
    user_id: Optional[str] = None
    name: str
    trust_score: int = 500
    risk_level: str = "medium"
    service_provided: Optional[str] = None
    is_approved: bool = False
    created_at: datetime = Field(default_factory=utcnow)
