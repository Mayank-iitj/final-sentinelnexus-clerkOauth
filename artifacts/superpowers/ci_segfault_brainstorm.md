# Brainstorm: Linux CI Pytest Warnings & Shutdown Segfault (Exit Code 139)

## Observed Failure Signature (GitHub Actions Ubuntu / Python 3.11.18)
All 160 tests pass in `2.21s`, accompanied by 3 warnings, followed immediately at interpreter exit by a segmentation fault:
1. `PytestDeprecationWarning: The configuration option "asyncio_default_fixture_loop_scope" is unset.` (`pytest-asyncio==0.24.0`).
2. `PytestUnraisableExceptionWarning: Exception ignored in: <coroutine object publish_sse_event ...> RuntimeError: coroutine ignored GeneratorExit` during `TestScoringEngine::test_medium_hit_warns`.
3. `RuntimeWarning: coroutine 'AbstractConnection.disconnect' was never awaited` (`redis.asyncio`) during `TestRateLimiter::test_record_attack_bans_on_threshold`.
4. `Segmentation fault (core dumped) pytest -q` -> `Error: Process completed with exit code 139`.

## Root Cause Analysis
Why this reproduces on GitHub Actions Ubuntu (`redis:7-alpine` + `postgres:15-alpine`) and NOT locally on Windows (no Redis, SQLite `:memory:`):
1. **Unscoped Global `_limiter_ready` Flag & Unmanaged `publish_sse_event` Tasks (`rate_limit.py`, `sse_redis.py`, `run_store.py`, `flow_store.py`):**
   - `TestClient(app)` runs `_lifespan`, connects to live CI Redis, calls `await FastAPILimiter.init(redis)` and `mark_limiter_ready()` (`_limiter_ready = True` process-globally).
   - Subsequent `@pytest.mark.asyncio` tests (`test_strix_orchestrator.py`, `test_pentagi_and_security.py`) run in ephemeral function-scoped event loops. Because `_limiter_ready` stayed `True`, `publish_event()` calls `loop.create_task(publish_sse_event(...))`, opening brand-new `redis.asyncio` TCP connection pools on ephemeral loops with **zero task tracking**, **zero loop-ownership check**, and **zero `CancelledError` / drain cleanup** before loop closure.
   - When those ephemeral loops close, in-flight `publish_sse_event` coroutines and `redis.asyncio` `AbstractConnection` objects are torn down mid-execution (`GeneratorExit`, un-awaited `disconnect()`), and surviving references inside `_STORE._tasks` / `_FLOW_STORE._tasks` / epoll transports get destroyed during `Py_FinalizeEx()`.
2. **Missing Resource Teardown Before `Py_FinalizeEx()` (`main.py`, `alembic/env.py`, `conftest.py`, `tests/api/v1/test_security.py`):**
   - `_lifespan` shutdown closes `app.state.redis` ONLY, without resetting `_limiter_ready`, closing `FastAPILimiter.redis`, draining background SSE/run tasks, or calling `engine.dispose()` on SQLAlchemy's `psycopg2-binary` (`libpq` + OpenSSL) connection pool.
   - On Linux Python 3.11, leaving pooled `libpq` `PGconn*` C handles and dead-loop `asyncio`/socket objects to be collected during CPython `Py_FinalizeEx()` teardown causes exit-139 segfaults.
   - `tests/api/v1/test_security.py` creates `TestClient(app)` without a `with` context manager.

## Constraints & Risks
- Must preserve live Redis Pub/Sub SSE fanout across real Uvicorn/Gunicorn production workers (`running_loop is _limiter_loop`).
- Must avoid blocking FastAPI startup/shutdown if Redis/DB is unavailable or slow.
- We cannot run Ubuntu/Postgres/Redis locally inside this Windows workspace, so adding `PYTHONFAULTHANDLER=1` / `-X faulthandler` in `.github/workflows/ci.yml` guarantees immediate C/Python traceback visibility if any Linux native module issue ever recurs.

## Acceptance Criteria
1. `cd backend; python -X faulthandler -W default -m pytest -q` passes 160+ tests with exit code 0 and zero `publish_sse_event` / `AbstractConnection` / `asyncio_default_fixture_loop_scope` warnings locally (plus verified under simulated `mark_limiter_ready` loop-isolation unit tests).
2. Clean lifecycle teardown verified via dedicated regression tests (loop isolation, task draining, shutdown reset, `engine.dispose()`).
3. Frontend `/api/v1/[...path]` proxy never returns mismatched `Content-Encoding` / `Content-Length` headers (`net::ERR_CONTENT_DECODING_FAILED` eliminated).
4. Live `OperationalError` / DB outage returns a clean `503` JSON response without exposing raw database host/tenant credentials even if `ENV` is left as `development` on Render.
5. Clean commit + push to `origin/main` triggers GitHub Actions CI cleanly with faulthandler enabled and Vercel/Render deploys updated proxy/backend cleanly.

## Additional Root Causes Found in Deployed Browser Console
1. **`net::ERR_CONTENT_DECODING_FAILED` (`frontend/src/app/api/v1/[...path]/route.ts`):**
   - Live probe of `https://final-sentinelnexus-clerkoauth.onrender.com/api/v1/defense/overview` confirms Render/Cloudflare responds with `content-encoding: br` and `content-length: 414`.
   - Next.js proxy forwarded the browser's `Accept-Encoding`, Node `fetch()` automatically decompressed the Brotli body into plain JSON bytes, and the proxy copied `Content-Encoding: br` and `Content-Length` onto the decompressed `Response` — causing Chrome to fail decoding every compressed response.
2. **Backend `500` on `dashboard/stats`, `notifications/count`, `projects`, `projects/github/repos`:**
   - Live probe of `/health` and `/api/v1/dashboard/stats` shows Render's configured `DATABASE_URL` (`postgres.pqdvrprmtjgsmgoacixc` at `aws-0-ap-northeast-1.pooler.supabase.com:5432`) returns `FATAL: (ENOTFOUND) tenant/user ... not found` (paused or deleted Supabase project), and Render also has `ENV=development` (so `main.py` exposed raw `OperationalError` details on 500).
   - Adding a clean `sqlalchemy.exc.OperationalError` handler returning sanitized `503 Service Unavailable` protects credentials while Render's `DATABASE_URL` / `REDIS_URL` / `ENV=production` dashboard vars are updated by the user.
3. **`balanced-calf-92.clerk... 403` & `chrome-extension://fdjamak...`:**
   - `kwift.CHROME.js` is Dashlane's local Chrome extension (external to SentinelNexus).
   - `403` from `balanced-calf-92.clerk.accounts.dev` comes from Clerk's dev FAPI server when using a mismatched/stale/dev Clerk publishable key or session cookie against the deployed domain.
