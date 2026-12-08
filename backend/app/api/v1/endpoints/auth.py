from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from jose import JWTError
from pymongo.database import Database
from redis.asyncio import Redis

from app.api.v1.deps import get_current_user_optional
from app.core.config import get_settings
from app.core.rate_limit import safe_rate_limiter
from app.core.security import create_access_token, create_refresh_token, decode_token
from app.db.database import get_db
from app.db.repositories import find_one_doc, insert_doc, update_one_doc
from app.models.user import User
from app.schemas.token import TokenResponse
from app.services.demo_seeder import seed_demo_account
from app.services.redis_store import RefreshTokenStore, new_jti

router = APIRouter(prefix="/auth", tags=["auth"])
settings = get_settings()


def get_redis(request: Request) -> Redis | None:
    return getattr(request.app.state, "redis", None)


def _cookie_options(request: Request) -> dict:
    secure = settings.is_production
    return {
        "httponly": True,
        "secure": secure,
        "samesite": "lax",
        "path": "/",
    }


def _set_auth_cookies(response: JSONResponse, request: Request, *, user_id: str, refresh_jti: str) -> None:
    access = create_access_token({"sub": user_id})
    refresh = create_refresh_token({"sub": user_id, "jti": refresh_jti})

    response.set_cookie("access_token", access, max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60, **_cookie_options(request))
    response.set_cookie("refresh_token", refresh, max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 3600, **_cookie_options(request))


@router.post("/login", response_model=TokenResponse, status_code=403)
def login_disabled():
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Password login disabled – use Clerk.",
    )


@router.post("/register", status_code=403)
def register_disabled():
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Manual registration disabled – use Clerk.",
    )


@router.post("/demo", response_model=TokenResponse)
async def demo_login(
    request: Request,
    db: Database = Depends(get_db),
    redis: Redis | None = Depends(get_redis),
    _rl=Depends(safe_rate_limiter(times=5, seconds=60)),
):
    import uuid

    demo_id = str(uuid.uuid4())
    user = User(
        id=demo_id,
        email=f"demo_guest_{demo_id[:8]}@sentinelnexus.demo",
        username=f"demo_user_{demo_id[:8]}",
        full_name="Demo Guest",
        hashed_password="demo_no_login_allowed",
        is_active=True,
    )
    insert_doc(db, "users", user)
    seed_demo_account(db, demo_id)

    refresh_jti = new_jti()
    if redis is not None:
        store = RefreshTokenStore(redis)
        await store.allow(
            user_id=demo_id,
            jti=refresh_jti,
            ttl=timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
        )

    access = create_access_token({"sub": demo_id})
    refresh_tok = create_refresh_token({"sub": demo_id, "jti": refresh_jti})

    resp = JSONResponse({"access_token": access, "token_type": "bearer"})
    _set_auth_cookies(resp, request, user_id=demo_id, refresh_jti=refresh_jti)
    return resp


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    request: Request,
    redis: Redis | None = Depends(get_redis),
    refresh_token: str | None = Cookie(default=None),
    _rl=Depends(safe_rate_limiter(times=10, seconds=60)),
):
    if not refresh_token:
        raise HTTPException(status_code=401, detail="Missing refresh token")
    if redis is None:
        raise HTTPException(status_code=503, detail="Token refresh unavailable (Redis offline)")

    try:
        payload = decode_token(refresh_token)
    except (JWTError, Exception):
        raise HTTPException(status_code=401, detail="Invalid refresh token")

    if payload.get("type") != "refresh":
        raise HTTPException(status_code=401, detail="Invalid refresh token")

    user_id = payload.get("sub")
    jti = payload.get("jti")
    if not user_id or not jti:
        raise HTTPException(status_code=401, detail="Invalid refresh token")

    store = RefreshTokenStore(redis)
    if not await store.is_allowed(user_id=user_id, jti=jti):
        raise HTTPException(status_code=401, detail="Refresh token revoked")

    await store.revoke(user_id=user_id, jti=jti)
    new_refresh_jti = new_jti()
    await store.allow(
        user_id=user_id,
        jti=new_refresh_jti,
        ttl=timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    )

    access = create_access_token({"sub": user_id})
    refresh_new = create_refresh_token({"sub": user_id, "jti": new_refresh_jti})

    resp = JSONResponse({"access_token": access, "token_type": "bearer"})
    resp.set_cookie("access_token", access, max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60, **_cookie_options(request))
    resp.set_cookie("refresh_token", refresh_new, max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 3600, **_cookie_options(request))
    return resp


@router.post("/logout")
async def logout(request: Request):
    resp = JSONResponse({"ok": True})
    opts = _cookie_options(request)
    resp.delete_cookie("access_token", path=opts["path"])
    resp.delete_cookie("refresh_token", path=opts["path"])
    return resp


@router.get("/me")
async def me(
    request: Request,
    db: Database = Depends(get_db),
    user=Depends(get_current_user_optional),
):
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return {
        "id": user.id,
        "email": user.email,
        "username": user.username,
        "full_name": user.full_name,
        "avatar_url": user.avatar_url,
        "oauth_provider": user.oauth_provider,
    }


@router.post("/clerk/webhook")
async def clerk_webhook(
    request: Request,
    db: Database = Depends(get_db),
):
    from loguru import logger
    from svix.webhooks import Webhook, WebhookVerificationError

    if settings.CLERK_WEBHOOK_SECRET:
        svix_id = request.headers.get("svix-id")
        svix_timestamp = request.headers.get("svix-timestamp")
        svix_signature = request.headers.get("svix-signature")

        if not svix_id or not svix_timestamp or not svix_signature:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing svix headers")

        payload = await request.body()
        wh = Webhook(settings.CLERK_WEBHOOK_SECRET)
        try:
            wh.verify(payload, {
                "svix-id": svix_id,
                "svix-timestamp": svix_timestamp,
                "svix-signature": svix_signature,
            })
        except WebhookVerificationError:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid signature")
    else:
        logger.warning("CLERK_WEBHOOK_SECRET not set – skipping verification")

    try:
        body = await request.json()
        event_type = body.get("type")
        data = body.get("data", {})

        clerk_id = data.get("id")
        email = data.get("email_addresses", [{}])[0].get("email_address") if data.get("email_addresses") else None
        first_name = data.get("first_name", "")
        last_name = data.get("last_name", "")
        image_url = data.get("image_url")

        if not email or not clerk_id:
            return {"status": "error", "detail": "Missing email or clerk_id"}

        email_norm = str(email).strip().lower()

        if event_type == "user.created":
            existing_user = find_one_doc(db, "users", User, {"oauth_provider_id": clerk_id, "oauth_provider": "clerk"})
            if existing_user:
                return {"status": "ok", "action": "skipped"}

            username_base = email_norm.split("@")[0]
            username = username_base
            counter = 1
            while db["users"].find_one({"username": username}, {"_id": 1}) is not None:
                username = f"{username_base}_{counter}"
                counter += 1

            user = User(
                email=email_norm,
                username=username,
                full_name=f"{first_name} {last_name}".strip() or username_base,
                hashed_password="!clerk-oauth-only",
                oauth_provider="clerk",
                oauth_provider_id=clerk_id,
                avatar_url=image_url,
                is_active=True,
            )
            insert_doc(db, "users", user)
            return {"status": "ok", "action": "created", "user_id": user.id}

        elif event_type == "user.updated":
            user = find_one_doc(db, "users", User, {"oauth_provider_id": clerk_id, "oauth_provider": "clerk"})
            if user:
                updates = {"email": email_norm}
                full = f"{first_name} {last_name}".strip()
                if full:
                    updates["full_name"] = full
                if image_url:
                    updates["avatar_url"] = image_url
                update_one_doc(db, "users", {"id": user.id}, updates)
                return {"status": "ok", "action": "updated"}
            return {"status": "ok", "action": "not_found"}

        elif event_type == "user.deleted":
            user = find_one_doc(db, "users", User, {"oauth_provider_id": clerk_id, "oauth_provider": "clerk"})
            if user:
                update_one_doc(db, "users", {"id": user.id}, {"is_active": False})
                return {"status": "ok", "action": "deactivated"}
            return {"status": "ok", "action": "not_found"}

        return {"status": "ok", "action": "unhandled"}
    except Exception as e:
        logger.error(f"Clerk webhook error: {e}", exc_info=True)
        return {"status": "error", "detail": str(e)}
