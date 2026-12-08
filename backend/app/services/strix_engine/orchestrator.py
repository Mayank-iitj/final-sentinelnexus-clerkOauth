"""Strix Autonomous Multi-Agent Pentesting Orchestrator."""
from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from loguru import logger

from app.services.llm_service import LLMService
from app.services.scanners.code_scanner import CodeSecurityScanner
from app.services.scanners.prompt_scanner import PromptInjectionScanner
from app.services.strix_engine.compaction import compact_messages
from app.services.strix_engine.coordinator import AgentCoordinator
from app.services.strix_engine.coverage import CoverageLedger
from app.services.strix_engine.recon_tools import (
    async_spider,
    decode_jwt_unverified,
    run_active_probes,
)
from app.services.strix_engine.run_store import StrixRunStore, get_run_store
from app.services.strix_engine.sarif import build_sarif_report
from app.services.strix_engine.semantic_dedupe import SemanticDeduplicator
from app.services.strix_engine.skills_registry import SCAN_MODE_CONFIGS, SkillRegistry, get_skill_registry
from app.services.strix_engine.threat_model import ThreatModelStore
from app.services.strix_engine.url_safety import validate_scan_target
from app.services.strix_engine.verifier import CounterevidenceVerifier


def _build_markdown_report(run: Dict[str, Any]) -> str:
    findings = run.get("findings") or []
    tm = run.get("threat_model") or {}
    cov = run.get("coverage") or {}
    lines = [
        f"# SentinelNexus Strix Assessment Report — `{run.get('target')}`",
        "",
        f"- **Run ID:** `{run.get('run_id')}`",
        f"- **Scan Mode:** `{run.get('scan_mode')}`",
        f"- **Status:** `{run.get('status')}`",
        f"- **Max CVSS v3.1:** `{run.get('cvss_max') or 0.0}`",
        f"- **Confirmed Findings:** `{len(findings)}`",
        f"- **Coverage Complete:** `{cov.get('complete', False)}` (Gaps: `{(cov.get('summary') or {}).get('gap_count', 0)}`)",
        "",
        "## Threat Model",
        f"{tm.get('overview', 'Not derived.')}",
        "",
        "### Trust Boundaries",
    ]
    for tb in tm.get("trust_boundaries") or []:
        lines.append(f"- {tb}")
    lines.append("")
    lines.append("## Validated Findings")
    if not findings:
        lines.append("No confirmed vulnerabilities identified within the tested scope.")
    for idx, f in enumerate(findings, 1):
        lines.extend(
            [
                f"### {idx}. [{str(f.get('severity', 'medium')).upper()}] {f.get('title', f.get('finding_type'))}",
                f"- **CWE:** `{f.get('cwe', 'N/A')}` | **CVSS:** `{f.get('cvss_score', 'N/A')}` (`{f.get('cvss_vector', '')}`)",
                f"- **Endpoint / Target:** `{f.get('method', 'GET')} {f.get('endpoint', run.get('target'))}`",
                f"- **PoC / Evidence:** {f.get('poc_description') or f.get('evidence')}",
                f"- **Counterevidence:** {f.get('counterevidence', '')}",
                f"- **Remediation:** {f.get('remediation', '')}",
                "",
            ]
        )
    return "\n".join(lines)


class StrixOrchestrator:
    """Runs the 5-phase Strix multi-agent pentest pipeline asynchronously with SSE telemetry."""

    def __init__(
        self,
        *,
        run_store: Optional[StrixRunStore] = None,
        registry: Optional[SkillRegistry] = None,
        llm_service: Optional[LLMService] = None,
    ) -> None:
        self.store = run_store or get_run_store()
        self.registry = registry or get_skill_registry()
        self.llm = llm_service or LLMService()

    def launch_run(
        self,
        *,
        target: str,
        scan_mode: str = "standard",
        source_code: Optional[str] = None,
        requested_skills: Optional[List[str]] = None,
        jwt_token: Optional[str] = None,
        allow_private_targets: bool = False,
        user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        mode = scan_mode if scan_mode in SCAN_MODE_CONFIGS else "standard"
        mode_cfg = SCAN_MODE_CONFIGS[mode]
        run_id = f"strix-{uuid.uuid4().hex[:10]}"
        now = datetime.now(timezone.utc).isoformat()

        coordinator = AgentCoordinator(
            run_id=run_id,
            max_turns=mode_cfg["max_turns"],
            on_event=lambda ev_type, payload: self.store.publish_event(run_id, ev_type, payload),
        )
        root_id = coordinator.create_agent(
            name="RootOrchestrator",
            role="Strix Root Coordinator",
            parent_id=None,
            skills=[f"scan_modes/{mode}", "analysis/counterevidence"],
            task=f"Orchestrate {mode} security assessment of {target}",
            agent_id="root",
        )

        record: Dict[str, Any] = {
            "run_id": run_id,
            "user_id": user_id,
            "target": target,
            "scan_mode": mode,
            "status": "running",
            "phase": "initializing",
            "has_source": bool(source_code and source_code.strip()),
            "tech_stack": [],
            "selected_skills": [],
            "discovered_urls": [],
            "api_endpoints": [],
            "threat_model": None,
            "findings": [],
            "ruled_out": [],
            "open_proof_gaps": [],
            "duplicates_removed": [],
            "coverage": None,
            "sarif": None,
            "markdown_report": "",
            "cvss_max": 0.0,
            "created_at": now,
            "updated_at": now,
        }
        self.store.create_run(record, coordinator)

        async def _runner() -> None:
            await self._execute_pipeline(
                run_id=run_id,
                root_id=root_id,
                coordinator=coordinator,
                target=target,
                mode=mode,
                mode_cfg=mode_cfg,
                source_code=source_code,
                requested_skills=requested_skills,
                jwt_token=jwt_token,
                allow_private_targets=allow_private_targets,
            )

        task = asyncio.create_task(_runner())
        self.store.attach_task(run_id, task)
        return self.store.get_run(run_id) or record

    async def _execute_pipeline(
        self,
        *,
        run_id: str,
        root_id: str,
        coordinator: AgentCoordinator,
        target: str,
        mode: str,
        mode_cfg: Dict[str, Any],
        source_code: Optional[str],
        requested_skills: Optional[List[str]],
        jwt_token: Optional[str],
        allow_private_targets: bool,
    ) -> None:
        tm_store = ThreatModelStore()
        coverage = CoverageLedger()
        candidate_findings: List[Dict[str, Any]] = []
        tech_stack: List[str] = []
        discovered_urls: List[str] = []
        api_endpoints: List[str] = []
        forms: List[Dict[str, Any]] = []

        def _set_phase(phase: str, **extra: Any) -> None:
            self.store.update_run(run_id, {"phase": phase, **extra})
            self.store.publish_event(run_id, "phase", {"phase": phase, **extra})

        try:
            # ── Phase 1: Reconnaissance & Tech Fingerprinting ─────────────────
            _set_phase("reconnaissance")
            recon_id = coordinator.create_agent(
                name="ReconAgent",
                role="Attack Surface & Tech Fingerprinter",
                parent_id=root_id,
                skills=["reconnaissance/asset_discovery"],
                task=f"Map URLs, API specs, headers, and stack for {target}",
            )

            is_url_target = not target.startswith(("repo://", "snippet://", "local://"))
            norm_url = target
            if is_url_target:
                ok_url, norm_url, url_reason = validate_scan_target(
                    target, allow_private_targets=allow_private_targets
                )
                if ok_url:
                    coordinator.log(f"Target validated in scope: {norm_url}", agent_id=recon_id)
                    spider_res = await async_spider(
                        norm_url,
                        max_pages=mode_cfg["max_crawl_pages"],
                        on_event=lambda ev, p: coordinator.register_test_object(
                            kind="url", identifier=p["url"], metadata={"status": p["status"]}
                        ),
                    )
                    discovered_urls = spider_res["discovered_urls"]
                    api_endpoints = spider_res["api_endpoints"]
                    tech_stack = spider_res["tech_stack"]
                    forms = spider_res["forms"]
                    candidate_findings.extend(spider_res["initial_findings"])
                    for ep in api_endpoints:
                        coordinator.register_test_object(kind="api_endpoint", identifier=ep)
                    for fm in forms:
                        coordinator.register_test_object(kind="form", identifier=fm["url"], metadata={"inputs": fm["inputs"]})
                    coverage.record(
                        surface=norm_url,
                        vulnerability_class="Information Disclosure & Security Headers",
                        outcome="reported" if spider_res["initial_findings"] else "no_issue_found",
                        evidence=f"Crawled {len(discovered_urls)} URLs, {len(api_endpoints)} API paths; tech={tech_stack}",
                        agent_id=recon_id,
                        agent_name="ReconAgent",
                    )
                else:
                    coordinator.log(f"Active HTTP crawl skipped ({url_reason}); continuing with offline/source analysis", agent_id=recon_id, level="warning")
                    coverage.record(
                        surface=target,
                        vulnerability_class="External HTTP Reconnaissance",
                        outcome="not_applicable",
                        evidence=url_reason,
                        agent_id=recon_id,
                        agent_name="ReconAgent",
                    )

            selected_skills = self.registry.select_for_scan(
                scan_mode=mode,
                detected_tech=tech_stack,
                requested_skills=requested_skills,
                has_source=bool(source_code and source_code.strip()),
            )
            _set_phase(
                "threat_modeling",
                tech_stack=tech_stack,
                selected_skills=selected_skills,
                discovered_urls=discovered_urls,
                api_endpoints=api_endpoints,
            )
            coordinator.complete_agent(
                recon_id,
                summary=f"Mapped {len(discovered_urls)} URLs, {len(api_endpoints)} endpoints, stack={tech_stack or ['generic']}",
                findings_count=len(candidate_findings),
            )

            if not await coordinator.wait_if_paused():
                raise asyncio.CancelledError("Stopped by operator")

            # ── Phase 2: Threat Model Derivation ──────────────────────────────
            tm_id = coordinator.create_agent(
                name="ThreatModelAgent",
                role="STRIDE & Trust Boundary Architect",
                parent_id=root_id,
                skills=["analysis/severity_calibration"],
                task="Derive shared threat model, trust boundaries, and attack surface",
            )
            tm_doc = await self._derive_threat_model(
                tm_store=tm_store,
                target=norm_url or target,
                tech_stack=tech_stack,
                endpoints=api_endpoints or discovered_urls or [target],
                has_source=bool(source_code),
                author_agent=tm_id,
            )
            _set_phase("exploitation_and_analysis", threat_model=tm_doc)
            coordinator.complete_agent(
                tm_id,
                summary=f"Derived threat model with {len(tm_doc.get('trust_boundaries', []))} trust boundaries",
            )

            if not await coordinator.wait_if_paused():
                raise asyncio.CancelledError("Stopped by operator")

            # ── Phase 3: Parallel Specialized Worker Agents ───────────────────
            probe_targets = list(dict.fromkeys([*api_endpoints, *discovered_urls])) or ([norm_url] if is_url_target else [])

            async def _run_injection_worker() -> List[Dict[str, Any]]:
                wid = coordinator.create_agent(
                    name="InjectionExploitAgent",
                    role="SQLi / XSS / SSTI / LFI / Redirect Prober",
                    parent_id=root_id,
                    skills=["vulnerabilities/sql_injection", "vulnerabilities/xss", "vulnerabilities/ssti", "vulnerabilities/path_traversal_lfi_rfi"],
                    task="Probe discovered endpoints with non-destructive Strix PoCs",
                )
                local_findings: List[Dict[str, Any]] = []
                if probe_targets and is_url_target and validate_scan_target(norm_url, allow_private_targets=allow_private_targets)[0]:
                    found, telemetry = await run_active_probes(
                        probe_targets,
                        max_probes=mode_cfg["max_probes_per_endpoint"],
                    )
                    for t in telemetry[:25]:
                        coordinator.add_note(
                            author_id=wid,
                            category="probe_telemetry",
                            content=f"{t['type']} {t['url']} -> HTTP {t['status']} (matched={t.get('matched', False)})",
                        )
                    local_findings.extend(found)
                    for vc in ("SQL Injection", "Cross Site Scripting (XSS)", "Path Traversal", "SSTI", "Open Redirect"):
                        matched_vc = [f for f in found if vc.split()[0].lower() in f.get("finding_type", "").lower()]
                        coverage.record(
                            surface=", ".join(probe_targets[:3]),
                            vulnerability_class=vc,
                            outcome="reported" if matched_vc else "no_issue_found",
                            evidence=f"Executed {len(telemetry)} active probes across {min(len(probe_targets), mode_cfg['max_probes_per_endpoint'])} endpoints",
                            agent_id=wid,
                            agent_name="InjectionExploitAgent",
                        )
                else:
                    coverage.record(
                        surface=target,
                        vulnerability_class="SQL Injection & XSS Active Probing",
                        outcome="not_applicable",
                        evidence="No live HTTP target in scope for dynamic probing.",
                        agent_id=wid,
                        agent_name="InjectionExploitAgent",
                    )
                coordinator.complete_agent(
                    wid,
                    summary=f"Completed active injection probing ({len(local_findings)} candidate(s))",
                    findings_count=len(local_findings),
                )
                return local_findings

            async def _run_auth_worker() -> List[Dict[str, Any]]:
                wid = coordinator.create_agent(
                    name="AuthAccessAgent",
                    role="JWT, OAuth & Access Control Auditor",
                    parent_id=root_id,
                    skills=["vulnerabilities/authentication_jwt", "vulnerabilities/idor", "vulnerabilities/broken_function_level_authorization"],
                    task="Audit JWT tokens, auth boundaries, and access control surfaces",
                )
                local_findings: List[Dict[str, Any]] = []
                if jwt_token:
                    jwt_res = decode_jwt_unverified(jwt_token)
                    for issue in jwt_res.get("issues", []):
                        local_findings.append(
                            {
                                "finding_type": "authentication_jwt",
                                "title": "JWT Security Weakness Detected",
                                "severity": "high" if "none" in issue.lower() else "medium",
                                "cwe": "CWE-287",
                                "endpoint": norm_url,
                                "method": "AUTH",
                                "evidence": issue,
                            }
                        )
                coverage.record(
                    surface=norm_url,
                    vulnerability_class="Authentication & JWT",
                    outcome="reported" if local_findings else ("no_issue_found" if jwt_token else "needs_follow_up"),
                    evidence="JWT structural audit completed" if jwt_token else "No sample JWT provided; flagged for authenticated follow-up",
                    agent_id=wid,
                    agent_name="AuthAccessAgent",
                )
                coordinator.complete_agent(
                    wid,
                    summary=f"Auth/JWT audit complete ({len(local_findings)} candidate(s))",
                    findings_count=len(local_findings),
                )
                return local_findings

            async def _run_sast_worker() -> List[Dict[str, Any]]:
                wid = coordinator.create_agent(
                    name="SourceSASTAgent",
                    role="Source-Aware SAST & Prompt Injection Auditor",
                    parent_id=root_id,
                    skills=["custom/source_aware_sast", "vulnerabilities/llm_prompt_injection"],
                    task="Run static AST/pattern triage and secret scanning on provided source",
                )
                local_findings: List[Dict[str, Any]] = []
                if source_code and source_code.strip():
                    code_findings, _ = CodeSecurityScanner.scan_code(source_code, target=target)
                    for cf in code_findings:
                        d = cf.to_dict()
                        d["endpoint"] = target
                        d["code_locations"] = [
                            {
                                "file": "submitted_source.py",
                                "start_line": d.get("line_number") or 1,
                                "end_line": d.get("line_number") or 1,
                                "snippet": d.get("evidence", ""),
                            }
                        ]
                        local_findings.append(d)
                    prompt_findings, _ = PromptInjectionScanner.scan_prompt(source_code, target=target)
                    for pf in prompt_findings:
                        d = pf.to_dict()
                        d["endpoint"] = target
                        local_findings.append(d)
                    coverage.record(
                        surface="submitted_source",
                        vulnerability_class="Source-Aware SAST, Secrets & Prompt Injection",
                        outcome="reported" if local_findings else "no_issue_found",
                        evidence=f"Scanned {len(source_code.splitlines())} source lines",
                        agent_id=wid,
                        agent_name="SourceSASTAgent",
                    )
                else:
                    coverage.record(
                        surface=target,
                        vulnerability_class="Source-Aware SAST",
                        outcome="not_applicable",
                        evidence="Black-box run (no source code supplied)",
                        agent_id=wid,
                        agent_name="SourceSASTAgent",
                    )
                coordinator.complete_agent(
                    wid,
                    summary=f"SAST pass complete ({len(local_findings)} candidate(s))",
                    findings_count=len(local_findings),
                )
                return local_findings

            async def _run_logic_worker() -> List[Dict[str, Any]]:
                wid = coordinator.create_agent(
                    name="BusinessLogicAgent",
                    role="LLM Attack-Chain & Business Logic Reasoner",
                    parent_id=root_id,
                    skills=["vulnerabilities/business_logic", "vulnerabilities/ssrf", "vulnerabilities/idor"],
                    task="Analyze threat model and endpoints for business logic & multi-step chains",
                )
                local_findings: List[Dict[str, Any]] = []
                if getattr(self.llm, "_available", False):
                    loaded = self.registry.load_many(selected_skills[:4], max_chars_per_skill=1200)
                    msgs = [
                        {
                            "role": "user",
                            "content": (
                                f"Target: {target}\nTech Stack: {tech_stack}\n"
                                f"Endpoints: {probe_targets[:10]}\nThreat Model: {json.dumps(tm_doc)[:1500]}\n"
                                f"Loaded Playbooks: {list(loaded.keys())}\n"
                                f"Identify up to 2 high-signal architectural/business-logic hypotheses ONLY if strongly supported by the observed endpoints/stack. "
                                f'Return JSON array: [{{"finding_type":"business_logic","title":"...","severity":"medium","cwe":"CWE-840","endpoint":"...","evidence":"..."}}]'
                            ),
                        }
                    ]
                    msgs = compact_messages(msgs, llm_service=self.llm)
                    try:
                        raw = self.llm.generate_chat_response(
                            messages=msgs,
                            persona_override="You are a senior Strix pentester. Output valid JSON array only; output [] if no concrete evidence.",
                            use_fast_model=True,
                        )
                        if raw and not raw.startswith("Error:"):
                            cleaned = raw.strip()
                            if "```" in cleaned:
                                cleaned = cleaned.split("```json")[-1].split("```")[0].strip()
                            s, e = cleaned.find("["), cleaned.rfind("]")
                            if s != -1 and e > s:
                                parsed = json.loads(cleaned[s : e + 1])
                                if isinstance(parsed, list):
                                    for item in parsed[:2]:
                                        if isinstance(item, dict) and item.get("evidence"):
                                            local_findings.append(item)
                    except Exception as err:
                        logger.debug(f"BusinessLogicAgent LLM reasoning skipped: {err}")

                coverage.record(
                    surface=target,
                    vulnerability_class="Business Logic & SSRF/IDOR Review",
                    outcome="reported" if local_findings else "needs_follow_up",
                    evidence="Correlated discovered endpoints and threat boundaries",
                    agent_id=wid,
                    agent_name="BusinessLogicAgent",
                )
                coordinator.complete_agent(
                    wid,
                    summary=f"Logic & chain reasoning complete ({len(local_findings)} candidate(s))",
                    findings_count=len(local_findings),
                )
                return local_findings

            worker_batches = await asyncio.gather(
                _run_injection_worker(),
                _run_auth_worker(),
                _run_sast_worker(),
                _run_logic_worker(),
            )
            for batch in worker_batches:
                candidate_findings.extend(batch)

            if not await coordinator.wait_if_paused():
                raise asyncio.CancelledError("Stopped by operator")

            # ── Phase 4: Counterevidence Verification & Semantic Dedupe ───────
            _set_phase("verification_and_deduplication")
            ver_id = coordinator.create_agent(
                name="VerificationAgent",
                role="Counterevidence, CVSS, Dedupe & Auto-Fix",
                parent_id=root_id,
                skills=["analysis/counterevidence", "analysis/fix_verification"],
                task="Verify candidates, eliminate false positives, deduplicate, and synthesize patches",
            )
            verifier = CounterevidenceVerifier(llm_service=self.llm)
            ver_res = verifier.verify_candidates(candidate_findings, generate_patches=True)

            deduper = SemanticDeduplicator(llm_service=self.llm, use_llm=True)
            dedupe_res = deduper.deduplicate(ver_res["confirmed"])
            unique_findings = dedupe_res["unique_findings"]
            coordinator.complete_agent(
                ver_id,
                summary=f"Confirmed {len(unique_findings)} unique finding(s), ruled out {len(ver_res['ruled_out'])}, removed {len(dedupe_res['duplicates_removed'])} duplicate(s)",
                findings_count=len(unique_findings),
            )

            # ── Phase 5: Coverage Audit, SARIF 2.1.0 & Report Assembly ────────
            _set_phase("reporting")
            vuln_skills = [s for s in selected_skills if s.startswith("vulnerabilities/")]
            coord_snap = coordinator.snapshot()
            cov_doc = coverage.build_document(
                carried_vulnerability_skills=vuln_skills,
                agents_snapshot=coord_snap["agents"],
                run_status="completed",
                findings_count=len(unique_findings),
            )
            sarif_doc = build_sarif_report(unique_findings, coverage=cov_doc)
            cvss_scores = [float(f["cvss_score"]) for f in unique_findings if isinstance(f.get("cvss_score"), (int, float))]
            cvss_max = max(cvss_scores) if cvss_scores else 0.0

            coordinator.complete_agent(
                root_id,
                summary=f"Strix assessment complete: {len(unique_findings)} verified findings, max CVSS {cvss_max:.1f}",
                findings_count=len(unique_findings),
            )

            final_payload = {
                "status": "completed",
                "phase": "completed",
                "findings": unique_findings,
                "ruled_out": ver_res["ruled_out"],
                "open_proof_gaps": ver_res["open_proof_gaps"],
                "duplicates_removed": dedupe_res["duplicates_removed"],
                "coverage": cov_doc,
                "sarif": sarif_doc,
                "cvss_max": cvss_max,
            }
            snap = self.store.update_run(run_id, final_payload)
            if snap:
                md = _build_markdown_report(snap)
                self.store.update_run(run_id, {"markdown_report": md}, persist=True)
            self.store.publish_event(
                run_id,
                "completed",
                {
                    "run_id": run_id,
                    "finding_count": len(unique_findings),
                    "cvss_max": cvss_max,
                    "coverage_complete": cov_doc["complete"],
                },
            )
        except asyncio.CancelledError:
            coordinator.stop()
            self.store.update_run(run_id, {"status": "stopped", "phase": "stopped"}, persist=True)
            self.store.publish_event(run_id, "stopped", {"run_id": run_id})
        except Exception as err:
            logger.exception(f"Strix run {run_id} failed: {err}")
            coordinator.complete_agent(root_id, summary=f"Run failed: {err}", status="failed")
            self.store.update_run(run_id, {"status": "failed", "phase": "failed", "error": str(err)}, persist=True)
            self.store.publish_event(run_id, "failed", {"run_id": run_id, "error": str(err)})
        finally:
            self.store.close_stream(run_id)

    async def _derive_threat_model(
        self,
        *,
        tm_store: ThreatModelStore,
        target: str,
        tech_stack: List[str],
        endpoints: List[str],
        has_source: bool,
        author_agent: str,
    ) -> Dict[str, Any]:
        boundaries = [
            "Untrusted Internet Client -> Web / API Edge",
            "Authenticated Session / JWT Boundary -> Privileged Endpoints",
        ]
        if any(t in {"FastAPI", "Django", "SpringBoot", "Next.js"} for t in tech_stack):
            boundaries.append("Application Server -> Database / Internal Services")
        if has_source:
            boundaries.append("Developer / Dependency Supply Chain -> Build & Runtime")

        attack_surface = [{"endpoint": ep, "vector": "HTTP/API"} for ep in endpoints[:15]]
        overview = (
            f"Automated STRIDE threat model for {target}. "
            f"Detected stack: {', '.join(tech_stack) if tech_stack else 'Unknown/Generic'}. "
            f"Mapped {len(attack_surface)} initial surface entries."
        )
        sev_cal = {
            "critical": "Unauthenticated RCE, SQLi data exfiltration, or auth bypass across tenants",
            "high": "Authenticated SQLi/SSRF/IDOR, exposed secrets/.env, or weak JWT signing",
            "medium": "Reflected XSS, open redirect, missing rate-limits, or CSRF",
            "low": "Informational disclosures or missing hardening headers",
        }
        return tm_store.record(
            target=target,
            overview=overview,
            trust_boundaries=boundaries,
            attack_surface=attack_surface,
            severity_calibration=sev_cal,
            author_agent=author_agent,
        )
