# Brainstorm: Integrating PentAGI Core Engine, Algorithms & Frameworks into SentinelNexus

### Goal
Port the unique autonomous pentesting capabilities, algorithms, and frameworks from `vxcontrol/pentagi` into SentinelNexus — complementing the newly integrated Strix engine with:
1. **Flow -> Task -> Dynamic Subtask Generator & Refiner** (`FlowController` / `SubtaskRefiner`)
2. **Episodic Vector Memory & Semantic Guide Store** (`Memorist` + TF-IDF/cosine similarity store persisted to disk)
3. **Attack Knowledge Graph (Graphiti-style)** tracking `Target -> Endpoint -> Technology -> Vulnerability/CVE -> Patch` relationships in real time
4. **Live Exploit & CVE Intelligence Searchers** (`Sploitus` exploit search + `OSV.dev` dependency CVE lookup + web advisory search)
5. **Adviser & Reflector Agents + LLM Circuit-Breaker Failover** (`failover.go`, `adviser.tmpl`, `reflector.tmpl`, `ChainAST` byte-budget summarizer)
6. **Real-Time PentAGI Flow & Knowledge Graph UI** integrated alongside Strix in SentinelNexus (`/cyberpentest` + `/api/v1/pentagi/*`)

### Constraints
- **No Privileged Docker/Metasploit Runtime on Render**: PentAGI runs `nmap`/`msfrpcd`/`sqlmap` inside sibling Docker containers; SentinelNexus runs on FastAPI (Render) + Next.js (Vercel). All PentAGI engines must operate purely in async Python (`httpx`, local vector math, graph structures, `LLMService`) with optional hooks if local CLI tools exist.
- **No External Neo4j / pgvector / ClickHouse Required**: The Knowledge Graph and Vector Memory must run out-of-the-box using pure Python (cosine/BM25-TF-IDF similarity + atomic JSON persistence under `pentagi_data/`) with zero extra DB containers required.
- **Safety**: Active HTTP requests & Sploitus/OSV lookups must have strict timeouts, SSRF URL safety guards (`url_safety.py`), and graceful offline fallbacks.
- **Real-Time Streaming**: All Flow, Task, Subtask, Refiner, Adviser, Memory, and Knowledge Graph mutations must stream live over SSE (`GET /api/v1/pentagi/flows/{flow_id}/stream`).

### Known Context
- SentinelNexus now has `backend/app/services/strix_engine/` (Skills, ThreatModel, Coverage, SemanticDedupe, SARIF 2.1.0, Recon, Verifier, Coordinator, SSE Store) and `/cyberpentest`.
- PentAGI (`vxcontrol/pentagi`) adds the missing pieces:
  - Hierarchical **Flow -> Task -> Subtask** execution with mid-flight **Dynamic Subtask Refiner**
  - **Long-term Episodic Memory (`Memorist`)** & reusable **Semantic Guides** across runs
  - **Graphiti-style Knowledge Graph** of discovered hosts, endpoints, technologies, CVEs, and mitigations
  - **Sploitus + OSV.dev** live exploit/CVE intelligence searchers
  - **Adviser** (strategy pivot on stalled/empty results), **Reflector** (structured JSON/tool-call repair), **ChainAST** byte-size summarization, and **Provider Failover / Circuit Breaker**.

### Risks
1. **External Search API Timeouts (Sploitus / OSV.dev)**: Public endpoints can rate-limit or time out.
   - *Mitigation*: Short `httpx` timeouts (6s), in-memory TTL cache, and clean non-fatal fallback if unreachable.
2. **UI Fragmentation**: Having separate disconnected pages confuses users.
   - *Mitigation*: Expose `/api/v1/pentagi/*` endpoints AND add a seamless **PentAGI Flows, Memory & Knowledge Graph** workspace inside `/cyberpentest` (plus link PentAGI Memory & Sploitus/OSV intelligence directly into `StrixOrchestrator`!).
3. **LLM Reliability**: Multi-agent Flow planning + Refiner + Adviser makes more LLM calls.
   - *Mitigation*: `ProviderFailover` wrapper with circuit-breaker + deterministic rule-based Subtask Generator/Refiner fallback when LLM is offline.

### Options
1. **Standalone PentAGI Clone Only**: Separate disconnected module that ignores Strix.
2. **Unified PentAGI + Strix Engine (`backend/app/services/pentagi_engine/` + Strix hooks + `/cyberpentest` Console)**: Ports PentAGI's Flow/Task/Subtask planner & refiner, ChainAST summarizer, Episodic Vector Memory, Knowledge Graph, Sploitus/OSV searchers, Adviser/Reflector, and Provider Failover, AND wires Memory + Knowledge Graph + Exploit Intel directly into Strix runs as well!

### Recommendation
**Option 2 (Unified PentAGI + Strix Engine)** — gives SentinelNexus both Strix's verification/SARIF/coverage/playbook rigor AND PentAGI's autonomous Flow/Subtask planning, Refiner, Adviser, Episodic Vector Memory, live Knowledge Graph, and Sploitus/OSV exploit intelligence.

### Acceptance Criteria
- `backend/app/services/pentagi_engine/` implements `ChainAST`, `ProviderFailover`, `EpisodicMemoryStore`, `KnowledgeGraph`, `ExploitIntelSearcher` (Sploitus + OSV.dev), `AdviserReflector`, `FlowOrchestrator` (Flow -> Task -> Subtask Generator + Dynamic Refiner + SSE store).
- `StrixOrchestrator` optionally enriches findings with PentAGI Knowledge Graph nodes, Episodic Memory recall, and Sploitus/OSV CVE lookup.
- `/api/v1/pentagi/*` endpoints (`POST /flows`, `GET /flows`, `GET /flows/{id}`, `GET /flows/{id}/stream` SSE, `POST /flows/{id}/control`, `GET /memory`, `POST /memory/search`, `POST /intel/search`, `GET /flows/{id}/graph`) are operational.
- `/cyberpentest` includes a real-time **PentAGI Flows, Knowledge Graph, Episodic Memory & Exploit Intel** console tab/mode.
- Automated unit & API tests pass alongside the full backend `pytest` suite and `frontend` production build.
