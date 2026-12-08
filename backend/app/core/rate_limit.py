"""
Resilient Sliding-Window Rate Limiter
===================================
Uses Redis + fastapi-limiter when Redis is connected AND falls back to a
thread-safe bounded in-memory sliding-window limiter when Redis is unavailable
or in tests — so rate limiting is NEVER a silent no-op.
"""
from __future__ import annotations

import asyncio
import threading
import time
from collections import OrderedDict, deque
from typing import Callable, Deque, Optional

from fastapi import HTTPException, Request, Response, status

from app.core.config import get_settings

_limiter_ready: bool = False
_limiter_loop: Optional[asyncio.AbstractEventLoop] = None
_mem_lock = threading.Lock()
_mem_buckets: "OrderedDict[str, Deque[float]]" = OrderedDict()
_MAX_BUCKETS = 10_000


def mark_limiter_ready(loop: Optional[asyncio.AbstractEventLoop] = None) -> None:
    global _limiter_ready, _limiter_loop
    _limiter_ready = True
    if loop is not None:
        _limiter_loop = loop
        return
    try:
        _limiter_loop = asyncio.get_running_loop()
    except RuntimeError:
        _limiter_loop = None


def reset_limiter_ready() -> None:
    global _limiter_ready, _limiter_loop
    _limiter_ready = False
    _limiter_loop = None


def is_limiter_ready() -> bool:
    return _limiter_ready


def get_limiter_loop() -> Optional[asyncio.AbstractEventLoop]:
    return _limiter_loop


def _client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def check_memory_rate_limit(key: str, *, times: int, seconds: int) -> tuple[bool, int]:
    """Thread-safe sliding-window check. Returns (allowed, retry_after_seconds)."""
    now = time.monotonic()
    cutoff = now - seconds
    with _mem_lock:
        dq = _mem_buckets.get(key)
        if dq is None:
            dq = deque()
            _mem_buckets[key] = dq
            if len(_mem_buckets) > _MAX_BUCKETS:
                _mem_buckets.popitem(last=False)
        else:
            _mem_buckets.move_to_end(key)

        while dq and dq[0] <= cutoff:
            dq.popleft()

        if len(dq) >= times:
            retry_after = max(1, int(seconds - (now - dq[0])) + 1)
            return False, retry_after

        dq.append(now)
        return True, 0


def safe_rate_limiter(*, times: int = 10, seconds: int = 60, scope_key: str = "") -> Callable:
    """
    Returns a FastAPI-compatible dependency callable enforcing rate limits across
    Redis (when initialized on the active loop) with automatic in-memory fallback.
    """

    async def _dependency(request: Request, response: Response) -> None:
        settings = get_settings()
        if not settings.RATE_LIMIT_ENABLED:
            return None

        use_redis = False
        if _limiter_ready:
            try:
                running_loop = asyncio.get_running_loop()
                use_redis = (
                    not running_loop.is_closed()
                    and (_limiter_loop is None or running_loop is _limiter_loop)
                )
            except RuntimeError:
                use_redis = False

        if use_redis:
            try:
                from fastapi_limiter.depends import RateLimiter

                limiter = RateLimiter(times=times, seconds=seconds)
                return await limiter(request, response)
            except HTTPException:
                raise
            except Exception:
                # Fall through to in-memory limiter if Redis hiccups at runtime
                pass

        ip = _client_ip(request)
        bucket = f"{ip}:{scope_key or request.url.path}"
        allowed, retry_after = check_memory_rate_limit(bucket, times=times, seconds=seconds)
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded. Please retry later.",
                headers={"Retry-After": str(retry_after)},
            )
        return None

    return _dependency
