# Implementation Plan: PentAGI Core Engine, Algorithms & Frameworks Integration

## Goal
Integrate PentAGI's (`vxcontrol/pentagi`) autonomous penetration-testing architecture—Flow/Task/Subtask planner & dynamic refiner, ChainAST byte-budget summarization, Episodic Vector Memory (`Memorist`), Graphiti-style Knowledge Graph, Sploitus/OSV exploit & CVE intelligence search, Adviser & Reflector agents, and LLM Provider Failover—into SentinelNexus with real-time SSE streaming and UI controls.

## Assumptions
- SentinelNexus runs on FastAPI + Next.js 15 without Docker-in-Docker or Neo4j/pgvector containers, so Vector Memory and Knowledge Graph run in pure Python with atomic JSON persistence.
- Existing Strix engine (`backend/app/services/strix_engine/`) and all 152 tests remain passing and are enriched by PentAGI's Memory, Knowledge Graph, and Exploit Intel.

## Plan

### Step 1: Implement ChainAST Summarizer, Provider Failover & Adviser/Reflector
- **Files**:
  - `backend/app/services/pentagi_engine/__init__.py`
  - `backend/app/services/pentagi_engine/chain_ast.py`
  - `backend/app/services/pentagi_engine/failover.py`
  - `backend/app/services/pentagi_engine/adviser_reflector.py`
- **Change**:
  - Implement `ChainAST` (`ChainSection`, `Header`, `BodyPair` with `Completion`/`RequestResponse`/`Summarization`, byte-size tracking, `KeepQASections` protection, and `force=True` chain repair).
  - Implement `FailoverLLM` wrapping `LLMService` with circuit-breaker tracking, switch notifications, and primary/fallback model switching.
  - Implement `ReflectorAgent` (repairs malformed JSON/tool outputs) and `AdviserAgent` (provides strategic pivots when subtasks stall or yield zero leads).
- **Verify**: `cd backend && python -m pytest -q tests/test_pentagi_core.py`

### Step 2: Implement Episodic Vector Memory (`Memorist`), Semantic Guides & Knowledge Graph
- **Files**:
  - `backend/app/services/pentagi_engine/memory_store.py`
  - `backend/app/services/pentagi_engine/knowledge_graph.py`
- **Change**:
  - Implement `EpisodicMemoryStore` (TF-IDF + cosine similarity vector search across episodic findings, exploit approaches, dead-ends, and reusable security guides, persisted atomically to `pentagi_data/memory.json`).
  - Implement `KnowledgeGraph` (Graphiti-style typed nodes: `target`, `endpoint`, `technology`, `vulnerability`, `cve`, `exploit`, `patch`, `identity` and directed edges `EXPOSES`, `RUNS`, `VULNERABLE_TO`, `EXPLOITED_BY`, `MITIGATED_BY`, with BFS subgraph query & Mermaid export).
- **Verify**: `cd backend && python -m pytest -q tests/test_pentagi_core.py`

### Step 3: Implement Live Exploit & CVE Intelligence Searchers (`Sploitus` + `OSV.dev`)
- **Files**:
  - `backend/app/services/pentagi_engine/exploit_intel.py`
- **Change**:
  - Implement async `ExploitIntelSearcher` querying `https://sploitus.com/search` (exploits & CVEs) and `https://api.osv.dev/v1/query` (package/ecosystem CVEs from `requirements.txt` / `package.json` / detected tech) with 6s timeouts, TTL caching, and safe offline fallback.
- **Verify**: `cd backend && python -m pytest -q tests/test_pentagi_intel.py`

### Step 4: Implement Hierarchical Flow -> Task -> Subtask Planner, Dynamic Refiner & SSE Store
- **Files**:
  - `backend/app/services/pentagi_engine/flow_store.py`
  - `backend/app/services/pentagi_engine/flow_orchestrator.py`
- **Change**:
  - Implement `PentagiFlowStore` (real-time SSE event bus, cross-worker disk hydration under `pentagi_runs/`, pause/resume/stop controls).
  - Implement `FlowOrchestrator` executing:
    1. **Episodic Memory Recall** (retrieves relevant past guides/findings for the target/stack)
    2. **Subtask Generator** (decomposes goal into ordered subtasks: Recon, Tech/CVE Intel via Sploitus/OSV, Auth/Logic Audit, Active Strix Probing, Synthesis & Reporting)
    3. **Adaptive Execution Loop + Dynamic Subtask Refiner** (after each subtask, refiner can insert follow-up subtasks based on newly discovered tech/endpoints or prune irrelevant ones; invokes `AdviserAgent` if stalled)
    4. **Live Knowledge Graph & Memory Persistence** (records nodes/edges in real time and saves verified learnings to `EpisodicMemoryStore`)
    5. **Enrich `StrixOrchestrator`** so Strix runs also populate a Knowledge Graph and Sploitus/OSV CVE lookup!
- **Verify**: `cd backend && python -m pytest -q tests/test_pentagi_orchestrator.py`

### Step 5: Wire `/api/v1/pentagi/*` FastAPI Endpoints
- **Files**:
  - `backend/app/api/v1/endpoints/pentagi.py`
  - `backend/app/api/v1/api.py`
- **Change**:
  - Add `/api/v1/pentagi/flows` (`POST`, `GET`), `/flows/{flow_id}` (`GET`), `/flows/{flow_id}/stream` (real-time SSE), `/flows/{flow_id}/control` (`pause`/`resume`/`stop`), `/flows/{flow_id}/graph`, `/memory` (`GET`, `POST /search`), and `/intel/search` (`POST`).
  - Register `pentagi.router` in `api.py`.
- **Verify**: `cd backend && python -m pytest -q`

### Step 6: Build Real-Time PentAGI Flow, Knowledge Graph, Memory & Exploit Intel UI
- **Files**:
  - `frontend/src/lib/api.ts`
  - `frontend/src/components/pentagi/PentagiConsole.tsx`
  - `frontend/src/app/cyberpentest/page.tsx`
- **Change**:
  - Add typed PentAGI API methods to `frontend/src/lib/api.ts`.
  - Build `PentagiConsole.tsx` with live SSE Flow/Task/Subtask progress tracker, Dynamic Refiner & Adviser logs, interactive Knowledge Graph viewer (nodes/edges by type + filter), Episodic Vector Memory search/explorer, and live Sploitus + OSV.dev Exploit/CVE search tool.
  - Integrate `PentagiConsole` cleanly via a mode switcher alongside `StrixConsole` in `frontend/src/app/cyberpentest/page.tsx`.
- **Verify**: `cd frontend && npm run build` and `cd backend && python -m pytest -q`.

## Risks & Mitigations
- **External API Latency/Blocking**: All Sploitus/OSV calls use short timeouts and are mocked in tests.
- **Multi-Worker Gunicorn State**: `PentagiFlowStore.get_flow()` hydrates persisted flows from disk on memory miss, matching `StrixRunStore`.

## Rollback Plan
- All new PentAGI modules live under `backend/app/services/pentagi_engine/` and `backend/app/api/v1/endpoints/pentagi.py`; removing the router in `api.py` and the tab in `cyberpentest/page.tsx` cleanly reverts.
