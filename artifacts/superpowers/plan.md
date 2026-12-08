# Implementation Plan: Strix Core Engine, Algorithms & Frameworks Integration

## Goal
Integrate Strix's autonomous multi-agent pentesting engine, algorithms (threat modeling, coverage/gap auditing, counterevidence verification, semantic deduplication, context compaction, SARIF 2.1.0 + STRIDE export), and full security framework/vulnerability knowledge base into SentinelNexus (`backend/` and `frontend/`).

## Assumptions
- SentinelNexus backend deploys on Python/FastAPI without privileged Docker-in-Docker, so active probing uses async `httpx` + pure-Python analysis (with optional hooks for external CLI tools if present).
- `LLMService` (OpenAI-compatible client configured via `OPENROUTER_API_KEY`) is the LLM backbone, with deterministic fallbacks when offline or unconfigured.
- Existing endpoints (`/api/v1/scans`, `/api/v1/ai-agents/red-team/launch`, `/api/v1/ai-agents/blue-team/remediate`) must remain backward-compatible.

## Plan

### Step 1: Bundle Strix Playbooks, Frameworks & Knowledge Registry
- **Files**:
  - `backend/app/services/strix_engine/__init__.py`
  - `backend/app/services/strix_engine/knowledge/` (copied/adapted structured playbooks from `strix/skills/`: vulnerabilities, frameworks, protocols, cloud, technologies, analysis, scan_modes, custom, reconnaissance)
  - `backend/app/services/strix_engine/skills_registry.py`
- **Change**: Port Strix's markdown playbooks and implement `SkillRegistry` with category indexing, scan-mode presets (`quick`, `standard`, `deep`, `diff`), stack auto-detection, and turn-limit metadata.
- **Verify**: `python -c "from app.services.strix_engine.skills_registry import SkillRegistry; r = SkillRegistry(); assert len(r.list_skills()) >= 60"` (run from `backend/`).

### Step 2: Port Core Strix Algorithms — Threat Model, Coverage Auditor, Semantic Dedupe & SARIF 2.1.0 + STRIDE
- **Files**:
  - `backend/app/services/strix_engine/threat_model.py`
  - `backend/app/services/strix_engine/coverage.py`
  - `backend/app/services/strix_engine/semantic_dedupe.py`
  - `backend/app/services/strix_engine/sarif.py`
- **Change**:
  - Implement `ThreatModelStore` with Strix's target-identity normalization (git remotes, URLs, host:port) and required sections (`overview`, `trust_boundaries`, `attack_surface`, `severity_calibration`) + amendments.
  - Implement `CoverageLedger` & `build_coverage_report` distinguishing `agent_reported` vs `machine_observed` provenance and detecting `gaps` via `_SKILL_PHRASINGS`.
  - Implement `SemanticDeduplicator` using Strix's root-cause/endpoint/CVE judge prompt via `LLMService` with deterministic fingerprint fallback (`app.services.dedup`).
  - Implement `build_sarif_log` (OASIS SARIF 2.1.0) with canonical `CWE-NNN` rules, CVSS `security-severity`, `_CWE_TO_STRIDE` rule tags, `fixes`, `logicalLocations`, `partialFingerprints`, and coverage results.
- **Verify**: `pytest backend/tests/test_strix_algorithms.py`

### Step 3: Implement URL Safety, Async Recon Toolkit, Counterevidence Verifier & Context Compaction
- **Files**:
  - `backend/app/services/strix_engine/url_safety.py`
  - `backend/app/services/strix_engine/recon_tools.py`
  - `backend/app/services/strix_engine/compaction.py`
  - `backend/app/services/strix_engine/verifier.py`
- **Change**:
  - Implement SSRF/private-CIDR URL safety validation for outbound active scans (with configurable override for local dev testing).
  - Implement pure-Python async HTTP spidering, tech/WAF/framework fingerprinting, OpenAPI/GraphQL discovery, JWT/header/CORS/cookie checks, S3/secret checks, and active vulnerability probing (SQLi, XSS, SSRF, Path Traversal, Open Redirect, IDOR/BFLA, SSTI, Command Injection) with non-destructive PoCs.
  - Implement token-budget context compaction (`compaction.py`) and `CounterevidenceVerifier` (`verifier.py`) performing false-positive elimination, CVSS v3.1 vector scoring (`app.services.cvss`), and `fix_before` / `fix_after` remediation patch synthesis.
- **Verify**: `pytest backend/tests/test_strix_tools.py`

### Step 4: Build Multi-Agent Graph Coordinator & Autonomous Execution Engine
- **Files**:
  - `backend/app/services/strix_engine/coordinator.py`
  - `backend/app/services/strix_engine/orchestrator.py`
  - `backend/app/services/strix_engine/run_store.py`
- **Change**:
  - Implement `AgentCoordinator` (agent tree, statuses `running`/`waiting`/`completed`/`stopped`/`failed`/`budget_paused`, parent-child completion reports, shared notes & test object registry, turn/time budgets, pause/resume/stop).
  - Implement `StrixOrchestrator` running the multi-phase autonomous pipeline:
    1. Recon & Tech Fingerprinting -> Stack Skill Selection
    2. Shared Threat Model Derivation
    3. Parallel Specialized Worker Agents (Auth/Access, Injection/Exploit, API/Logic, SAST/Dependency/Secrets)
    4. Counterevidence & PoC Verification + Semantic Deduplication
    5. Blue-Team Auto-Fix Patching + Coverage/Gap Audit + SARIF 2.1.0 / Markdown / JSON Artifact Persistence (`run_store.py`).
- **Verify**: `pytest backend/tests/test_strix_orchestrator.py`

### Step 5: Wire Backend FastAPI Endpoints & Upgrade Existing Agents
- **Files**:
  - `backend/app/api/v1/endpoints/strix.py`
  - `backend/app/api/v1/api.py`
  - `backend/app/api/v1/endpoints/ai_agents.py`
  - `backend/app/api/v1/endpoints/reports.py`
  - `backend/app/services/scanners/red_team_agent.py`
  - `backend/app/services/scanners/blue_team_agent.py`
- **Change**:
  - Add `/api/v1/strix` router:
    - `POST /api/v1/strix/runs` (launch autonomous multi-agent pentest with target, source snippet/repo optional, scan_mode, frameworks/skills)
    - `GET /api/v1/strix/runs` & `GET /api/v1/strix/runs/{run_id}` (live state: agent graph, threat model, coverage ledger, findings, patches, execution log)
    - `POST /api/v1/strix/runs/{run_id}/control` (`pause`, `resume`, `stop`)
    - `GET /api/v1/strix/runs/{run_id}/sarif` & `/report` (SARIF 2.1.0 JSON + Markdown export)
    - `GET /api/v1/strix/skills` (list bundled Strix frameworks, vulnerability classes, and scan modes)
  - Upgrade `AutonomousBlueTeamAgent` to use `LLMService` + `verifier` for real context-aware code & IaC patches (falling back to templates when LLM is unavailable), and enhance `AutonomousRedTeamAgent` with URL safety, tech fingerprinting, and CVSS/counterevidence verification while preserving existing response keys.
  - Add SARIF export support to `reports.py` for existing `Scan` records.
- **Verify**: `pytest backend/tests/test_strix_api.py` and full `pytest` run in `backend/`.

### Step 6: Build Strix Autonomous Pentest Console in Frontend
- **Files**:
  - `frontend/src/lib/api.ts`
  - `frontend/src/app/cyberpentest/page.tsx`
  - `frontend/src/components/strix/StrixConsole.tsx` (and modular sub-panels if helpful)
- **Change**:
  - Add typed Strix API methods to `frontend/src/lib/api.ts` (`launchStrixRun`, `getStrixRun`, `listStrixRuns`, `controlStrixRun`, `getStrixSkills`, `downloadStrixSarif`).
  - Upgrade `/cyberpentest` to include an interactive **Strix Autonomous Pentest Console** (target URL / code mode, `quick`/`standard`/`deep`/`diff` scan modes, skill/framework selector, live agent graph tree, threat model view, coverage/gap matrix, validated findings with CVSS v3.1 + STRIDE tags + PoC + Auto-Fix diff, and SARIF 2.1.0 / Markdown export), keeping the existing feature overview accessible.
- **Verify**: `cd frontend && npm run build` (and `npx tsc --noEmit`).

## Risks & Mitigations
- **External Network Dependence in Tests**: Tests must mock `httpx` and `LLMService` so CI passes deterministically offline.
- **Render/Stateless Filesystem**: Persist run artifacts both to a configurable `STRIX_RUNS_DIR` and serialized JSON in memory/DB-compatible store so runs survive across requests in single-worker or local environments, with clear handling if a multi-worker restart occurs.
- **Adblocker / Route Naming**: Avoid route keywords known to trigger browser adblockers in frontend API calls (use `/strix/...`).

## Rollback Plan
- All new Strix engine code lives in isolated `backend/app/services/strix_engine/` and `backend/app/api/v1/endpoints/strix.py`.
- Removing the `strix.router` registration in `api.py` and reverting `ai_agents.py`, `blue_team_agent.py`, `red_team_agent.py`, `reports.py`, and `cyberpentest/page.tsx` cleanly restores prior behavior.
