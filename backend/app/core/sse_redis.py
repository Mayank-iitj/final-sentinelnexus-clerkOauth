"""Cross-worker Redis Pub/Sub Helper for Real-Time SSE Streams."""
from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator, Dict

from loguru import logger

from app.core.config import get_settings


def is_sse_redis_enabled_for_current_loop() -> bool:
    """Return True only when Redis limiter/SSE is initialized for the active running loop."""
    try:
        from app.core.rate_limit import get_limiter_loop, is_limiter_ready

        if not is_limiter_ready():
            return False
        loop = asyncio.get_running_loop()
        if loop.is_closed():
            return False
        limiter_loop = get_limiter_loop()
        return limiter_loop is not None and loop is limiter_loop
    except RuntimeError:
        return False
    except Exception:
        return False


def _redis_enabled() -> bool:
    return is_sse_redis_enabled_for_current_loop()


async def publish_sse_event(channel: str, event: Dict[str, Any]) -> None:
    if not _redis_enabled():
        return
    r = None
    try:
        from redis.asyncio import from_url as redis_from_url

        settings = get_settings()
        r = redis_from_url(
            settings.REDIS_URL,
            encoding="utf-8",
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
        )
        await r.publish(channel, json.dumps(event, default=str))
    except asyncio.CancelledError:
        return
    except Exception as err:
        logger.debug(f"Redis SSE publish skipped ({channel}): {err}")
    finally:
        if r is not None:
            try:
                await asyncio.wait_for(r.aclose(), timeout=1.0)
            except BaseException:
                pass


async def subscribe_sse_redis(
    channel: str,
    *,
    stop_events: tuple[str, ...] = ("completed", "failed", "stopped"),
) -> AsyncIterator[Dict[str, Any]]:
    if not _redis_enabled():
        return
    r = None
    pubsub = None
    try:
        from redis.asyncio import from_url as redis_from_url

        settings = get_settings()
        r = redis_from_url(
            settings.REDIS_URL,
            encoding="utf-8",
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=15,
        )
        pubsub = r.pubsub()
        await pubsub.subscribe(channel)
        async for msg in pubsub.listen():
            if msg.get("type") != "message":
                continue
            data = json.loads(msg["data"])
            yield data
            if data.get("event") in stop_events:
                break
    except asyncio.CancelledError:
        return
    except Exception as err:
        logger.debug(f"Redis SSE subscribe fallback ({channel}): {err}")
    finally:
        if pubsub is not None:
            try:
                await asyncio.wait_for(pubsub.unsubscribe(channel), timeout=1.0)
            except BaseException:
                pass
        if r is not None:
            try:
                await asyncio.wait_for(r.aclose(), timeout=1.0)
            except BaseException:
                pass
