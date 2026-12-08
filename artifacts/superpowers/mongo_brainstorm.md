# Brainstorm: Real-Time, Always-Up MongoDB Database Migration

## Goal
Migrate SentinelNexus's entire persistence layer from PostgreSQL/SQLAlchemy/Alembic (`psycopg2-binary`, Supabase) to **MongoDB** (`pymongo[srv]` + `dnspython`), ensuring **always-up pooled connectivity with self-healing keepalive watchdog** and **real-time event delivery** (Change Streams + Redis/in-process SSE notifications).

## Current State Inventory
- **8 SQLAlchemy model modules (13 collections):** `users`, `projects`, `scans`, `alerts`, `reports`, `payments`, `ai_assets`, `runtime_policies`, `audit_trails`, `vendors`, `threat_predictions`, `dark_web_mentions`, `deepfake_events`. All use string UUID `id` keys and zero complex multi-table SQL joins.
- **Endpoints & Services (~19 files):** `deps.py`, `auth.py`, `users.py`, `dashboard.py`, `notifications.py`, `projects.py`, `scans.py`, `reports.py`, `payments.py`, `governance.py`, `threat_intel.py`, `trust.py`, `demo_seeder.py`, `notification_service.py`, `oauth.py`, `user_service.py`, `trust_score.py`, `digital_twin.py`, `darkweb_scanner.py`.
- **Deployment & CI:** `main.py` runs `alembic upgrade head` and Postgres SQL schema patches on startup; `render.yaml` attaches Postgres `sentinelnexus-db`; `.github/workflows/ci.yml` runs `postgres:15-alpine`.

## Architecture Decisions & Constraints
1. **Driver & Pooling (`pymongo[srv]`):**
   - Native `MongoClient` with `maxPoolSize=50`, `minPoolSize=5`, `heartbeatFrequencyMS=5000`, `serverSelectionTimeoutMS=5000`, `connectTimeoutMS=5000`, `socketTimeoutMS=15000`, `retryWrites=True`, `retryReads=True` supporting MongoDB Atlas `mongodb+srv://` URIs cleanly via `MONGODB_URI` (`MONGODB_DB_NAME` default `sentinel_nexus`; backwards-compatible fallback if `DATABASE_URL` starts with `mongodb`).
2. **Always-Up Resilience (`MongoConnectionManager` Watchdog):**
   - Background daemon thread (cleanly stoppable via `threading.Event` during lifespan shutdown) runs `admin.command("ping")` every 15s, exposes live latency/reconnect telemetry (`/health`, `/api/v1/security/db-status`), automatically rebuilds the client on topology drops, and re-runs `ensure_indexes(db)`.
   - Zero silent mock fallback in live server mode (`production`/`development`): transient outages raise `PyMongoError` and return sanitized `503`. When running offline unit tests (`TESTING=1` / `pytest` without local `mongod`), `mongomock` provides deterministic MongoDB isolation, while CI tests against real `mongo:7`.
3. **MongoDB Index Parity & Null Semantics:**
   - Partial unique index on `users (oauth_provider, oauth_provider_id)` where both are strings (`{"$type": "string"}`) prevents false duplicate-key errors for users with `oauth_provider=None`.
   - Unique indexes on `users.email`, `users.username`, `payments.transaction_id`, and `id` across all 13 collections, plus compound query indexes for `(user_id, created_at)` and `(owner_id, is_archived)`.
4. **Real-Time Push Layer (`RealtimeMongoBus`):**
   - Hybrid design: instant in-process + Redis Pub/Sub dispatch on DB writes paired with an optional MongoDB Change Stream watcher (`db.watch(full_document="updateLookup")`) when running against a MongoDB Atlas replica set (`setName` present), auto-resuming via `resume_after` tokens and degrading cleanly without errors on standalone `mongod` / tests.
   - Exposes `GET /api/v1/notifications/stream` SSE and connects cleanly to `AppShell.tsx` unread alerts badge.
5. **External Secret Requirement:**
   - The user must set a live MongoDB Atlas `MONGODB_URI` in Render Dashboard environment variables and `.env` (never commit database credentials in Git).

## Acceptance Criteria
1. Zero `sqlalchemy`, `psycopg2`, or `alembic` runtime imports in `backend/app/`.
2. All existing tests + new `test_mongodb_migration.py` (CRUD, OAuth partial-unique index, dashboard/projects/scans/alerts/reports/payments/trust/governance/threats, watchdog health & reconnect, real-time SSE events, `PyMongoError` 503 handler) pass with 0 warnings and exit code 0.
3. `.github/workflows/ci.yml` uses `mongo:7` + `redis:7-alpine`, `render.yaml` configures `MONGODB_URI` cleanly, and `frontend` `npm run lint` + `npm run build` pass.
