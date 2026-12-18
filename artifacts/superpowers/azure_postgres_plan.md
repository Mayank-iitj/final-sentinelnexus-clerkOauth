# Remove MongoDB & Migrate to Azure Database for PostgreSQL — Plan

## 1. Brainstorm

### Goal
Remove MongoDB (`pymongo`, `mongomock`, `dnspython`, `mongo.py`, `repositories.py`) completely and migrate SentinelNexus to **Azure Database for PostgreSQL (Flexible Server)** using SQLAlchemy 2.0 + `psycopg2-binary` + Alembic, while preserving all recent features (GitHub repo import with `GIT_ASKPASS` private cloning, real-time SSE notifications, 6-pillar defense, Strix, PentAGI).

### Constraints
- **Azure PostgreSQL TLS:** Azure Flexible Server enforces SSL/TLS (`sslmode=require`) on `*.postgres.database.azure.com`. Connection URL normalization must automatically enforce `sslmode=require` for Azure hosts and convert `postgres://` to `postgresql+psycopg2://`.
- **Resilience:** Configure SQLAlchemy `pool_pre_ping=True`, `pool_recycle=1800`, and explicit `503` handling on `OperationalError` so transient network drops recover cleanly.
- **Real-Time SSE:** Replace MongoDB Change Streams in `realtime.py` with PostgreSQL `LISTEN/NOTIFY` + in-process SSE broadcast (with automatic fallback to in-process broadcast for SQLite in tests).
- **Zero Regression on Recent Work:** Preserve `a441c59` (GitHub repo import + `GIT_ASKPASS` private cloning) and `AppShell.tsx` / frontend compatibility.

### Risks & Mitigations
- **Schema mismatch vs Alembic:** Restore the exact SQLAlchemy ORM models from pre-MongoDB baseline (`53607a7`) and verify `alembic check` / `Base.metadata.create_all` so migrations and tests align.
- **Test isolation:** Use SQLite (`sqlite:///...`) in `pytest` via `conftest.py` so CI and local tests run fast without needing an external Postgres server, while unit-testing Azure PostgreSQL URL/SSL normalization explicitly.

### Acceptance Criteria
1. Zero references to `pymongo`, `mongomock`, or `MONGODB_URI` remain in runtime code.
2. `backend/requirements.txt` uses `sqlalchemy`, `alembic`, `psycopg2-binary` (no `pymongo`/`dnspython`/`mongomock`).
3. `GET /health` reports `"db_backend": "postgresql"` and `"db_mode": "azure_postgresql" | "postgresql" | "sqlite"`.
4. `GET /api/v1/security/db-status` reports PostgreSQL pool, SSL, and real-time listener status.
5. Full backend test suite (`cd backend; python -m pytest -q`) passes with 0 failures, including `test_github_import.py` and `test_azure_postgres_migration.py`.

---

## 2. Step-by-Step Implementation Plan

### Step 1: Dependencies, Config, and Azure PostgreSQL Engine
- **Files:** `backend/requirements.txt`, `backend/app/core/config.py`, `backend/app/db/database.py`, `render.yaml`, `.github/workflows/ci.yml`
- **Changes:**
  - Replace `pymongo`, `dnspython`, `mongomock` with `sqlalchemy>=2.0.30`, `alembic>=1.13.1`, `psycopg2-binary>=2.9.9`.
  - Update `config.py` to remove `MONGODB_URI`/`MONGODB_DB_NAME` and add `active_database_url` with `postgres://` -> `postgresql+psycopg2://` normalization and automatic `sslmode=require` for `*.postgres.database.azure.com`.
  - Update `database.py` with SQLAlchemy pooled engine (`pool_pre_ping=True`, `pool_recycle=1800`), `SessionLocal`, `get_db`, `get_db_handle`, and `db_health_status()`.
  - Update `render.yaml` and `.github/workflows/ci.yml` env vars to `DATABASE_URL`.

### Step 2: SQLAlchemy Models, Real-Time PostgreSQL Bus, and App Startup
- **Files:** `backend/app/models/*.py`, `backend/app/db/realtime.py`, `backend/app/main.py`, delete `backend/app/db/mongo.py` & `backend/app/db/repositories.py`
- **Changes:**
  - Restore SQLAlchemy ORM models (`user.py`, `project.py`, `scan.py`, `alert.py`, `report.py`, `payment.py`, `governance.py`, `threat_intel.py`, `audit.py`, etc.).
  - Update `realtime.py` to use PostgreSQL `LISTEN/NOTIFY` + in-process SSE bus (with SQLite/test fallback).
  - Update `main.py` lifespan, `/health`, and `OperationalError` 503 handler for SQLAlchemy/PostgreSQL.

### Step 3: Migrate Services & API Endpoints to SQLAlchemy
- **Files:** `backend/app/api/v1/deps.py`, `backend/app/services/*.py`, `backend/app/services/engines/*.py`, `backend/app/api/v1/endpoints/*.py`
- **Changes:**
  - Migrate all database queries/mutations in `deps.py`, services, and endpoints to SQLAlchemy `Session`.
  - Preserve GitHub repo import (`_get_clerk_github_token`, `_create_git_askpass_helper`, `trigger_project_webhook`, `_validate_git_clone_url`) in `projects.py` and all security/Strix/PentAGI endpoints.

### Step 4: Update Tests & Verify Full Suite
- **Files:** `backend/tests/conftest.py`, `backend/tests/test_github_import.py`, `backend/tests/test_pentagi_and_security.py`, `backend/tests/test_azure_postgres_migration.py` (replacing `test_mongodb_migration.py`)
- **Verification:**
  - `cd backend; python -m pytest -q`
  - `rg -n "pymongo|mongomock|MONGODB_URI" backend/` (verify clean removal)
