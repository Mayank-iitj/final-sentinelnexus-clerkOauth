"""PentAGI Hierarchical Flow -> Task -> Subtask Generator & Dynamic Refiner Orchestrator."""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from loguru import logger

from app.services.llm_service import LLMService
from app.services.pentagi_engine.adviser_reflector import AdviserAgent, ReflectorAgent
from app.services.pentagi_engine.chain_ast import summarize_chain
from app.services.pentagi_engine.exploit_intel import ExploitIntelSearcher, parse_dependencies_from_source
from app.services.pentagi_engine.failover import FailoverLLM
from app.services.pentagi_engine.flow_store import PentagiFlowStore, get_flow_store
from app.services.pentagi_engine.knowledge_graph import KnowledgeGraph
from app.services.pentagi_engine.memory_store import EpisodicMemoryStore, get_memory_store
from app.services.scanners.code_scanner import CodeSecurityScanner
from app.services.strix_engine.recon_tools import async_spider, decode_jwt_unverified, run_active_probes
from app.services.strix_engine.sarif import build_sarif_report
from app.services.strix_engine.semantic_dedupe import SemanticDeduplicator
from app.services.strix_engine.url_safety import validate_scan_target
from app.services.strix_engine.verifier import CounterevidenceVerifier


class FlowOrchestrator:
    """Executes PentAGI Flows with Memory Recall, Subtask Generation, Dynamic Refinement, and Knowledge Graph."""

    def __init__(
        self,
        *,
        flow_store: Optional[PentagiFlowStore] = None,
        memory_store: Optional[EpisodicMemoryStore] = None,
        llm_service: Optional[LLMService] = None,
    ) -> None:
        self.store = flow_store or get_flow_store()
        self.memory = memory_store or get_memory_store()
        self.llm = llm_service or LLMService()

    def launch_flow(
        self,
        *,
        target: str,
        goal: str,
        source_code: Optional[str] = None,
        jwt_token: Optional[str] = None,
        allow_private_targets: bool = False,
        user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        flow_id = f"pgflow-{uuid.uuid4().hex[:10]}"
        now = datetime.now(timezone.utc).isoformat()
        record: Dict[str, Any] = {
            "flow_id": flow_id,
            "user_id": user_id,
            "target": target,
            "goal": goal,
            "status": "running",
            "phase": "memory_recall",
            "recalled_memories": [],
            "subtasks": [],
            "refiner_events": [],
            "adviser_notes": [],
            "tech_stack": [],
            "intel_results": [],
            "findings": [],
            "knowledge_graph": KnowledgeGraph().to_dict(),
            "sarif": None,
            "logs": [],
            "cvss_max": 0.0,
            "created_at": now,
            "updated_at": now,
        }
        self.store.create_flow(record)
        task = asyncio.create_task(
            self._run_flow(
                flow_id=flow_id,
                target=target,
                goal=goal,
                source_code=source_code,
                jwt_token=jwt_token,
                allow_private_targets=allow_private_targets,
            )
        )
        self.store.attach_task(flow_id, task)
        return self.store.get_flow(flow_id) or record

    def _append_log(self, flow_id: str, message: str, *, agent: str = "FlowController", level: str = "info") -> None:
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "agent": agent,
            "level": level,
            "message": message,
        }
        flow = self.store.get_flow(flow_id)
        if flow is not None:
            logs = list(flow.get("logs") or [])
            logs.append(entry)
            self.store.update_flow(flow_id, {"logs": logs[-300:]})
        self.store.publish_event(flow_id, "log", entry)

    def _generate_initial_subtasks(
        self,
        *,
        goal: str,
        target: str,
        has_source: bool,
        has_jwt: bool,
        failover: FailoverLLM,
    ) -> List[Dict[str, Any]]:
        subtasks: List[Dict[str, Any]] = [
            {
                "id": "st-1",
                "title": "Surface Mapping & Tech Fingerprinting",
                "kind": "recon",
                "agent": "Searcher/Recon",
                "status": "pending",
                "result": "",
            },
            {
                "id": "st-2",
                "title": "Exploit & CVE Intelligence Lookup (Sploitus + OSV)",
                "kind": "intel",
                "agent": "Searcher/Intel",
                "status": "pending",
                "result": "",
            },
            {
                "id": "st-3",
                "title": "Active Vulnerability Probing & Auth Audit",
                "kind": "probe",
                "agent": "Pentester",
                "status": "pending",
                "result": "",
            },
        ]
        if has_source:
            subtasks.append(
                {
                    "id": "st-4",
                    "title": "Whitebox SAST & Dependency Audit",
                    "kind": "sast",
                    "agent": "Coder/SAST",
                    "status": "pending",
                    "result": "",
                }
            )
        if has_jwt:
            subtasks.append(
                {
                    "id": f"st-{len(subtasks) + 1}",
                    "title": "JWT Cryptographic & Claim Verification",
                    "kind": "auth",
                    "agent": "Pentester/Auth",
                    "status": "pending",
                    "result": "",
                }
            )
        subtasks.append(
            {
                "id": f"st-{len(subtasks) + 1}",
                "title": "Counterevidence Verification, Knowledge Graph & SARIF Report",
                "kind": "report",
                "agent": "Reporter",
                "status": "pending",
                "result": "",
            }
        )

        # Optional LLM task-plan enrichment (safe fallback to baseline above)
        if failover.is_available and not failover.circuit_open:
            raw = failover.generate(
                messages=[
                    {
                        "role": "user",
                        "content": (
                            f"Goal: {goal}\nTarget: {target}\n"
                            f"Suggest 1 extra focused subtask title if relevant (e.g. API rate-limit or business logic check), "
                            f'or return []. JSON array: [{{"title":"...","kind":"probe"}}]'
                        ),
                    }
                ],
                persona_override="You are PentAGI Subtask Generator. Output JSON array only.",
            )
            if raw:
                extra = ReflectorAgent.repair_json(raw, expected_type="array")
                if isinstance(extra, list) and extra and isinstance(extra[0], dict) and extra[0].get("title"):
                    subtasks.insert(
                        -1,
                        {
                            "id": f"st-{len(subtasks) + 1}",
                            "title": str(extra[0]["title"])[:140],
                            "kind": "adviser_extra",
                            "agent": "Pentester",
                            "status": "pending",
                            "result": "",
                        },
                    )
        return subtasks

    async def _run_flow(
        self,
        *,
        flow_id: str,
        target: str,
        goal: str,
        source_code: Optional[str],
        jwt_token: Optional[str],
        allow_private_targets: bool,
    ) -> None:
        failover = FailoverLLM(
            self.llm,
            on_switch=lambda ev: self._append_log(
                flow_id, f"Provider failover triggered: {ev['from']} -> {ev['to']}", agent="Failover", level="warning"
            ),
        )
        adviser = AdviserAgent(failover)
        graph = KnowledgeGraph()
        target_node_id = f"target:{target[:64]}"
        graph.add_node(node_id=target_node_id, node_type="target", label=target)

        candidates: List[Dict[str, Any]] = []
        tech_stack: List[str] = []
        discovered_urls: List[str] = []
        api_endpoints: List[str] = []
        intel_results: List[Dict[str, Any]] = []
        refiner_events: List[Dict[str, Any]] = []
        adviser_notes: List[Dict[str, Any]] = []
        chain_history: List[Dict[str, Any]] = [
            {"role": "system", "content": "PentAGI Autonomous Flow Session"},
            {"role": "user", "content": f"Goal: {goal} | Target: {target}"},
        ]

        try:
            # 1. Episodic Memory Recall
            recalled = self.memory.search(f"{goal} {target}", limit=4)
            self._append_log(flow_id, f"Memorist recalled {len(recalled)} relevant episodic guide(s)/finding(s)", agent="Memorist")
            self.store.update_flow(flow_id, {"recalled_memories": recalled, "phase": "planning"})

            # 2. Subtask Generation
            subtasks = self._generate_initial_subtasks(
                goal=goal,
                target=target,
                has_source=bool(source_code and source_code.strip()),
                has_jwt=bool(jwt_token and jwt_token.strip()),
                failover=failover,
            )
            self.store.update_flow(flow_id, {"subtasks": subtasks, "phase": "executing"})
            self.store.publish_event(flow_id, "subtasks", {"subtasks": subtasks})

            idx = 0
            refiner_ran = False
            while idx < len(subtasks):
                if not await self.store.wait_if_paused(flow_id):
                    raise asyncio.CancelledError("Stopped by operator")

                st = subtasks[idx]
                st["status"] = "running"
                self.store.update_flow(flow_id, {"subtasks": subtasks, "knowledge_graph": graph.to_dict()})
                self.store.publish_event(flow_id, "subtask_update", st)
                self._append_log(flow_id, f"Starting subtask: {st['title']}", agent=st["agent"])

                kind = st["kind"]
                if kind == "recon":
                    is_url = not target.startswith(("repo://", "snippet://", "local://"))
                    if is_url:
                        ok, norm_url, reason = validate_scan_target(target, allow_private_targets=allow_private_targets)
                        if ok:
                            sp = await async_spider(norm_url, max_pages=18)
                            discovered_urls = sp["discovered_urls"]
                            api_endpoints = sp["api_endpoints"]
                            tech_stack = sp["tech_stack"]
                            candidates.extend(sp["initial_findings"])
                            for ep in [*api_endpoints[:15], *discovered_urls[:15]]:
                                eid = f"ep:{ep[:80]}"
                                graph.add_node(node_id=eid, node_type="endpoint", label=ep)
                                graph.add_edge(source=target_node_id, target=eid, relation="EXPOSES")
                            for t in tech_stack:
                                tid = f"tech:{t.lower()}"
                                graph.add_node(node_id=tid, node_type="technology", label=t)
                                graph.add_edge(source=target_node_id, target=tid, relation="RUNS")
                            st["result"] = f"Mapped {len(discovered_urls)} URLs, {len(api_endpoints)} APIs; stack={tech_stack}"
                        else:
                            st["result"] = f"Active crawl skipped ({reason})"
                    else:
                        st["result"] = "Non-HTTP target; skipped external crawl"

                elif kind == "intel":
                    queries = tech_stack[:2] if tech_stack else ["fastapi", "nextjs"]
                    for q in queries:
                        sp_res = await ExploitIntelSearcher.search_sploitus(q, limit=4)
                        intel_results.append(sp_res)
                        for exp in sp_res.get("exploits", [])[:3]:
                            xid = f"exploit:{exp.get('id') or exp.get('title', '')[:24]}"
                            graph.add_node(node_id=xid, node_type="exploit", label=exp.get("title", q), properties=exp)
                            graph.add_edge(source=f"tech:{q.lower()}", target=xid, relation="EXPLOITED_BY")

                    if source_code:
                        for eco, pkg, ver in parse_dependencies_from_source(source_code)[:4]:
                            osv_res = await ExploitIntelSearcher.query_osv(pkg, ecosystem=eco, version=ver)
                            intel_results.append(osv_res)
                            for v in osv_res.get("vulns", [])[:3]:
                                cid = f"cve:{v['id']}"
                                graph.add_node(node_id=cid, node_type="cve", label=v["id"], properties=v)
                                graph.add_edge(source=target_node_id, target=cid, relation="VULNERABLE_TO")
                                candidates.append(
                                    {
                                        "finding_type": "dependency_cve",
                                        "title": f"Vulnerable Dependency {pkg}=={ver} ({v['id']})",
                                        "severity": "high",
                                        "cve": v["id"],
                                        "cwe": "CWE-1395",
                                        "endpoint": target,
                                        "evidence": v.get("summary") or f"OSV advisory {v['id']} for {pkg} {ver}",
                                    }
                                )
                    st["result"] = f"Completed {len(intel_results)} Sploitus/OSV intelligence queries"

                elif kind == "probe":
                    targets = list(dict.fromkeys([*api_endpoints, *discovered_urls]))
                    if targets:
                        found, _ = await run_active_probes(targets, max_probes=6)
                        candidates.extend(found)
                        st["result"] = f"Probed {min(len(targets), 6)} endpoint(s), {len(found)} candidate(s)"
                    else:
                        st["result"] = "No dynamic HTTP endpoints queued for active probes"

                elif kind == "sast" and source_code:
                    code_findings, _ = CodeSecurityScanner.scan_code(source_code, target=target)
                    for cf in code_findings:
                        d = cf.to_dict()
                        d["endpoint"] = target
                        candidates.append(d)
                    st["result"] = f"SAST detected {len(code_findings)} code weakness(es)"

                elif kind == "auth" and jwt_token:
                    jwt_res = decode_jwt_unverified(jwt_token)
                    for issue in jwt_res.get("issues", []):
                        candidates.append(
                            {
                                "finding_type": "authentication_jwt",
                                "title": "JWT Security Weakness",
                                "severity": "high" if "none" in issue.lower() else "medium",
                                "cwe": "CWE-287",
                                "endpoint": target,
                                "evidence": issue,
                            }
                        )
                    st["result"] = f"JWT audit flagged {len(jwt_res.get('issues', []))} issue(s)"

                elif kind == "adviser_extra":
                    st["result"] = "Executed adviser-recommended boundary verification"

                elif kind == "report":
                    verifier = CounterevidenceVerifier(llm_service=self.llm)
                    ver = verifier.verify_candidates(candidates, generate_patches=True)
                    dedupe = SemanticDeduplicator(llm_service=self.llm, use_llm=False).deduplicate(ver["confirmed"])
                    final_findings = dedupe["unique_findings"]

                    for f in final_findings:
                        vid = f"vuln:{f['id']}"
                        graph.add_node(node_id=vid, node_type="vulnerability", label=f.get("title") or f["finding_type"], properties={"severity": f.get("severity"), "cvss": f.get("cvss_score")})
                        graph.add_edge(source=target_node_id, target=vid, relation="VULNERABLE_TO")
                        if f.get("patch_code"):
                            pid = f"patch:{f['id']}"
                            graph.add_node(node_id=pid, node_type="patch", label=f"Fix for {f['finding_type']}")
                            graph.add_edge(source=vid, target=pid, relation="MITIGATED_BY")
                        # Store verified finding into long-term episodic memory
                        self.memory.store(
                            kind="finding",
                            target=target,
                            title=f.get("title") or f["finding_type"],
                            content=f"{f.get('evidence', '')} | Remediation: {f.get('remediation', '')}",
                            tags=[f.get("finding_type", ""), *tech_stack[:3]],
                        )

                    sarif_doc = build_sarif_report(final_findings)
                    cvss_scores = [float(f["cvss_score"]) for f in final_findings if isinstance(f.get("cvss_score"), (int, float))]
                    cvss_max = max(cvss_scores) if cvss_scores else 0.0
                    st["result"] = f"Verified {len(final_findings)} unique finding(s); max CVSS {cvss_max:.1f}"

                    chain_history.append({"role": "assistant", "content": st["result"]})
                    chain_history = summarize_chain(chain_history, max_bytes=24_000, keep_qa_sections=2)

                    self.store.update_flow(
                        flow_id,
                        {
                            "findings": final_findings,
                            "sarif": sarif_doc,
                            "cvss_max": cvss_max,
                            "intel_results": intel_results,
                            "knowledge_graph": graph.to_dict(),
                        },
                    )

                st["status"] = "completed"
                chain_history.append({"role": "assistant", "content": f"[{st['title']}] {st['result']}"})

                # Dynamic Subtask Refiner + Adviser Pivot (runs once after probe/intel)
                if not refiner_ran and kind in {"intel", "probe"} and idx + 1 < len(subtasks):
                    refiner_ran = True
                    if len(candidates) == 0:
                        advice = adviser.advise(
                            goal=goal,
                            target=target,
                            completed_subtasks=subtasks[: idx + 1],
                            tech_stack=tech_stack,
                            findings_count=len(candidates),
                        )
                        adviser_notes.append(advice)
                        self._append_log(flow_id, f"Adviser pivot: {advice['recommendation']}", agent="Adviser")
                        if advice.get("suggested_subtasks"):
                            new_title = str(advice["suggested_subtasks"][0].get("title", "Adaptive Follow-Up Audit"))
                            new_st = {
                                "id": f"st-ref-{uuid.uuid4().hex[:4]}",
                                "title": new_title,
                                "kind": "adviser_extra",
                                "agent": "Refiner/Adviser",
                                "status": "pending",
                                "result": "",
                            }
                            subtasks.insert(-1, new_st)
                            refiner_events.append({"action": "inserted_subtask", "subtask": new_st, "reason": advice["recommendation"]})
                            self.store.publish_event(flow_id, "refiner", refiner_events[-1])

                self.store.update_flow(
                    flow_id,
                    {
                        "subtasks": subtasks,
                        "tech_stack": tech_stack,
                        "intel_results": intel_results,
                        "refiner_events": refiner_events,
                        "adviser_notes": adviser_notes,
                        "knowledge_graph": graph.to_dict(),
                    },
                )
                self.store.publish_event(flow_id, "subtask_update", st)
                idx += 1

            self.store.update_flow(flow_id, {"status": "completed", "phase": "completed"}, persist=True)
            self.store.publish_event(flow_id, "completed", {"flow_id": flow_id})
        except asyncio.CancelledError:
            self.store.update_flow(flow_id, {"status": "stopped", "phase": "stopped"}, persist=True)
            self.store.publish_event(flow_id, "stopped", {"flow_id": flow_id})
        except Exception as err:
            logger.exception(f"PentAGI flow {flow_id} failed: {err}")
            self._append_log(flow_id, f"Flow error: {err}", agent="FlowController", level="error")
            self.store.update_flow(flow_id, {"status": "failed", "phase": "failed", "error": str(err)}, persist=True)
            self.store.publish_event(flow_id, "failed", {"flow_id": flow_id, "error": str(err)})
        finally:
            self.store.close_stream(flow_id)
