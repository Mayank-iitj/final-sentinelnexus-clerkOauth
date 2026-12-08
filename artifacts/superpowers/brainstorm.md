# Brainstorm: Porting Strix Core Engine, Algorithms & Frameworks into SentinelNexus

### Goal
Bring the autonomous AI pentesting engine, multi-agent graph orchestration, threat modeling, coverage/gap auditing, semantic deduplication, counterevidence verification, SARIF 2.1.0 + STRIDE reporting, vulnerability/framework playbooks, and interactive UI console from `usestrix/strix` into SentinelNexus (`backend/` + `frontend/`).

### Constraints
- **Runtime Environment**: SentinelNexus runs as a FastAPI backend (Render) + Next.js 15 frontend (Vercel). It cannot rely on privileged Docker-in-Docker, Caido GUI, or preinstalled external binaries (`nmap`, `nuclei`, `sqlmap`, `playwright`) in production.
  - Pure-Python async equivalents (`httpx`, regex/AST/HTML/OpenAPI analysis, LLM reasoning) must power the default engine, with optional subprocess hooks if external tools are present locally.
- **LLM Compatibility**: Must route through SentinelNexus's `LLMService` (OpenAI-compatible client with primary + fallback models) and degrade gracefully when no API key is configured.
- **Backward Compatibility**: Existing endpoints (`/api/v1/scans`, `/api/v1/ai-agents/red-team/launch`, `/api/v1/ai-agents/blue-team/remediate`, `/api/v1/reports`) and pytest suite must continue to pass without breaking existing response schemas.
- **Safety**: Active HTTP probing must enforce URL validation, private-network/SSRF guardrails (configurable), turn/time/token budgets, and non-destructive PoC payloads.

### Known Context
- **Strix (`usestrix/strix`)** provides:
  - `strix/core/` (`AgentCoordinator`, execution loop, turn/budget hooks, session snapshots)
  - `strix/llm/` (context compaction, budget tracking, provider error handling)
  - `strix/report/` (`dedupe.py` semantic LLM judge, `coverage.py` agent-reported vs machine-observed gap auditor, `sarif.py` SARIF 2.1.0 + CWE-to-STRIDE tagging)
  - `strix/tools/` (`threat_model`, `agents_graph`, `coverage`, `reporting`, `notes`, `test_objects`)
  - `strix/skills/` (~70+ markdown playbooks across 29 vulnerability classes, 5 web frameworks, protocols, cloud, scan modes, and analysis frameworks like `counterevidence` and `severity_calibration`)
- **SentinelNexus** already has:
  - `backend/app/services/cvss.py` (CVSS v3.1 calculator)
  - `backend/app/services/dedup.py` (SHA-256 fingerprint dedup)
  - `backend/app/services/llm_service.py` (OpenAI-compatible LLM client)
  - `backend/app/services/scanners/` (`red_team_agent.py` single-pass 3-payload prototype; `blue_team_agent.py` 4 hardcoded templates; `code_scanner.py`, `prompt_scanner.py`, `text_scanner.py`)
  - `backend/app/services/report_service.py` (ReportLab PDF generator)
  - `frontend/src/app/cyberpentest/page.tsx` (currently a static showcase page)

### Risks
1. **Scope & Complexity**: Strix is a large CLI + Docker runtime. Trying to copy CLI/TUI/Docker internals wholesale would bloat SentinelNexus and fail on Render.
   - *Mitigation*: Port the engine, algorithms, playbooks, and schemas cleanly into `backend/app/services/strix_engine/` as async Python modules adapted for FastAPI + `LLMService`.
2. **Long-Running Multi-Agent Scans on HTTP Requests**: Multi-agent scans exceed HTTP request timeouts.
   - *Mitigation*: Run autonomous scans as async background tasks with in-memory/DB/disk run state, SSE/polling status endpoints, and strict turn/time budgets.
3. **LLM Unavailability / Rate Limits**: Free/rate-limited LLM providers can fail mid-scan.
   - *Mitigation*: Deterministic fallback heuristics for recon, payload generation, dedup, threat modeling, and remediation patches when LLM calls fail or `OPENROUTER_API_KEY` is absent.
4. **Accidental SSRF via Active Scanner**: Allowing arbitrary target URLs from a web backend risks probing cloud metadata (`169.254.169.254`) or loopback/private networks.
   - *Mitigation*: Built-in `url_safety.py` rejecting loopback/link-local/RFC1918 targets unless explicitly allowed in dev/config.

### Options
1. **Direct Subprocess Wrapper around `strix` CLI**: Requires Docker + `strix-agent` installed in container; fails on Render/serverless and lacks native UI integration.
2. **Native Modular Port (`backend/app/services/strix_engine/` + `/api/v1/strix` + `/cyberpentest` Console)**: Ports Strix's core engine, algorithms (coordinator, compaction, threat model, coverage/gap auditor, counterevidence verifier, semantic dedupe, SARIF 2.1.0 + STRIDE), and 70+ playbooks natively into SentinelNexus's FastAPI + Next.js stack.
3. **Playbooks-Only Prompt Injection**: Adds prompt templates without the multi-agent graph, coverage auditor, SARIF, or threat model; misses core Strix algorithms.

### Recommendation
**Option 2 (Native Modular Port)** — delivers every core Strix algorithm, framework, and engine natively inside SentinelNexus with full API, SARIF 2.1.0, DB/state persistence, backward compatibility, and interactive UI support, with zero Docker-in-Docker dependency.

### Acceptance Criteria
- `backend/app/services/strix_engine/` implements:
  - Playbook/Skill registry covering Strix vulnerability classes, frameworks, scan modes (`quick`, `standard`, `deep`, `diff`), and analysis frameworks (`counterevidence`, `severity_calibration`, `fix_verification`, `source_aware_discovery`)
  - Multi-agent `AgentCoordinator` + async execution loop with context compaction & turn/budget limits
  - Run-scoped `ThreatModelStore` with target normalization & amendments
  - `CoverageLedger` separating `agent_reported` vs `machine_observed` facts and computing skill-phrasing `gaps`
  - `SemanticDeduplicator` (LLM judge + deterministic fallback)
  - `SarifExporter` emitting valid SARIF 2.1.0 with canonical `CWE-NNN`, `security-severity`, `stride:<leg>` tags, `fixes`, `logicalLocations`, and `coverage`
  - Pure-Python async recon/HTTP probing + URL safety guard + LLM-backed `AutonomousBlueTeamAgent` auto-fix patches
- API endpoints under `/api/v1/strix/*` (plus upgraded `/api/v1/ai-agents/*` and `/api/v1/reports/*` SARIF support) work end-to-end.
- `/cyberpentest` UI lets users launch Strix scans, view live agent graph, threat model, coverage gaps, validated findings + patches, and download SARIF 2.1.0.
- Automated unit & API tests in `backend/tests/test_strix_engine.py` pass alongside the existing pytest suite and `frontend` TypeScript/Next build.
