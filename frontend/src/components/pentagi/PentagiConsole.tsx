'use client';

import React, { useEffect, useRef, useState } from 'react';
import {
  Brain,
  Download,
  GitBranch,
  Network,
  Pause,
  Play,
  RefreshCw,
  Search,
  ShieldAlert,
  Square,
  Terminal,
} from 'lucide-react';
import {
  controlPentagiFlow,
  getPentagiFlow,
  launchPentagiFlow,
  listPentagiFlows,
  searchPentagiIntel,
  searchPentagiMemory,
  severityColor,
  type PentagiFlowState,
} from '../../lib/api';
import { buildApiUrl } from '../../lib/api-base';

type PgTab = 'subtasks' | 'graph' | 'memory' | 'intel' | 'findings';

const NODE_BADGE: Record<string, string> = {
  target: 'bg-violet-500/20 border-violet-400/40 text-violet-200',
  endpoint: 'bg-cyan-500/20 border-cyan-400/40 text-cyan-200',
  technology: 'bg-blue-500/20 border-blue-400/40 text-blue-200',
  vulnerability: 'bg-red-500/20 border-red-400/40 text-red-200',
  cve: 'bg-amber-500/20 border-amber-400/40 text-amber-200',
  exploit: 'bg-fuchsia-500/20 border-fuchsia-400/40 text-fuchsia-200',
  patch: 'bg-emerald-500/20 border-emerald-400/40 text-emerald-200',
};

export default function PentagiConsole() {
  const [target, setTarget] = useState('https://example.com');
  const [goal, setGoal] = useState('Map attack surface, check dependency CVEs via Sploitus/OSV, and verify auth/injection controls.');
  const [sourceCode, setSourceCode] = useState('');
  const [flow, setFlow] = useState<PentagiFlowState | null>(null);
  const [recentFlows, setRecentFlows] = useState<any[]>([]);
  const [tab, setTab] = useState<PgTab>('subtasks');
  const [launching, setLaunching] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Memory & Intel state
  const [memQuery, setMemQuery] = useState('');
  const [memResults, setMemResults] = useState<any[]>([]);
  const [intelQuery, setIntelQuery] = useState('fastapi');
  const [intelPkg, setIntelPkg] = useState('fastapi');
  const [intelRes, setIntelRes] = useState<{ sploitus: any; osv: any } | null>(null);

  const esRef = useRef<EventSource | null>(null);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    listPentagiFlows().then((r) => setRecentFlows(r.items || [])).catch(() => {});
    searchPentagiMemory('').then((r) => setMemResults(r.items || [])).catch(() => {});
    return () => {
      esRef.current?.close();
      if (pollRef.current) clearInterval(pollRef.current);
    };
  }, []);

  const stopStreams = () => {
    esRef.current?.close();
    esRef.current = null;
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
  };

  const attachStream = (flowId: string) => {
    stopStreams();
    const refresh = async () => {
      try {
        const snap = await getPentagiFlow(flowId);
        setFlow(snap);
        if (['completed', 'failed', 'stopped'].includes(snap.status)) {
          stopStreams();
          listPentagiFlows().then((r) => setRecentFlows(r.items || [])).catch(() => {});
        }
      } catch {
        // ignore transient polling error
      }
    };

    try {
      const es = new EventSource(buildApiUrl(`/pentagi/flows/${flowId}/stream`));
      esRef.current = es;
      ['subtasks', 'subtask_update', 'refiner', 'log', 'completed', 'failed', 'stopped'].forEach((ev) => {
        es.addEventListener(ev, () => void refresh());
      });
      es.onerror = () => {
        es.close();
        esRef.current = null;
      };
    } catch {
      // fallback to polling
    }

    pollRef.current = setInterval(() => void refresh(), 1500);
  };

  const handleLaunch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!target.trim()) return;
    setLaunching(true);
    setErrorMsg(null);
    try {
      const res = await launchPentagiFlow({
        target: target.trim(),
        goal: goal.trim(),
        source_code: sourceCode.trim() || undefined,
      });
      setFlow(res.flow);
      setTab('subtasks');
      attachStream(res.flow_id);
    } catch (err: any) {
      setErrorMsg(err?.message || 'Failed to launch PentAGI Flow.');
    } finally {
      setLaunching(false);
    }
  };

  const handleControl = async (action: 'pause' | 'resume' | 'stop') => {
    if (!flow) return;
    try {
      await controlPentagiFlow(flow.flow_id, action);
      setFlow(await getPentagiFlow(flow.flow_id));
    } catch (err: any) {
      setErrorMsg(err?.message || `Failed to ${action} flow.`);
    }
  };

  const handleMemorySearch = async () => {
    try {
      const res = await searchPentagiMemory(memQuery);
      setMemResults(res.items || []);
    } catch (err: any) {
      setErrorMsg(err?.message || 'Memory search failed.');
    }
  };

  const handleIntelSearch = async () => {
    try {
      const res = await searchPentagiIntel({ query: intelQuery, package: intelPkg || undefined, ecosystem: 'PyPI' });
      setIntelRes(res);
    } catch (err: any) {
      setErrorMsg(err?.message || 'Exploit Intel search failed.');
    }
  };

  const isRunning = flow?.status === 'running' || flow?.status === 'paused';

  return (
    <div className="space-y-6">
      <form onSubmit={handleLaunch} className="glass-card rounded-2xl p-6 border border-cyan-500/25 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-cyan-500/15 border border-cyan-400/30 text-cyan-300 text-xs font-semibold mb-2">
              <Brain className="w-3.5 h-3.5" />
              PENTAGI AUTONOMOUS FLOW • MEMORY • GRAPH • SPLOITUS/OSV
            </div>
            <h2 className="text-2xl font-bold text-white">Goal-Driven PentAGI Flow Orchestrator</h2>
            <p className="text-sm text-gray-400">
              Hierarchical Subtask Generator + Dynamic Refiner + Adviser Pivot + Episodic Vector Memory + Knowledge Graph.
            </p>
          </div>
          {flow && (
            <div className="flex items-center gap-2">
              {flow.status === 'running' && (
                <button type="button" onClick={() => handleControl('pause')} className="inline-flex items-center gap-1.5 rounded-lg border border-amber-400/40 bg-amber-500/10 px-3 py-2 text-xs font-semibold text-amber-300">
                  <Pause className="w-3.5 h-3.5" /> Pause
                </button>
              )}
              {flow.status === 'paused' && (
                <button type="button" onClick={() => handleControl('resume')} className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-400/40 bg-emerald-500/10 px-3 py-2 text-xs font-semibold text-emerald-300">
                  <Play className="w-3.5 h-3.5" /> Resume
                </button>
              )}
              {isRunning && (
                <button type="button" onClick={() => handleControl('stop')} className="inline-flex items-center gap-1.5 rounded-lg border border-red-400/40 bg-red-500/10 px-3 py-2 text-xs font-semibold text-red-300">
                  <Square className="w-3.5 h-3.5" /> Stop
                </button>
              )}
              {flow.status === 'completed' && (
                <a
                  href={buildApiUrl(`/pentagi/flows/${flow.flow_id}/sarif`)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-400/40 bg-cyan-500/15 px-3 py-2 text-xs font-semibold text-cyan-200"
                >
                  <Download className="w-3.5 h-3.5" /> SARIF 2.1.0
                </a>
              )}
            </div>
          )}
        </div>

        <div className="grid md:grid-cols-12 gap-3">
          <div className="md:col-span-4">
            <label className="block text-xs text-gray-400 mb-1">Target URL or Repo</label>
            <input
              type="text"
              value={target}
              onChange={(e) => setTarget(e.target.value)}
              className="w-full rounded-xl bg-black/40 border border-white/15 px-3 py-2.5 text-sm text-white focus:border-cyan-400 focus:outline-none"
            />
          </div>
          <div className="md:col-span-6">
            <label className="block text-xs text-gray-400 mb-1">Natural-Language Penetration Testing Goal</label>
            <input
              type="text"
              value={goal}
              onChange={(e) => setGoal(e.target.value)}
              className="w-full rounded-xl bg-black/40 border border-white/15 px-3 py-2.5 text-sm text-white focus:border-cyan-400 focus:outline-none"
            />
          </div>
          <div className="md:col-span-2 flex items-end">
            <button
              type="submit"
              disabled={launching}
              className="w-full inline-flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-cyan-600 to-violet-600 px-4 py-2.5 text-sm font-semibold text-white hover:opacity-95 disabled:opacity-50"
            >
              {launching ? <RefreshCw className="w-4 h-4 animate-spin" /> : <Play className="w-4 h-4" />}
              Run Flow
            </button>
          </div>
        </div>

        <textarea
          rows={2}
          value={sourceCode}
          onChange={(e) => setSourceCode(e.target.value)}
          placeholder="Optional: paste requirements.txt, package.json, or source code for OSV.dev dependency CVE lookup + whitebox SAST..."
          className="w-full rounded-xl bg-black/45 border border-white/15 p-3 text-xs font-mono text-gray-200 focus:border-cyan-400 focus:outline-none"
        />

        {errorMsg && (
          <div className="rounded-xl border border-red-400/40 bg-red-500/10 px-4 py-2 text-xs text-red-300">
            {errorMsg}
          </div>
        )}
      </form>

      {/* Navigation Tabs (always accessible for Memory & Exploit Intel) */}
      <div className="flex flex-wrap gap-2 border-b border-white/10 pb-2">
        {(
          [
            ['subtasks', 'Subtasks, Refiner & Logs', GitBranch],
            ['graph', `Knowledge Graph (${flow?.knowledge_graph?.summary?.node_count || 0})`, Network],
            ['findings', `Verified Findings (${flow?.findings?.length || 0})`, ShieldAlert],
            ['memory', 'Episodic Memory (Memorist)', Brain],
            ['intel', 'Sploitus & OSV Exploit Intel', Search],
          ] as const
        ).map(([id, label, Icon]) => (
          <button
            key={id}
            type="button"
            onClick={() => setTab(id)}
            className={`inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-semibold transition ${
              tab === id ? 'bg-cyan-600/30 border border-cyan-400/50 text-white' : 'bg-white/5 text-gray-400 hover:text-white'
            }`}
          >
            <Icon className="w-3.5 h-3.5" />
            {label}
          </button>
        ))}
      </div>

      {tab === 'subtasks' && (
        <div className="grid lg:grid-cols-2 gap-4">
          <div className="glass-card rounded-2xl p-5 space-y-3">
            <h3 className="text-sm font-semibold text-white">Adaptive Subtask Queue ({flow?.status || 'idle'})</h3>
            {!flow ? (
              <div className="text-xs text-gray-400">
                Launch a Flow above or select a recent run: {recentFlows.slice(0, 3).map((r) => (
                  <button
                    key={r.flow_id}
                    type="button"
                    onClick={async () => setFlow(await getPentagiFlow(r.flow_id))}
                    className="ml-2 underline text-cyan-300"
                  >
                    {r.target}
                  </button>
                ))}
              </div>
            ) : (
              <div className="space-y-2.5">
                {flow.subtasks.map((st) => (
                  <div key={st.id} className="rounded-xl border border-white/10 bg-black/35 p-3">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-sm font-semibold text-white">{st.title}</span>
                      <span className="text-[11px] font-mono px-2 py-0.5 rounded-full bg-white/10 text-cyan-300">
                        {st.status}
                      </span>
                    </div>
                    <div className="text-[11px] text-violet-300 mt-0.5">{st.agent}</div>
                    {st.result && <div className="text-xs text-gray-300 mt-1">{st.result}</div>}
                  </div>
                ))}
                {flow.refiner_events?.length > 0 && (
                  <div className="rounded-xl border border-amber-400/30 bg-amber-500/10 p-3 text-xs text-amber-200">
                    <strong>Dynamic Refiner Pivot:</strong> {flow.refiner_events[0].reason}
                  </div>
                )}
              </div>
            )}
          </div>

          <div className="glass-card rounded-2xl p-5 space-y-3">
            <h3 className="text-sm font-semibold text-white flex items-center gap-2">
              <Terminal className="w-4 h-4 text-cyan-400" /> Live Flow Telemetry
            </h3>
            <div className="rounded-xl bg-black/60 border border-white/10 p-3 font-mono text-xs max-h-[380px] overflow-y-auto space-y-1.5">
              {(flow?.logs || []).map((lg, i) => (
                <div key={i} className="text-gray-300">
                  <span className="text-gray-500">[{lg.timestamp?.slice(11, 19)}]</span>{' '}
                  <span className="text-cyan-300">[{lg.agent}]</span> {lg.message}
                </div>
              ))}
              {(!flow || flow.logs.length === 0) && <div className="text-gray-500">No flow logs yet.</div>}
            </div>
          </div>
        </div>
      )}

      {tab === 'graph' && (
        <div className="glass-card rounded-2xl p-5 space-y-4">
          {!flow ? (
            <div className="text-sm text-gray-400">Run a PentAGI flow to populate the Attack Knowledge Graph.</div>
          ) : (
            <>
              <div className="flex flex-wrap gap-2">
                {flow.knowledge_graph.nodes.map((n) => (
                  <span key={n.id} className={`px-3 py-1 rounded-full text-xs border ${NODE_BADGE[n.type] || NODE_BADGE.target}`}>
                    <strong className="uppercase">{n.type}:</strong> {n.label}
                  </span>
                ))}
              </div>
              <div className="space-y-1 text-xs font-mono text-gray-300 bg-black/45 p-4 rounded-xl border border-white/10 max-h-72 overflow-y-auto">
                {flow.knowledge_graph.edges.map((e, idx) => (
                  <div key={idx}>
                    {e.source} <span className="text-cyan-400">--[{e.relation}]--&gt;</span> {e.target}
                  </div>
                ))}
              </div>
            </>
          )}
        </div>
      )}

      {tab === 'findings' && (
        <div className="space-y-3">
          {(flow?.findings || []).length === 0 ? (
            <div className="glass-card rounded-2xl p-6 text-sm text-gray-400">No verified findings in this flow yet.</div>
          ) : (
            flow!.findings.map((f) => (
              <div key={f.id} className="glass-card rounded-2xl p-5 space-y-2 border border-white/10">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-white">{f.title || f.finding_type}</span>
                  <span className={`px-2.5 py-0.5 rounded-full text-xs border ${severityColor(f.severity)}`}>
                    {f.severity.toUpperCase()} {f.cvss_score ? `(${f.cvss_score.toFixed(1)})` : ''}
                  </span>
                </div>
                <p className="text-xs text-gray-300">{f.evidence}</p>
                {f.patch_code && (
                  <pre className="text-xs bg-black/60 p-3 rounded-xl text-emerald-300 overflow-x-auto">{f.patch_code}</pre>
                )}
              </div>
            ))
          )}
        </div>
      )}

      {tab === 'memory' && (
        <div className="glass-card rounded-2xl p-5 space-y-4">
          <div className="flex gap-2">
            <input
              type="text"
              value={memQuery}
              onChange={(e) => setMemQuery(e.target.value)}
              placeholder="Search Episodic Vector Memory (e.g. jwt, ssrf, cors, fastapi)..."
              className="flex-1 rounded-xl bg-black/45 border border-white/15 px-3 py-2 text-sm text-white focus:border-cyan-400 focus:outline-none"
            />
            <button type="button" onClick={handleMemorySearch} className="rounded-xl bg-cyan-600/30 border border-cyan-400/40 px-4 py-2 text-xs font-semibold text-white">
              Search Memory
            </button>
          </div>
          <div className="space-y-2.5">
            {memResults.map((m) => (
              <div key={m.id} className="rounded-xl border border-white/10 bg-black/35 p-3.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-semibold text-cyan-300">[{m.kind?.toUpperCase()}] {m.title}</span>
                  {typeof m.score === 'number' && <span className="text-gray-400 font-mono">sim={m.score}</span>}
                </div>
                <p className="text-xs text-gray-300 mt-1">{m.content}</p>
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === 'intel' && (
        <div className="glass-card rounded-2xl p-5 space-y-4">
          <div className="grid md:grid-cols-12 gap-2">
            <input
              type="text"
              value={intelQuery}
              onChange={(e) => setIntelQuery(e.target.value)}
              placeholder="Sploitus exploit query (e.g. nextjs, openssl, jwt)"
              className="md:col-span-5 rounded-xl bg-black/45 border border-white/15 px-3 py-2 text-sm text-white"
            />
            <input
              type="text"
              value={intelPkg}
              onChange={(e) => setIntelPkg(e.target.value)}
              placeholder="Optional PyPI package for OSV.dev (e.g. fastapi)"
              className="md:col-span-5 rounded-xl bg-black/45 border border-white/15 px-3 py-2 text-sm text-white"
            />
            <button type="button" onClick={handleIntelSearch} className="md:col-span-2 rounded-xl bg-violet-600/40 border border-violet-400/40 px-4 py-2 text-xs font-semibold text-white">
              Query Intel
            </button>
          </div>
          {intelRes && (
            <div className="grid md:grid-cols-2 gap-4 text-xs">
              <div className="rounded-xl bg-black/40 border border-white/10 p-4 space-y-2">
                <div className="font-semibold text-fuchsia-300">Sploitus Exploits ({intelRes.sploitus?.exploits?.length || 0})</div>
                {(intelRes.sploitus?.exploits || []).map((e: any, i: number) => (
                  <div key={i} className="border-b border-white/5 pb-1.5 text-gray-300">
                    <div>{e.title}</div>
                    {e.href && <div className="text-cyan-400 truncate">{e.href}</div>}
                  </div>
                ))}
                {intelRes.sploitus?.error && <div className="text-amber-300">{intelRes.sploitus.error}</div>}
              </div>
              <div className="rounded-xl bg-black/40 border border-white/10 p-4 space-y-2">
                <div className="font-semibold text-amber-300">OSV.dev Advisories ({intelRes.osv?.vulns?.length || 0})</div>
                {(intelRes.osv?.vulns || []).map((v: any, i: number) => (
                  <div key={i} className="border-b border-white/5 pb-1.5 text-gray-300">
                    <div className="font-mono text-amber-200">{v.id}</div>
                    <div>{v.summary}</div>
                  </div>
                ))}
                {intelRes.osv?.error && <div className="text-amber-300">{intelRes.osv.error}</div>}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
