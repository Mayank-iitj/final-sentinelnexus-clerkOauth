from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import Field

from app.models._base import MongoDoc, utcnow


class Payment(MongoDoc):
    transaction_id: str
    user_id: str
    amount: float
    status: str = "PENDING"
    product_info: str
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: Optional[datetime] = None
