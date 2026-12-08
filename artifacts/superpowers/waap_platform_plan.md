# Implementation Plan: 6-Pillar Enterprise Autonomous Defense & Next-Gen WAAP

## Goal
Implement all 6 enterprise security pillars requested by the user—Universal Onboarding & Discovery, Autonomous Runtime Defense (WAAP), Vulnerability Management & Self-Healing, Incident Response & Containment, Posture/Identity/Data Security, and Enterprise Trust/Control/Compliance—across SentinelNexus backend and frontend.

## Plan

### Step 1: Pillar 1 — Universal Onboarding, Shadow IT, Dynamic API Catalog & CycloneDX SBOM
- **Files**: `backend/app/services/enterprise_defense/onboarding_discovery.py`
- **Change**:
  - Generate zero-config onboarding configs (DNS CNAME, Nginx/Envoy proxy, Cloudflare Worker, K8s sidecar YAML, eBPF DaemonSet YAML).
  - Implement Shadow IT & subdomain/staging discovery (crt.sh Certificate Transparency + DNS/HTTP checks with SSRF safety).
  - Implement Dynamic API Cataloger (REST/OpenAPI, GraphQL introspection/SDL, gRPC proto & WebSocket endpoint classification flagging `shadow` and `zombie` deprecated APIs).
  - Implement CycloneDX 1.5 SBOM & SaaS dependency mapper from manifests (`requirements.txt`, `package.json`) enriched with OSV.dev CVEs.
- **Verify**: `cd backend && python -m pytest -q tests/test_enterprise_defense_p1_p3.py`

### Step 2: Pillar 2 — Autonomous Runtime Defense (Next-Gen WAAP)
- **Files**: `backend/app/services/enterprise_defense/waap_engine.py`, `backend/app/middleware/security_middleware.py`
- **Change**:
  - Self-learning Behavioral WAF baseline (EWMA per-endpoint payload/param profile + anomaly detection).
  - Business Logic & Abuse detector (coupon reuse, negative/tampered quantity/price, workflow-step skipping).
  - Bot & DDoS Adaptive Shield (JA4/User-Agent/header entropy fingerprinting + adaptive throttling).
  - OWASP API Top 10 BOLA/IDOR & BFLA cross-tenant/privilege check helper.
  - AI-Agent & MCP Non-Human Identity guardrails (token/agent header identification, tool-call rate & scope enforcement).
  - Client-Side Browser Security monitor (script inventory, SRI hash verification, CSP violation ingestion endpoint `/defense/waap/csp-report`, Magecart domain checks).
- **Verify**: `cd backend && python -m pytest -q tests/test_enterprise_defense_p1_p3.py`

### Step 3: Pillar 3 — Autonomous Vulnerability Management & Self-Healing
- **Files**: `backend/app/services/enterprise_defense/self_healing.py`
- **Change**:
  - Instant Surgical Virtual Patching engine (compile CVE/finding -> live WAAP regex/header/path rule with `canary` testing & instant one-click `rollback`).
  - Autonomous Code Remediation (Auto-PR generator producing unified diffs + GitHub/GitLab/Bitbucket PR creation via API when token configured, or preview PR bundle).
  - 24/7 Continuous Autonomous Pentest Scheduler (recurring background loop triggering `StrixOrchestrator` / `FlowOrchestrator` on registered targets).
  - Dynamic Secrets & Token Hygiene scanner + rotation tracker.
- **Verify**: `cd backend && python -m pytest -q tests/test_enterprise_defense_p1_p3.py`

### Step 4: Pillar 4 & 5 — Incident Response, Honeytokens, DLP, CSPM/TLS & Identity Governance
- **Files**: `backend/app/services/enterprise_defense/ir_and_posture.py`
- **Change**:
  - Sub-second Containment Engine (revoked JWT/JTI blocklist, IP quarantine, account lock, container isolation webhook) + Automated RCA Attack-Chain Reconstructor.
  - Deception & Honeytokens (`/api/v1/defense/trap/*` decoy admin/key endpoints + canary token generator that auto-fingerprints and quarantines probing IPs).
  - Runtime Response DLP & PII/PCI/PHI Redaction engine (credit cards, SSNs, API keys, emails, IBANs).
  - CSPM/SSPM & DNS/TLS Auditor (live TLS cert expiry/cipher check, SPF/DMARC/CAA DNS checks, S3/IAM posture checks).
  - Identity & Access Governance (detect stale admins, over-privileged service accounts, anomalous login velocity).
- **Verify**: `cd backend && python -m pytest -q tests/test_enterprise_defense_p4_p6.py`

### Step 5: Pillar 6 — Autonomy Controls, Rollbacks, 7-Framework Compliance & Ecosystem Connectors
- **Files**: `backend/app/services/enterprise_defense/governance_compliance.py`, `backend/app/api/v1/endpoints/defense.py`, `backend/app/api/v1/api.py`
- **Change**:
  - Autonomy Policy Engine (`monitor` / `approve_chatops` / `autopilot` slider + confidence threshold + approval queue + explainable reasoning & rollback ledger).
  - 7-Framework Compliance Evidence Generator (`SOC 2`, `ISO 27001`, `GDPR`, `HIPAA`, `PCI-DSS`, `DORA`, `NIS2`).
  - Multi-Tenant Residency (`EU` / `US` / `APAC`), RBAC & Zero-Training privacy policy store.
  - Ecosystem Connectors (Splunk HEC, Microsoft Sentinel, CrowdStrike, Jira, ServiceNow, Slack, Teams, CI/CD webhook dispatcher with signed payloads & delivery audit log).
  - Expose all 6 pillars under `/api/v1/defense/*` with strict `safe_rate_limiter(...)` on every endpoint.
- **Verify**: `cd backend && python -m pytest -q`

### Step 6: Frontend Enterprise Defense Command Center & Full Verification
- **Files**: `frontend/src/lib/api.ts`, `frontend/src/components/AppShell.tsx`, `frontend/src/app/defense/page.tsx`
- **Change**:
  - Add typed `/defense/*` API methods to `frontend/src/lib/api.ts`.
  - Build `/defense` Enterprise Defense Command Center covering all 6 pillars with interactive tabs, autonomy slider, virtual patch canary/rollback, honeytokens, DLP/TLS/CSPM, 7-framework compliance export, and SIEM/SOAR connectors.
  - Wire `/defense` into `AppShell.tsx` navigation.
- **Verify**: `cd backend && python -m pytest -q` and `cd frontend && npm run build`.
