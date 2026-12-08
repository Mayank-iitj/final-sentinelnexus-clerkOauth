# Review Pass: Strix Core Engine Integration

## Findings by Severity

### Blocker
- None.

### Major
1. **Multi-worker Run State Visibility (`backend/app/services/strix_engine/run_store.py`)**:
   - In multi-worker Gunicorn deployments (`render.yaml` uses `--workers 4`), a run created on Worker A would not be in Worker B's `_runs` dict.
   - *Mitigation applied*: `StrixRunStore.get_run()` now falls back to loading `strix_runs/<run_id>/run_state.json` from disk when missing in memory. Note: live in-progress SSE streams (`subscribe`) still require sticky routing or single-worker/Redis pub/sub if scaled horizontally across multiple containers.
2. **SecurityMiddleware on Whitebox Source Payloads (`backend/app/middleware/security_middleware.py`)**:
   - When `SECURITY_SHADOW_MODE=False`, submitting raw `source_code` containing dangerous patterns (e.g. `eval(...)`, SQL strings, `<script>`) to `POST /api/v1/strix/runs` can score high in `SecurityMiddleware`. Consider adding `/api/v1/strix/runs` to `SECURITY_SKIP_PATHS` if users regularly submit large exploit-rich code snippets for whitebox SAST.

### Minor
1. Added `pyyaml>=6.0` and `jinja2>=3.1.0` explicitly to `backend/requirements.txt` so clean container builds always have playbook parsing dependencies.
2. Isolated `backend/tests/test_strix_api.py` from live LLM network calls using an `autouse` fixture.

### Nit
1. `frontend/tsconfig.json` omits `paths` for `@/*`, which causes standalone `npx tsc --noEmit` to report unresolved `@/` imports across pre-existing files; new Strix UI files use relative imports so both `tsc` and Next.js resolve them cleanly.
