# Implementation Plan: Full Real-Time & Always-Up MongoDB Migration

## Step 1: Core MongoDB Manager, Config, Watchdog & Realtime Bus (`requirements.txt`, `config.py`, `app/db/*`)
- Update `backend/requirements.txt`: add `pymongo[srv]==4.10.1`, `dnspython>=2.6.1`, `mongomock==4.3.0`; remove `SQLAlchemy`, `psycopg2-binary`, `alembic`.
- Update `backend/app/core/config.py`: add `MONGODB_URI: str = ""` and `MONGODB_DB_NAME: str = "sentinel_nexus"`; make `DATABASE_URL` optional; add `active_mongo_uri` property; update `validate_settings()` for production MongoDB URI validation.
- Build `backend/app/db/mongo.py`: `MongoConnectionManager` (`MongoClient` with `retryWrites`, `retryReads`, `heartbeatFrequencyMS=5000`, `maxPoolSize=50`, `minPoolSize=5`, keepalive ping watchdog thread with auto-reconnect, `ensure_indexes()`, live status telemetry, test-only `mongomock` fallback when `mongod` unavailable).
- Build `backend/app/db/realtime.py`: `RealtimeMongoBus` (in-process + Redis Pub/Sub SSE broadcast + optional replica-set Change Stream listener with resume tokens and clean shutdown).
- Rewrite `backend/app/db/database.py` to export `get_db()`, `get_db_handle()`, and lifecycle helpers (`mongo_manager`).
- **Verification:** `python -c "from app.db.database import get_db_handle; from app.db.mongo import mongo_manager; ..."` smoke check + index creation test.

## Step 2: Pydantic MongoDB Document Models & Collection Repositories (`backend/app/models/*.py`, `backend/app/db/repositories.py`)
- Convert `user.py`, `project.py`, `scan.py`, `alert.py`, `report.py`, `payment.py`, `governance.py`, `threat.py` from SQLAlchemy ORM tables to Pydantic `BaseModel` Document classes preserving all attributes, defaults, and `to_mongo()` / `from_mongo()` serialization helpers (UTC timezone normalization, `_id` exclusion/mapping to string `id`).
- Add `backend/app/db/repositories.py` providing shared DRY helpers (`insert_doc`, `find_one_doc`, `find_many_docs`, `count_docs`, `update_one_doc`, `update_many_docs`, `delete_one_doc`, `delete_many_docs`, `model_to_mongo`) so all endpoints/services use uniform typed queries without duplicated PyMongo boilerplate.
- **Verification:** Import & round-trip serialization verification across all 13 model classes.

## Step 3: Migrate Auth, Users, Core Scans, Projects, Dashboard & Reports (`deps.py`, `auth.py`, `users.py`, `user_service.py`, `oauth.py`, `demo_seeder.py`, `dashboard.py`, `projects.py`, `scans.py`, `reports.py`, `notification_service.py`, `notifications.py`)
- Migrate `deps.py`, `auth.py`, `users.py`, `user_service.py`, `oauth.py`, `demo_seeder.py` to MongoDB queries & unique error handling (`DuplicateKeyError`).
- Migrate `dashboard.py`, `projects.py`, `scans.py`, `reports.py` (including background `_bg_generate`, `process_github_webhook`, `process_local_upload`), `notification_service.py`, and `notifications.py` — wiring `create_alerts_from_scan` & `notifications.py` to publish real-time events + adding `GET /api/v1/notifications/stream` SSE.
- **Verification:** Run relevant tests (`test_health.py`, `test_strix_api.py`, `test_pentagi_and_security.py`) and verify scan -> alert -> report -> dashboard round trip.

## Step 4: Migrate Payments, Governance, Threat Intel, Trust/Digital Twin & Lifespan (`payments.py`, `governance.py`, `threat_intel.py`, `trust.py`, `trust_score.py`, `digital_twin.py`, `darkweb_scanner.py`, `security.py`, `main.py`)
- Migrate `payments.py` (atomic pending-to-success replay protection via `find_one_and_update`!), `governance.py`, `threat_intel.py`, `trust.py`, `trust_score.py`, `digital_twin.py`, and `darkweb_scanner.py`.
- Update `main.py` `_lifespan` (MongoDB connect, index bootstrap, keepalive watchdog start/stop, Change Stream start/stop), `/health` (Mongo ping + latency + backend metadata), `PyMongoError` 503 handler, and add `GET /api/v1/security/db-status`.
- Optionally wire `AppShell.tsx` notification counter cleanly to `/api/v1/notifications/stream` with graceful polling fallback.
- **Verification:** Verify `/health`, `security.py`, and zero remaining `sqlalchemy` imports (`rg -n "sqlalchemy|psycopg2|alembic" backend/app`).

## Step 5: CI, Deployment Config, Comprehensive MongoDB Tests & Full Verification (`.github/workflows/ci.yml`, `render.yaml`, `backend/tests/conftest.py`, `backend/tests/test_mongodb_migration.py`, `backend/tests/test_pentagi_and_security.py`)
- Update `.github/workflows/ci.yml` (`mongo:7` + `redis:7-alpine` services, `MONGODB_URI`, remove `alembic upgrade head`) and `render.yaml` (`MONGODB_URI`, `MONGODB_DB_NAME`, remove Postgres & `alembic` build step).
- Update `backend/tests/conftest.py`, update `test_db_operational_error_returns_sanitized_503` for `PyMongoError`, and create `backend/tests/test_mongodb_migration.py` covering full E2E flows, duplicate/OAuth partial index behavior, payment replay protection, watchdog reconnect health, and real-time SSE alert streaming.
- Run `cd backend; python -X faulthandler -W default -m pytest -q` and `cd frontend; npm run lint && npm run build`.
- Persist execution/review/finish artifacts under `artifacts/superpowers/`, commit cleanly, and push to `origin/main` (noting `MONGODB_URI` setup for Render/local `.env`).
