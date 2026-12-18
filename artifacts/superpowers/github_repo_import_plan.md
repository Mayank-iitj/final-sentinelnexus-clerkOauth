# GitHub Repo Import — Brainstorm & Implementation Plan

## 1. Brainstorm

### Goal
Make the GitHub repository import feature fully operational end-to-end:
- Listing the signed-in user's GitHub repositories via Clerk OAuth.
- Creating a GitHub-backed project and automatically cloning & scanning it (including private repositories).
- Ensuring `git` is available in all backend Docker images.
- Surfacing accurate errors in the frontend instead of masking 5xx/503 errors as "GitHub not connected".

### Constraints
- **Secret safety:** Never pass the GitHub OAuth token in `git clone` URLs or log it. `Scan.target` must always store the clean `https://github.com/owner/repo` URL.
- **Security hardening:** Preserve `_validate_git_clone_url` SSRF and argument-injection protections (`protocol.ext.allow=never`, `protocol.file.allow=never`).
- **External environment note:** Live Render deployment also requires `MONGODB_URI`, `ENV=production`, `CLERK_SECRET_KEY`, and `CLERK_JWKS_URL` to be configured in the Render Dashboard (cannot be set in git).

### Risks & Mitigations
- **Token exposure in `git` subprocess:** Use a short-lived `GIT_ASKPASS` helper script + `GIT_TERMINAL_PROMPT=0` reading from an environment variable (`SENTINEL_GIT_TOKEN`) so the token never appears in `ps` args or `.git/config`. Clean up the temporary helper in `finally`.
- **Clerk OAuth status codes:** Clerk may return 400, 404, or 422 when GitHub is not connected or needs re-auth; map those to `400 "GitHub account not connected"` while keeping 5xx for real server/network failures.
- **Frontend error masking:** Only show the "Connect GitHub" banner on 400/not-connected responses; show an explicit error banner for 503/500/network errors while keeping manual URL input usable.

### Acceptance Criteria
1. `git` is installed in `Dockerfile`, `backend/Dockerfile`, and `docker/Dockerfile.backend`.
2. `list_github_repos` and `_get_clerk_github_token` handle Clerk OAuth tokens cleanly.
3. `process_github_webhook` clones both public and private GitHub repos using `GIT_ASKPASS` when a Clerk GitHub token is available, persists scan findings, and never leaks the token.
4. `frontend/src/lib/api.ts` adds `triggerProjectWebhook(projectId)` and `frontend/src/app/projects/page.tsx` calls it automatically on GitHub import and displays accurate error states.
5. Backend pytest tests and frontend typecheck/build pass.

---

## 2. Step-by-Step Implementation Plan

### Step 1: Install `git` in Backend Dockerfiles
- **Files:**
  - `Dockerfile`
  - `backend/Dockerfile`
  - `docker/Dockerfile.backend` (runtime stage)
- **Changes:** Add `git` (and `ca-certificates` if needed) to `apt-get install` in the runtime image stages so `subprocess.run(["git", ...])` works in Render and Docker deployments.

### Step 2: Upgrade Backend GitHub OAuth & Clone/Scan Pipeline
- **File:** `backend/app/api/v1/endpoints/projects.py`
- **Changes:**
  - Extract a shared helper `_get_clerk_github_token(user) -> Optional[str]` (or `raise_on_missing: bool`) that fetches `https://api.clerk.com/v1/users/{clerk_id}/oauth_access_tokens/oauth_github` using `settings.CLERK_SECRET_KEY` and handles 400/404/422 cleanly.
  - Reuse `_get_clerk_github_token` in `list_github_repos`.
  - Update `trigger_project_webhook` to resolve the user's GitHub OAuth token (if Clerk-authenticated; non-fatal if absent so public repos still clone) and pass it to `process_github_webhook`.
  - Update `process_github_webhook` to accept `github_token: Optional[str] = None`. When present, create a temporary `GIT_ASKPASS` script (mode `0700`) returning `x-access-token` / `$SENTINEL_GIT_TOKEN` with `GIT_TERMINAL_PROMPT=0` in `env`, run `git clone --depth 1 -- <safe_url> <tmpdir>`, and delete the helper script in `finally`. Sanitize any exception logs so tokens cannot appear.

### Step 3: Wire Frontend GitHub Import & Error Handling
- **Files:**
  - `frontend/src/lib/api.ts`
  - `frontend/src/app/projects/page.tsx`
- **Changes:**
  - Add `triggerProjectWebhook(projectId: string)` in `frontend/src/lib/api.ts` calling `POST /projects/${projectId}/webhook`.
  - Update `frontend/src/app/projects/page.tsx`:
    - Add `reposError` state so 503/500/network errors from `listGithubRepos()` display a clear diagnostic error instead of falsely saying "GitHub is not connected".
    - In `submit()`, when `activeTab === "github"`, call `await triggerProjectWebhook(proj.project_id)` after `createProject(...)` (with graceful warning if background trigger returns an error after project creation, or surfacing error clearly).

### Step 4: Add Automated Tests & Verify
- **File:** `backend/tests/test_github_import.py`
- **Tests:**
  - `list_github_repos` returns mapped repos when Clerk + GitHub respond 200.
  - `list_github_repos` returns 400 `"GitHub account not connected"` on Clerk 404/empty.
  - `trigger_project_webhook` queues `process_github_webhook` for a GitHub project and rejects non-GitHub projects with 400.
  - `process_github_webhook` clones using `GIT_ASKPASS` when `github_token` is provided, runs `CodeSecurityScanner`, and persists `Scan` with `target == safe_url` (no token in `target`).
- **Verification Commands:**
  - `cd backend && pytest tests/test_github_import.py tests/test_mongodb_migration.py tests/test_pentagi_and_security.py -q`
  - `cd frontend && npx tsc --noEmit`
