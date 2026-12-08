"""OAuth User Sync Service (MongoDB)."""
from __future__ import annotations

import re
import secrets
from typing import Optional

from loguru import logger
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from app.db.repositories import find_one_doc, insert_doc, update_one_doc
from app.models.user import User
from app.schemas.user import UserCreate
from app.services.user_service import UserService


def _safe_username(email: str, provider: str, provider_id: str) -> str:
    local = email.split("@")[0]
    local = re.sub(r"[^a-zA-Z0-9_\-]", "_", local)[:30]
    suffix = f"_{provider_id[:6]}"
    return f"{local}{suffix}"


def sync_oauth_user(
    db: Database,
    *,
    email: str,
    name: Optional[str],
    provider_id: str,
    provider: str,
    avatar_url: Optional[str] = None,
) -> str:
    """Upsert a user from OAuth profile data. Returns the user's UUID string."""
    email = (email or "").strip().lower()
    if not email:
        raise ValueError("OAuth profile missing email")

    # 1) Exact provider match
    user = find_one_doc(db, "users", User, {"oauth_provider": provider, "oauth_provider_id": provider_id})
    if user:
        updates = {}
        if name:
            updates["full_name"] = name
        if avatar_url:
            updates["avatar_url"] = avatar_url
        if updates:
            update_one_doc(db, "users", {"id": user.id}, updates)
        return user.id

    # 2) Email-based account linking
    user = find_one_doc(db, "users", User, {"email": email})
    if user:
        updates = {}
        if not user.oauth_provider:
            updates["oauth_provider"] = provider
            updates["oauth_provider_id"] = provider_id
        if name:
            updates["full_name"] = name or user.full_name
        if avatar_url:
            updates["avatar_url"] = avatar_url
        if updates:
            update_one_doc(db, "users", {"id": user.id}, updates)
        return user.id

    # 3) Create new user (ensure username uniqueness)
    base_username = _safe_username(email, provider, provider_id)
    username = base_username
    attempt = 0
    while db["users"].find_one({"username": username}, {"_id": 1}) is not None:
        attempt += 1
        username = f"{base_username}_{attempt}"

    user_in = UserCreate(
        email=email,
        username=username,
        password=secrets.token_urlsafe(32),
        full_name=name or username,
    )
    user = UserService.create_user(db, user_in, commit=False)
    user.oauth_provider = provider
    user.oauth_provider_id = provider_id
    if avatar_url:
        user.avatar_url = avatar_url

    try:
        insert_doc(db, "users", user)
        return user.id
    except DuplicateKeyError:
        logger.warning("DuplicateKeyError during OAuth sync; resolving existing user")
        existing = find_one_doc(
            db, "users", User, {"oauth_provider": provider, "oauth_provider_id": provider_id}
        ) or find_one_doc(db, "users", User, {"email": email})
        if existing:
            return existing.id
        raise
