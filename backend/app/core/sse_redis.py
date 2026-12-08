"""Cross-worker Redis Pub/Sub Helper for Real-Time SSE Streams."""
from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator, Dict, Optional

from loguru import logger

from app.core.config import get_settings


def _redis_enabled() -> bool:
    try:
        from app.core.rate_limit import is_limiter_ready
        # Only attempt Redis SSE pub/sub when Redis was verified at startup
        return is_limiter_ready()
    except Exception:
        return False


async def publish_sse_event(channel: str, event: Dict[str, Any]) -> None:
    if not _redis_enabled():
        return
    try:
        from redis.asyncio import from_url as redis_from_url

        settings = get_settings()
        r = redis_from_url(settings.REDIS_URL, encoding="utf-8", decode_responses=True, socket_connect_timeout=2, socket_timeout=2)
        try:
            await r.publish(channel, json.dumps(event, default=str))
        finally:
            await r.aclose()
    except Exception as err:
        logger.debug(f"Redis SSE publish skipped ({channel}): {err}")


async def subscribe_sse_redis(channel: str, *, stop_events: tuple[str, ...] = ("completed", "failed", "stopped")) -> AsyncIterator[Dict[str, Any]]:
    if not _redis_enabled():
        return
    try:
        from redis.asyncio import from_url as redis_from_url

        settings = get_settings()
        r = redis_from_url(settings.REDIS_URL, encoding="utf-8", decode_responses=True, socket_connect_timeout=2, socket_timeout=15)
        pubsub = r.pubsub()
        await pubsub.subscribe(channel)
        try:
            async for msg in pubsub.listen():
                if msg.get("type") != "message":
                    continue
                data = json.loads(msg["data"])
                yield data
                if data.get("event") in stop_events:
                    break
        finally:
            await pubsub.unsubscribe(channel)
            await r.aclose()
    except asyncio.CancelledError:
        raise
    except Exception as err:
        logger.debug(f"Redis SSE subscribe fallback ({channel}): {err}")
