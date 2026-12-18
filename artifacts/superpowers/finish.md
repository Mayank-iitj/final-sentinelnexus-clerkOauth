# Finish Summary — Remove MongoDB & Migrate to Azure Database for PostgreSQL

## Summary of Changes
1. **Dependencies, Config & Engine:**
   - `backend/requirements.txt`: Replaced `pymongo`, `dnspython`, and `mongomock` with `sqlalchemy>=2.0.30`, `alembic>=1.13.1`, and `psycopg2-binary>=2.9.9`.
   - `backend/app/core/config.py`: Removed `MONGODB_URI` / `MONGODB_DB_NAME` / `active_mongo_uri`; added `normalize_database_url` and `active_database_url` normalizing `postgres://` → `postgresql+psycopg2://` and automatically enforcing `sslmode=require` for `*.postgres.database.azure.com`.
   - `backend/app/db/database.py`: Built resilient SQLAlchemy engine (`pool_pre_ping=True`, `pool_size=10`, `max_overflow=20`, `pool_recycle=1800`, `StaticPool` for `:memory:` SQLite in tests) + `ping_db()` + `db_health_status()`.
   - `render.yaml` & `.github/workflows/ci.yml`: Replaced MongoDB env/service with PostgreSQL (`DATABASE_URL` / `postgres:16-alpine`).
2. **Models, Real-Time Bus & App Startup:**
   - Restored SQLAlchemy ORM models under `backend/app/models/` and updated `Scan.compliance_frameworks` to `JSON().with_variant(JSONB(), "postgresql")`.
   - Removed `backend/app/db/mongo.py` and `backend/app/db/repositories.py`.
   - Replaced MongoDB Change Streams in `backend/app/db/realtime.py` with `RealtimePostgresBus` (PostgreSQL `LISTEN/NOTIFY` + in-process SSE broadcast + SQLite fallback).
   - Updated `backend/app/main.py` lifespan, `/health` (`db_backend`, `db_mode`, `db_ssl`, `db_latency_ms`), and `OperationalError` 503 handler.
3. **Services & Endpoints (with GitHub Import Preserved):**
   - Migrated `deps.py`, services (`user_service.py`, `oauth.py`, `notification_service.py`, `demo_seeder.py`, `engines/*`, `scanners/darkweb_scanner.py`), and all `api/v1/endpoints/*` to SQLAlchemy `Session`.
   - Preserved `_get_clerk_github_token`, `_create_git_askpass_helper` private repo cloning, and `github_webhook` in `backend/app/api/v1/endpoints/projects.py`.
4. **Tests:**
   - Updated `conftest.py`, `test_pentagi_and_security.py`, and `test_github_import.py`; replaced `test_mongodb_migration.py` with `test_azure_postgres_migration.py`.

## Verification Results
- `cd backend; python -m pytest -q` → **170 passed in 15.88s**.
- `rg -n "pymongo|mongomock|MONGODB_URI" backend/` → **0 matches**.

## Review Pass
- **Blocker:** None.
- **Major:** None.
- **Minor:** None.
- **Nit:** On Render, replace `MONGODB_URI` / `MONGODB_DB_NAME` in your Render Environment with `DATABASE_URL` pointing to your Azure Database for PostgreSQL Flexible Server (`postgresql://USER:PASS@SERVER.postgres.database.azure.com:5432/sentinel_nexus?sslmode=require`), and allow Azure services / Render in Azure PostgreSQL Networking firewall rules.
