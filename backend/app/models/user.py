from __future__ import annotations

from typing import Optional

from app.models._base import MongoDoc


class User(MongoDoc):
    email: str = ""
    username: str = ""
    full_name: Optional[str] = None
    hashed_password: str = "!"
    is_active: bool = True

    avatar_url: Optional[str] = None

    oauth_provider: Optional[str] = None
    oauth_provider_id: Optional[str] = None

    oauth_provider2: Optional[str] = None
    oauth_provider_id2: Optional[str] = None

    subscription_tier: str = "free"
