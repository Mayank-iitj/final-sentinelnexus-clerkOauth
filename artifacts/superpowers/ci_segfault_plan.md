# Implementation Plan: Permanent Fix for CI Pytest Shutdown Segfault & Async/Redis Warnings

## Step 1: Loop-Scoped Rate Limiter & Safe SSE Redis Pub/Sub (`rate_limit.py`, `sse_redis.py`)
- Update `backend/app/core/rate_limit.py`:
  - Track `_limiter_loop: Optional[asyncio.AbstractEventLoop]` when `mark_limiter_ready(loop)` is called; expose `get_limiter_loop()` and `reset_limiter_ready()`.
  - In `safe_rate_limiter`, delegate to `FastAPILimiter` only when `_limiter_ready` AND the current running loop matches `_limiter_loop`, falling back cleanly to the bounded in-memory sliding-window limiter in isolated test loops.
- Update `backend/app/core/sse_redis.py`:
  - In `_redis_enabled()`, verify `is_limiter_ready()`, a live non-closed running event loop, and `loop is get_limiter_loop()`. Add an explicit `is_sse_redis_enabled_for_current_loop()` helper so stores avoid creating coroutines when Redis SSE is inactive for that loop.
  - Handle `asyncio.CancelledError` cleanly in `publish_sse_event()` and guarantee bounded `aclose()` cleanup without raising un-awaited connection warnings.

## Step 2: Background Task Tracking, Completion Cleanup & Drain (`run_store.py`, `flow_store.py`)
- Update `backend/app/services/strix_engine/run_store.py` (`StrixRunStore`) and `backend/app/services/pentagi_engine/flow_store.py` (`PentagiFlowStore`):
  - Track background tasks in `self._bg_tasks: set[asyncio.Task[Any]]` and attach done callbacks to discard finished tasks from `_bg_tasks` and `_tasks` immediately on completion.
  - Only call `loop.create_task(publish_sse_event(...))` when `is_sse_redis_enabled_for_current_loop()` is `True`.
  - Provide `async def aclose(timeout: float = 2.0)` to await/cancel in-flight background tasks cleanly.

## Step 3: Deterministic Shutdown Cleanup (`main.py`, `alembic/env.py`, `conftest.py`, `tests/api/v1/test_security.py`)
- Update `backend/app/main.py` `_lifespan`:
  - Pass `asyncio.get_running_loop()` to `mark_limiter_ready(...)`.
  - On shutdown: drain Strix & PentAGI stores, close/clear `FastAPILimiter.redis` and call `reset_limiter_ready()`, close `app.state.redis`, and call `engine.dispose()`.
- Update `backend/alembic/env.py` `run_migrations_online()`: call `connectable.dispose()` inside a `try/finally`.
- Update `backend/tests/api/v1/test_security.py`: use `with TestClient(app) as c: yield c`.
- Update `backend/tests/conftest.py`: add `pytest_sessionfinish` disposing `engine.dispose()`, resetting rate limiter state, and invoking `gc.collect()` prior to interpreter finalization.

## Step 4: Fix Next.js API Proxy Content Decoding & Sanitize Backend DB Outage Errors (`frontend/src/app/api/v1/[...path]/route.ts`, `backend/app/main.py`)
- Update `frontend/src/app/api/v1/[...path]/route.ts`:
  - Exclude `accept-encoding` from forwarded request headers (set `accept-encoding: identity`) so upstream responds cleanly.
  - Exclude `content-encoding`, `content-length`, and `transfer-encoding` when copying `upstream.headers` onto `responseHeaders`, because Node `fetch()` yields an already-decompressed `ReadableStream` (eliminating `net::ERR_CONTENT_DECODING_FAILED` permanently).
  - Properly preserve multiple `set-cookie` headers via `upstream.headers.getSetCookie?.()`.
- Update `backend/app/main.py`:
  - Add a dedicated `OperationalError` (`sqlalchemy.exc.OperationalError`) exception handler returning HTTP `503` with a clean sanitized JSON payload (`{"detail": "Database service temporarily unavailable", "status_code": 503}`) and logging full exception server-side so DB connection/tenant errors never trigger unhandled 500s or leak host/tenant strings.

## Step 5: Pytest Config, CI Faulthandler & Regression Tests (`pytest.ini`, `.github/workflows/ci.yml`, `test_pentagi_and_security.py`)
- Update `backend/pytest.ini`: add `asyncio_default_fixture_loop_scope = function`.
- Update `.github/workflows/ci.yml`: set `PYTHONFAULTHANDLER: "1"` and execute `python -X faulthandler -m pytest -q`.
- Add unit/regression tests in `backend/tests/test_pentagi_and_security.py` proving:
  - `_limiter_ready` initialized on loop A does NOT leak `publish_sse_event` coroutine creation or foreign-loop `FastAPILimiter` calls onto loop B (`pytest-asyncio` isolation).
  - `reset_limiter_ready()` cleanly resets state.
  - `StrixRunStore.aclose()` and `PentagiFlowStore.aclose()` drain and clear background tasks with zero pending warnings.

## Verification Steps
1. `cd backend; python -X faulthandler -W default -m pytest -q` (0 failures, 0 `PytestDeprecationWarning` / `PytestUnraisableExceptionWarning` / `RuntimeWarning`).
2. `cd frontend; npm run build` (confirm updated `[...path]/route.ts` compiles cleanly).
3. Stage, commit, and push to `origin/main` once approved and executed.

