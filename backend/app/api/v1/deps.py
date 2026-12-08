from __future__ import annotations

from fastapi import Cookie, Depends, HTTPException, Request, status
from loguru import logger
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from app.core.clerk import verify_clerk_token
from app.core.config import get_settings
from app.core.security import decode_token
from app.db.database import get_db
from app.db.repositories import find_one_doc, insert_doc, update_one_doc
from app.models.user import User

settings = get_settings()


def _get_or_create_dev_user(db: Database) -> User:
    """Get or create a development test user in MongoDB."""
    test_email = "test@sentinelnexus.dev"
    user = find_one_doc(db, "users", User, {"email": test_email})
    if user:
        return user

    user = User(
        email=test_email,
        username="dev_user",
        full_name="Development User",
        hashed_password="!",
        oauth_provider="clerk",
        oauth_provider_id="dev_user_id",
        is_active=True,
    )
    try:
        return insert_doc(db, "users", user)
    except DuplicateKeyError:
        existing = find_one_doc(db, "users", User, {"email": test_email})
        if existing:
            return existing
        raise


def _fetch_clerk_user_details(clerk_user_id: str) -> dict | None:
    import json
    import urllib.request

    if not settings.CLERK_SECRET_KEY:
        logger.warning("CLERK_SECRET_KEY not set — cannot fetch user details from Clerk API")
        return None

    try:
        url = f"https://api.clerk.com/v1/users/{clerk_user_id}"
        req = urllib.request.Request(url)
        req.add_header("Authorization", f"Bearer {settings.CLERK_SECRET_KEY}")
        req.add_header("Content-Type", "application/json")

        with urllib.request.urlopen(req, timeout=10) as response:
            data = json.loads(response.read().decode())

        email = None
        email_addresses = data.get("email_addresses", [])
        if email_addresses:
            for ea in email_addresses:
                if ea.get("id") == data.get("primary_email_address_id"):
                    email = ea.get("email_address")
                    break
            if not email:
                email = email_addresses[0].get("email_address")

        return {
            "email": email,
            "first_name": data.get("first_name", ""),
            "last_name": data.get("last_name", ""),
            "image_url": data.get("image_url"),
            "username": data.get("username"),
        }
    except Exception as e:
        logger.error(f"Failed to fetch Clerk user details for {clerk_user_id}: {e}")
        return None


def _find_or_create_clerk_user(db: Database, clerk_id: str, payload: dict) -> User | None:
    """Find a user by Clerk ID, or by email, or auto-create them in MongoDB."""
    user = find_one_doc(db, "users", User, {"oauth_provider_id": clerk_id, "oauth_provider": "clerk"})
    if user:
        return user

    email = payload.get("email") or payload.get("email_address")
    first_name = payload.get("first_name", "")
    last_name = payload.get("last_name", "")
    image_url = payload.get("picture") or payload.get("image_url")

    if not email:
        clerk_details = _fetch_clerk_user_details(clerk_id)
        if clerk_details:
            email = clerk_details.get("email")
            first_name = clerk_details.get("first_name", first_name)
            last_name = clerk_details.get("last_name", last_name)
            image_url = clerk_details.get("image_url", image_url)

    if not email:
        logger.warning(f"Could not resolve email for clerk_id={clerk_id}")
        return None

    email_norm = str(email).strip().lower()
    user = find_one_doc(db, "users", User, {"email": email_norm})
    if user:
        updates = {"oauth_provider": "clerk", "oauth_provider_id": clerk_id}
        full_name = f"{first_name} {last_name}".strip()
        if full_name:
            updates["full_name"] = full_name
            user.full_name = full_name
        if image_url:
            updates["avatar_url"] = image_url
            user.avatar_url = image_url
        user.oauth_provider = "clerk"
        user.oauth_provider_id = clerk_id
        update_one_doc(db, "users", {"id": user.id}, updates)
        return user

    username_base = email_norm.split("@")[0]
    username = username_base
    counter = 1
    while db["users"].find_one({"username": username}, {"_id": 1}) is not None:
        username = f"{username_base}_{counter}"
        counter += 1

    full_name = f"{first_name} {last_name}".strip() or username
    user = User(
        email=email_norm,
        username=username,
        full_name=full_name,
        hashed_password="!clerk-oauth",
        oauth_provider="clerk",
        oauth_provider_id=clerk_id,
        avatar_url=image_url,
        is_active=True,
    )
    try:
        return insert_doc(db, "users", user)
    except DuplicateKeyError:
        return find_one_doc(
            db, "users", User, {"oauth_provider_id": clerk_id, "oauth_provider": "clerk"}
        ) or find_one_doc(db, "users", User, {"email": email_norm})


def get_token(
    request: Request,
    access_token: str | None = Cookie(default=None),
) -> tuple[str | None, bool]:
    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.startswith("Bearer "):
        token = auth_header.replace("Bearer ", "")
        return token, True
    if access_token:
        return access_token, False
    return None, False


def get_current_user(
    request: Request,
    db: Database = Depends(get_db),
    access_token: str | None = Cookie(default=None),
) -> User:
    token, maybe_clerk = get_token(request, access_token)

    if token:
        if maybe_clerk:
            payload = verify_clerk_token(token)
            if payload:
                clerk_id = payload.get("sub")
                user = _find_or_create_clerk_user(db, clerk_id, payload)
                if user:
                    return user

        try:
            payload = decode_token(token)
            user_id = payload.get("sub")
            if user_id:
                user = find_one_doc(db, "users", User, {"id": user_id})
                if user:
                    return user
        except Exception as e:
            logger.debug(f"Local JWT decode failed: {e}")

    if not settings.is_production:
        return _get_or_create_dev_user(db)

    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or missing token")


def get_current_active_user(current_user: User = Depends(get_current_user)) -> User:
    if not current_user.is_active:
        raise HTTPException(status_code=400, detail="User account is inactive")
    return current_user


def get_current_user_optional(
    request: Request,
    db: Database = Depends(get_db),
    access_token: str | None = Cookie(default=None),
) -> User | None:
    try:
        return get_current_user(request, db, access_token)
    except HTTPException:
        return None
