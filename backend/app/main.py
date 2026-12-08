from __future__ import annotations

import asyncio
import sys
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any, Dict

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi_limiter import FastAPILimiter
from loguru import logger
from prometheus_fastapi_instrumentator import Instrumentator
from redis.asyncio import Redis
from redis.asyncio import from_url as redis_from_url
from starlette.datastructures import MutableHeaders
from starlette.middleware.sessions import SessionMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Receive, Scope, Send
from sqlalchemy.exc import OperationalError

from app.api.v1.api import api_router
from app.middleware.security_middleware import SecurityMiddleware
from app.core.config import get_settings
from app.core.rate_limit import mark_limiter_ready, reset_limiter_ready
from app.db.database import engine

settings = get_settings()


def _configure_logging() -> None:
    logger.remove()
    logger.add(
        sys.stdout,
        level="DEBUG" if settings.DEBUG else "INFO",
        serialize=not settings.DEBUG,
    )


class SecurityHeadersMiddleware:
    """
    Pure ASGI middleware — intercepts http.response.start to inject security
    headers WITHOUT buffering the response body.

    IMPORTANT: BaseHTTPMiddleware.call_next() buffers streaming responses which
    breaks SSE/StreamingResponse. This pure ASGI implementation avoids that.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: dict) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                headers["X-Frame-Options"] = "DENY"
                headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
                headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=(), payment=()"
                headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains; preload"
                headers["Cross-Origin-Opener-Policy"] = "same-origin-allow-popups"
                headers["Cross-Origin-Resource-Policy"] = "same-origin"
                headers["X-Permitted-Cross-Domain-Policies"] = "none"
                path = scope.get("path", "")
                if path.startswith("/api/") and not path.endswith("/stream") and not path.endswith("/chat"):
                    headers.setdefault("Cache-Control", "no-store, max-age=0")
                headers["Content-Security-Policy"] = (
                    "default-src 'self'; img-src 'self' data:; "
                    "style-src 'self' 'unsafe-inline'; script-src 'self'; "
                    "object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
                )
            await send(message)

        await self.app(scope, receive, send_with_headers)


class GlobalRateLimitAndSizeMiddleware:
    """
    Pure ASGI guard enforcing maximum payload size (12MB) and a global per-IP
    sliding-window ceiling across all routes without buffering streaming responses.
    """

    _MAX_CONTENT_LENGTH = 12 * 1024 * 1024
    _EXEMPT_PATHS = frozenset({"/health", "/metrics", "/"})

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "/")
        headers_dict = dict(scope.get("headers", []))
        content_length_raw = headers_dict.get(b"content-length")
        if content_length_raw:
            try:
                if int(content_length_raw) > self._MAX_CONTENT_LENGTH:
                    resp = JSONResponse(
                        status_code=413,
                        content={"detail": "Request payload exceeds maximum allowed size (12MB)."},
                    )
                    await resp(scope, receive, send)
                    return
            except ValueError:
                pass

        if settings.RATE_LIMIT_ENABLED and path not in self._EXEMPT_PATHS and not scope.get("method", "") == "OPTIONS":
            from app.core.rate_limit import check_memory_rate_limit

            xff = headers_dict.get(b"x-forwarded-for", b"").decode("utf-8", errors="ignore")
            ip = xff.split(",")[0].strip() if xff else ((scope.get("client") or ("unknown", 0))[0])
            ceiling = max(settings.RATE_LIMIT_REQUESTS * 2, 180)
            allowed, retry_after = check_memory_rate_limit(
                f"global:{ip}",
                times=ceiling,
                seconds=settings.RATE_LIMIT_WINDOW_SECONDS,
            )
            if not allowed:
                resp = JSONResponse(
                    status_code=429,
                    content={"detail": "Global rate limit exceeded. Please slow down."},
                    headers={"Retry-After": str(retry_after)},
                )
                await resp(scope, receive, send)
                return

        await self.app(scope, receive, send)


class RequestLoggingMiddleware:
    """
    Pure ASGI request logging middleware — does NOT buffer streaming responses.
    Logs method, path, duration and injects X-Request-Id.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        req_id = dict(scope.get("headers", [])).get(b"x-request-id", b"").decode() or str(uuid.uuid4())
        start = time.time()

        async def send_with_request_id(message: dict) -> None:
            if message["type"] == "http.response.start":
                duration_ms = int((time.time() - start) * 1000)
                logger.bind(
                    request_id=req_id,
                    method=scope.get("method", ""),
                    path=scope.get("path", ""),
                    duration_ms=duration_ms,
                ).info("request")
                headers = MutableHeaders(scope=message)
                headers["X-Request-Id"] = req_id
            await send(message)

        await self.app(scope, receive, send_with_request_id)


def create_app() -> FastAPI:
    _configure_logging()

    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description="AI Compliance & Risk Intelligence Platform",
        openapi_tags=[
            {"name": "auth", "description": "Authentication & OAuth"},
            {"name": "users", "description": "User profile"},
            {"name": "scans", "description": "Security scanning"},
        ],
    )

    app.add_middleware(SessionMiddleware, secret_key=settings.SECRET_KEY)

    app.add_middleware(SecurityHeadersMiddleware)

    # ── SecurityMiddleware ────────────────────────────────────────────────────
    # SECURITY_SHADOW_MODE=true in ALL environments until explicitly changed.
    app.add_middleware(SecurityMiddleware)

    app.add_middleware(RequestLoggingMiddleware)

    # CORSMiddleware MUST be the outermost middleware (added last in Starlette)
    # so that it wraps all inner middlewares (including SecurityMiddleware).
    # This guarantees CORS headers are present even on 400/500 error responses.
    # CORSMiddleware will be wrapped at the ASGI app level below to ensure 
    # it sits outside ServerErrorMiddleware.

    app.include_router(api_router)

    Instrumentator().instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)

    return app


@asynccontextmanager
async def _lifespan(app: FastAPI):
    """Modern FastAPI lifespan — replaces the deprecated @app.on_event pattern."""
    # ── Startup ────────────────────────────────────────────────────────────────
    # Run Alembic migrations to HEAD on every startup.
    # Entire block is non-fatal — a DB connection failure must NEVER crash workers.
    from alembic.config import Config
    from alembic import command as alembic_command

    # Resolve alembic.ini relative to the backend package, not the process CWD.
    # "alembic.ini" only worked if the server happened to be started from
    # backend/; under any other CWD Alembic silently loaded nothing, migrations
    # were skipped, and the schema drifted from the models.
    from pathlib import Path

    _backend_root = Path(__file__).resolve().parent.parent
    alembic_cfg = Config(str(_backend_root / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(_backend_root / "alembic"))
    try:
        alembic_command.upgrade(alembic_cfg, "head")
        logger.info("Database migrations applied successfully (alembic upgrade head)")
    except Exception as alembic_err:
        logger.warning(f"Alembic upgrade skipped or failed (non-fatal): {str(alembic_err).splitlines()[0]}")
        # Fallback: attempt create_all — also non-fatal
        try:
            from app.db.database import Base
            from app.models import governance, threat, scan, project, alert, report  # noqa: F401
            Base.metadata.create_all(bind=engine)
            logger.info("Database tables ensured via create_all fallback")
        except Exception as create_err:
            logger.warning(f"create_all fallback also failed (non-fatal): {str(create_err).splitlines()[0]}")

    # ── Schema safety net ──────────────────────────────────────────────────
    # Idempotently add columns that were introduced in migration dcce824fc07a
    # but may not exist if Alembic failed or was bypassed.  PostgreSQL's
    # IF NOT EXISTS makes these no-ops when already present.
    _schema_patches = [
        "ALTER TABLE scans ADD COLUMN IF NOT EXISTS trust_score INTEGER",
        "ALTER TABLE scans ADD COLUMN IF NOT EXISTS compliance_frameworks JSONB",
        "ALTER TABLE scans ADD COLUMN IF NOT EXISTS metadata JSON DEFAULT '{}'",
        "ALTER TABLE projects ADD COLUMN IF NOT EXISTS metadata JSON DEFAULT '{}'",
        "ALTER TABLE alerts ADD COLUMN IF NOT EXISTS metadata JSON DEFAULT '{}'",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS subscription_tier VARCHAR(50) NOT NULL DEFAULT 'free'",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS avatar_url VARCHAR(2048)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS oauth_provider VARCHAR(32)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS oauth_provider_id VARCHAR(255)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS oauth_provider2 VARCHAR(32)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS oauth_provider_id2 VARCHAR(255)",
    ]
    try:
        with engine.begin() as conn:
            for patch_sql in _schema_patches:
                try:
                    conn.exec_driver_sql(patch_sql)
                except Exception as col_err:
                    # Column may already exist with different constraints — skip
                    logger.debug(f"Schema patch skipped: {str(col_err).splitlines()[0]}")
        logger.info("Schema safety patches applied")
    except Exception as patch_err:
        logger.warning(f"Schema safety patches failed (non-fatal): {str(patch_err).splitlines()[0]}")

    try:
        # Redis (shared)
        # Timeouts matter for a managed/remote Redis: without them a network
        # black-hole hangs startup indefinitely and the deploy never goes live.
        redis: Redis = redis_from_url(
            settings.REDIS_URL,
            encoding="utf-8",
            decode_responses=True,
            socket_connect_timeout=5,
            socket_timeout=5,
            retry_on_timeout=True,
            health_check_interval=30,
        )
        await redis.ping()
        app.state.redis = redis

        # Rate limiter — mark as ready only on success, scoped to active loop
        await FastAPILimiter.init(redis)
        mark_limiter_ready(asyncio.get_running_loop())
        logger.info("Connected to Redis successfully — rate limiter active")
    except Exception as e:
        logger.warning(f"Failed to connect to Redis. Rate limiting/cache disabled. {str(e).splitlines()[0]}")
        app.state.redis = None

    # DB connectivity sanity check — non-fatal, logs warning on failure
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("SELECT 1")
        logger.info("Database connection verified")
    except Exception as e:
        logger.warning(f"DB sanity check failed (non-fatal, will retry on first request): {str(e).splitlines()[0]}")

    logger.info("startup complete")

    yield  # ── application runs ──────────────────────────────────────────────

    # ── Shutdown ───────────────────────────────────────────────────────────────
    try:
        from app.services.strix_engine.run_store import get_run_store
        from app.services.pentagi_engine.flow_store import get_flow_store

        await get_run_store().aclose()
        await get_flow_store().aclose()
    except Exception as drain_err:
        logger.debug(f"Store drain on shutdown skipped: {drain_err}")

    try:
        reset_limiter_ready()
        if getattr(FastAPILimiter, "redis", None) is not None:
            FastAPILimiter.redis = None
    except Exception:
        pass

    redis_conn: Redis | None = getattr(app.state, "redis", None)
    if redis_conn is not None:
        try:
            await redis_conn.aclose()
        except Exception:
            pass
        app.state.redis = None

    try:
        engine.dispose()
    except Exception:
        pass


def create_app() -> FastAPI:
    _configure_logging()

    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description="AI Compliance & Risk Intelligence Platform",
        lifespan=_lifespan,
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None if settings.is_production else "/redoc",
        openapi_url=None if settings.is_production else "/openapi.json",
        openapi_tags=[
            {"name": "auth", "description": "Authentication & OAuth"},
            {"name": "users", "description": "User profile"},
            {"name": "scans", "description": "Security scanning"},
        ],
    )

    app.add_middleware(SessionMiddleware, secret_key=settings.SECRET_KEY, https_only=settings.is_production, same_site="lax")

    app.add_middleware(SecurityHeadersMiddleware)

    # ── SecurityMiddleware ────────────────────────────────────────────────────
    # SECURITY_SHADOW_MODE=true in ALL environments until explicitly changed.
    app.add_middleware(SecurityMiddleware)

    app.add_middleware(GlobalRateLimitAndSizeMiddleware)

    app.add_middleware(RequestLoggingMiddleware)

    # CORSMiddleware MUST be the outermost middleware (added last in Starlette)
    # so that it wraps all inner middlewares (including SecurityMiddleware).
    # This guarantees CORS headers are present even on 400/500 error responses.
    # CORSMiddleware will be wrapped at the ASGI app level below to ensure
    # it sits outside ServerErrorMiddleware.

    app.include_router(api_router)

    Instrumentator().instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)

    @app.get("/", include_in_schema=False)
    async def root() -> Dict[str, str]:
        return {"status": "ok", "app": settings.APP_NAME}

    # GET and HEAD: uptime probes (UptimeRobot, Render) often send HEAD, which
    # a GET-only route answers with 405 — a false outage.
    @app.api_route("/health", methods=["GET", "HEAD"], include_in_schema=False)
    async def health() -> JSONResponse:
        # Two tiers, because they mean different things to Render's health check:
        #   "unhealthy" -> 503, the service cannot serve requests (DB is down).
        #   "degraded"  -> 200, reduced capability but still serving. Returning
        #                  503 here would make Render roll back deploys over a
        #                  non-fatal dependency like a cold cache.
        db_ok = True
        redis_ok = True

        # DB — critical.
        try:
            with engine.connect() as conn:
                conn.exec_driver_sql("SELECT 1")
            db = "ok"
        except Exception as exc:
            logger.error(f"Health check: database unreachable: {exc}")
            db = "error"
            db_ok = False

        # Redis — non-critical.
        try:
            redis: Redis = app.state.redis
            pong = await redis.ping()
            redis_status = "ok" if pong else "error"
            redis_ok = bool(pong)
        except Exception as exc:
            logger.warning(f"Health check: redis unavailable: {exc}")
            redis_status = "unavailable"
            redis_ok = False

        # LLM — non-critical, but the most common misconfiguration in prod.
        key = settings.OPENROUTER_API_KEY
        llm = "ok" if key and not key.startswith("{{") else "unconfigured"

        if not db_ok:
            status_str = "unhealthy"
        elif not redis_ok or llm != "ok":
            status_str = "degraded"
        else:
            status_str = "healthy"

        return JSONResponse(
            status_code=503 if status_str == "unhealthy" else 200,
            content={
                "status": status_str,
                "db": db,
                "redis": redis_status,
                "llm": llm,
                "env": settings.ENV,
            },
        )

    # Global exception handlers
    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        logger.warning(f"HTTP {exc.status_code}: {exc.detail}")
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail, "status_code": exc.status_code}
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        logger.warning(f"Validation error: {exc.errors()}")
        return JSONResponse(
            status_code=422,
            content={
                "detail": "Validation error",
                "errors": [
                    {"field": str(e["loc"]), "message": e["msg"]}
                    for e in exc.errors()
                ]
            }
        )

    @app.exception_handler(OperationalError)
    async def db_operational_exception_handler(request: Request, exc: OperationalError):
        logger.error(f"Database connectivity error on {request.url.path}: {type(exc).__name__}")
        return JSONResponse(
            status_code=503,
            content={"detail": "Database service temporarily unavailable", "status_code": 503},
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        logger.error(f"Unhandled exception: {type(exc).__name__}: {exc}", exc_info=True)
        detail = "Internal server error" if settings.is_production else f"{type(exc).__name__}: {str(exc)}"
        return JSONResponse(
            status_code=500,
            content={"detail": detail, "status_code": 500}
        )

    return app


app = create_app()

# Wrap the FastAPI app instance in CORSMiddleware at the ASGI level.
# This ensures CORSMiddleware is OUTSIDE Starlette's built-in ServerErrorMiddleware.
# Any exception that bubbles up and becomes a 500 will now correctly get CORS headers.
app = CORSMiddleware(
    app=app,
    allow_origins=settings.parsed_allowed_origins,
    allow_origin_regex=r"^https://.*\.vercel\.app$|^https://.*\.mayyanks\.app$|^http://localhost:\d+$",
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "Accept",
        "Origin",
        "X-Requested-With",
        "x-clerk-auth-reason",
        "x-clerk-auth-token",
    ],
)


class _AsgiErrorCatcher:
    """
    Outermost ASGI wrapper that guarantees a JSON body on ANY unhandled
    exception — including ones that escape Starlette's ServerErrorMiddleware
    (e.g. errors during middleware startup or in a CORSMiddleware code path).
    Without this, gunicorn's default 500 handler emits plain-text
    'Internal Server Error' with no CORS or Content-Type headers.
    """

    def __init__(self, asgi_app: Any) -> None:
        self.app = asgi_app

    def __getattr__(self, name: str) -> Any:
        return getattr(self.app, name)

    async def __call__(self, scope: Dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        try:
            await self.app(scope, receive, send)
        except Exception as exc:  # noqa: BLE001
            logger.error(
                f"[AsgiErrorCatcher] unhandled exception: "
                f"{type(exc).__name__}: {exc}",
                exc_info=True,
            )
            import re as _re
            req_headers = dict(scope.get("headers", []))
            origin = req_headers.get(b"origin", b"").decode("utf-8", errors="ignore")
            allowed = settings.parsed_allowed_origins
            origin_ok = origin in allowed or bool(_re.match(r"^https://.*\.vercel\.app$|^https://.*\.mayyanks\.app$|^http://localhost:\d+$", origin))
            err_msg = "Internal server error" if settings.is_production else f"{type(exc).__name__}: {str(exc).replace(chr(34), chr(39))[:300]}"
            body = f'{{"detail":"{err_msg}","status_code":500}}'.encode()
            resp_headers = [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ]
            if origin_ok and origin:
                resp_headers.append((b"access-control-allow-origin", origin.encode()))
                resp_headers.append((b"access-control-allow-credentials", b"true"))
            await send({
                "type": "http.response.start",
                "status": 500,
                "headers": resp_headers,
            })
            await send({"type": "http.response.body", "body": body})


app = _AsgiErrorCatcher(app)
