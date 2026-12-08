"""Shared Pydantic base for MongoDB document models."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Type, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T", bound="MongoDoc")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid.uuid4())


def _normalize_dt(val: Any) -> Any:
    if isinstance(val, datetime) and val.tzinfo is None:
        return val.replace(tzinfo=timezone.utc)
    return val


class MongoDoc(BaseModel):
    """Base document model with seamless MongoDB dict <-> Python attribute mapping."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    id: str = Field(default_factory=new_uuid)

    def to_mongo(self) -> Dict[str, Any]:
        data = self.model_dump(mode="python")
        data.pop("_id", None)
        return data

    @classmethod
    def from_mongo(cls: Type[T], doc: Optional[Dict[str, Any]]) -> Optional[T]:
        if doc is None:
            return None
        cleaned = {k: _normalize_dt(v) for k, v in doc.items() if k != "_id"}
        return cls(**cleaned)
