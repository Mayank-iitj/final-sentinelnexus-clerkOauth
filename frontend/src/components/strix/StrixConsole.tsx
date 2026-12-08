'use client';

import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  Bot,
  CheckCircle2,
  Code2,
  Download,
  FileCode,
  KeyRound,
  Layers,
  Pause,
  Play,
  RefreshCw,
  Shield,
  ShieldAlert,
  Square,
  Terminal,
} from 'lucide-react';
import {
  analyzeStrixJwt,
  controlStrixRun,
  getStrixRun,
  getStrixSkills,
  launchStrixRun,
  listStrixRuns,
  severityColor,
  type StrixRunState,
  type StrixSkillsCatalog,
} from '../../lib/api';
import { buildApiUrl } from '../../lib/api-base';

type ConsoleTab = 'graph' | 'findings' | 'threat_model' | 'coverage' | 'history';

const STATUS_BADGE: Record<string, string> = {
  running: 'bg-cyan-500/15 text-cyan-300 border-cyan-400/40',
  completed: 'bg-emerald-500/15 text-emerald-300 border-emerald-400/40',
  paused: 'bg-amber-500/15 text-amber-300 border-amber-400/40',
  stopped: 'bg-gray-500/20 text-gray-300 border-gray-400/30',
  failed: 'bg-red-500/15 text-red-300 border-red-400/40',
};

export default function StrixConsole() {
  const [target, setTarget] = useState('https://example.com');
  const [scanMode, setScanMode] = useState<'quick' | 'standard' | 'deep' | 'diff'>('standard');
  const [sourceCode, setSourceCode] = useState('');
  const [jwtToken, setJwtToken] = useState('');
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [selectedSkills, setSelectedSkills] = useState<string[]>([]);
  const [catalog, setCatalog] = useState<StrixSkillsCatalog | null>(null);

  const [activeRun, setActiveRun] = useState<StrixRunState | null>(null);
  const [recentRuns, setRecentRuns] = useState<any[]>([]);
  const [liveEvents, setLiveEvents] = useState<Array<{ event: string; timestamp: string; data: any }>>([]);
  const [activeTab, setActiveTab] = useState<ConsoleTab>('graph');
  const [launching, setLaunching] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [jwtResult, setJwtResult] = useState<{ valid_structure: boolean; header?: any; payload?: any; issues: string[] } | null>(null);

  const eventSourceRef = useRef<EventSource | null>(null);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    getStrixSkills()
      .then((res) => setCatalog(res))
      .catch(() => {});
    listStrixRuns()
      .then((res) => setRecentRuns(res.items || []))
      .catch(() => {});

    return () => {
      eventSourceRef.current?.close();
      if (pollRef.current) clearInterval(pollRef.current);
    };
  }, []);

  const stopSubscriptions = () => {
    if (eventSourceRef.current) {
      eventSourceRef.current.close();
      eventSourceRef.current = null;
    }
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
  };

  const attachRealtimeStream = (runId: string) => {
    stopSubscriptions();
    setLiveEvents([]);

    const refreshSnapshot = async () => {
      try {
        const snap = await getStrixRun(runId);
        setActiveRun(snap);
        if (['completed', 'failed', 'stopped'].includes(snap.status)) {
          stopSubscriptions();
          listStrixRuns().then((r) => setRecentRuns(r.items || [])).catch(() => {});
        }
      } catch {
        // ignore transient poll errors
      }
    };

    try {
      const es = new EventSource(buildApiUrl(`/strix/runs/${runId}/stream`));
      eventSourceRef.current = es;

      const handleEvent = (ev: MessageEvent) => {
        try {
          const parsed = JSON.parse(ev.data);
          setLiveEvents((prev) => [...prev.slice(-140), parsed]);
        } catch {
          // ignore parse issues
        }
        void refreshSnapshot();
      };

      ['agent_update', 'phase', 'log', 'note', 'test_object', 'completed', 'failed', 'stopped'].forEach((evName) => {
        es.addEventListener(evName, handleEvent);
      });

      es.onerror = () => {
        es.close();
        eventSourceRef.current = null;
      };
    } catch {
      // Fallback to polling if EventSource fails
    }

    pollRef.current = setInterval(() => {
      void refreshSnapshot();
    }, 1500);
  };

  const handleLaunch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!target.trim()) return;
    setLaunching(true);
    setErrorMsg(null);
    try {
      const res = await launchStrixRun({
        target: target.trim(),
        scan_mode: scanMode,
        source_code: sourceCode.trim() || undefined,
        requested_skills: selectedSkills.length > 0 ? selectedSkills : undefined,
        jwt_token: jwtToken.trim() || undefined,
      });
      setActiveRun(res.run);
      setActiveTab('graph');
      attachRealtimeStream(res.run_id);
    } catch (err: any) {
      setErrorMsg(err?.message || 'Failed to launch Strix autonomous pentest.');
    } finally {
      setLaunching(false);
    }
  };

  const handleControl = async (action: 'pause' | 'resume' | 'stop') => {
    if (!activeRun) return;
    try {
      await controlStrixRun(activeRun.run_id, action);
      const snap = await getStrixRun(activeRun.run_id);
      setActiveRun(snap);
    } catch (err: any) {
      setErrorMsg(err?.message || `Failed to ${action} run.`);
    }
  };

  const handleJwtCheck = async () => {
    if (!jwtToken.trim()) return;
    setErrorMsg(null);
    try {
      const res = await analyzeStrixJwt(jwtToken.trim());
      setJwtResult(res);
    } catch (err: any) {
      setErrorMsg(err?.message || 'JWT analysis failed.');
    }
  };

  const toggleSkill = (key: string) => {
    setSelectedSkills((prev) => (prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]));
  };

  const selectableVulns = useMemo(() => catalog?.categories?.vulnerabilities || [], [catalog]);
  const selectableFrameworks = useMemo(
    () => [...(catalog?.categories?.frameworks || []), ...(catalog?.categories?.protocols || []), ...(catalog?.categories?.cloud || [])],
    [catalog]
  );

  const isRunning = activeRun?.status === 'running' || activeRun?.status === 'paused';

  return (
    <div className="space-y-6">
      {/* Launch Panel */}
      <form onSubmit={handleLaunch} className="glass-card rounded-2xl p-6 border border-violet-500/25">
        <div className="flex flex-wrap items-center justify-between gap-4 mb-5">
          <div>
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-emerald-500/15 border border-emerald-400/30 text-emerald-300 text-xs font-semibold mb-2">
              <span className="h-2 w-2 rounded-full bg-emerald-400 animate-pulse" />
              STRIX AUTONOMOUS ENGINE • {catalog ? `${catalog.total} PLAYBOOKS LOADED` : 'READY'}
            </div>
            <h2 className="text-2xl font-bold text-white">Real-Time Multi-Agent Pentest Console</h2>
            <p className="text-sm text-gray-400">
              Executes Recon, Threat Modeling, Parallel Injection/Auth/SAST Agents, Counterevidence Verification, Coverage Auditing &amp; SARIF 2.1.0.
            </p>
          </div>
          {activeRun && (
            <div className="flex items-center gap-2">
              {activeRun.status === 'running' && (
                <button type="button" onClick={() => handleControl('pause')} className="inline-flex items-center gap-1.5 rounded-lg border border-amber-400/40 bg-amber-500/10 px-3 py-2 text-xs font-semibold text-amber-300 hover:bg-amber-500/20">
                  <Pause className="w-3.5 h-3.5" /> Pause
                </button>
              )}
              {activeRun.status === 'paused' && (
                <button type="button" onClick={() => handleControl('resume')} className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-400/40 bg-emerald-500/10 px-3 py-2 text-xs font-semibold text-emerald-300 hover:bg-emerald-500/20">
                  <Play className="w-3.5 h-3.5" /> Resume
                </button>
              )}
              {isRunning && (
                <button type="button" onClick={() => handleControl('stop')} className="inline-flex items-center gap-1.5 rounded-lg border border-red-400/40 bg-red-500/10 px-3 py-2 text-xs font-semibold text-red-300 hover:bg-red-500/20">
                  <Square className="w-3.5 h-3.5" /> Stop
                </button>
              )}
              {activeRun.status === 'completed' && (
                <>
                  <a
                    href={buildApiUrl(`/strix/runs/${activeRun.run_id}/sarif`)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-violet-400/40 bg-violet-500/15 px-3 py-2 text-xs font-semibold text-violet-200 hover:bg-violet-500/25"
                  >
                    <Download className="w-3.5 h-3.5" /> SARIF 2.1.0
                  </a>
                  <a
                    href={buildApiUrl(`/strix/runs/${activeRun.run_id}/report`)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-white/20 bg-white/5 px-3 py-2 text-xs font-semibold text-gray-200 hover:bg-white/10"
                  >
                    <Download className="w-3.5 h-3.5" /> Markdown
                  </a>
                </>
              )}
            </div>
          )}
        </div>

        <div className="grid md:grid-cols-12 gap-3">
          <div className="md:col-span-6">
            <label className="block text-xs text-gray-400 mb-1">Target URL or Repository Identifier</label>
            <input
              type="text"
              value={target}
              onChange={(e) => setTarget(e.target.value)}
              placeholder="https://app.example.com or repo://my-service"
              className="w-full rounded-xl bg-black/40 border border-white/15 px-4 py-2.5 text-sm text-white placeholder-gray-500 focus:border-violet-400 focus:outline-none"
            />
          </div>
          <div className="md:col-span-3">
            <label className="block text-xs text-gray-400 mb-1">Scan Mode</label>
            <select
              value={scanMode}
              onChange={(e) => setScanMode(e.target.value as any)}
              className="w-full rounded-xl bg-black/40 border border-white/15 px-3 py-2.5 text-sm text-white focus:border-violet-400 focus:outline-none"
            >
              <option value="quick">Quick (Fast Surface + Top Vulns)</option>
              <option value="standard">Standard (Balanced Full Surface)</option>
              <option value="deep">Deep (Exhaustive 23+ Vuln Classes)</option>
              <option value="diff">Diff (PR / Code Change Focus)</option>
            </select>
          </div>
          <div className="md:col-span-3 flex items-end gap-2">
            <button
              type="submit"
              disabled={launching}
              className="w-full inline-flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-violet-600 to-fuchsia-600 px-4 py-2.5 text-sm font-semibold text-white hover:opacity-95 disabled:opacity-50 transition"
            >
              {launching ? <RefreshCw className="w-4 h-4 animate-spin" /> : <Play className="w-4 h-4" />}
              {launching ? 'Launching...' : 'Launch Strix'}
            </button>
          </div>
        </div>

        <div className="mt-3 flex items-center justify-between">
          <button
            type="button"
            onClick={() => setShowAdvanced((v) => !v)}
            className="text-xs text-violet-300 hover:text-violet-200 underline underline-offset-4"
          >
            {showAdvanced ? 'Hide Whitebox Source / JWT / Playbook Selectors' : 'Configure Whitebox Source, JWT Token & Strix Playbooks'}
          </button>
          {selectedSkills.length > 0 && (
            <span className="text-xs text-emerald-300">{selectedSkills.length} custom playbook(s) pinned</span>
          )}
        </div>

        {showAdvanced && (
          <div className="mt-4 pt-4 border-t border-white/10 space-y-4">
            <div className="grid md:grid-cols-2 gap-4">
              <div>
                <label className="flex items-center gap-1.5 text-xs text-gray-300 mb-1">
                  <Code2 className="w-3.5 h-3.5 text-violet-400" /> Source Code / Diff (Whitebox &amp; Hybrid SAST + Auto-Fix)
                </label>
                <textarea
                  rows={4}
                  value={sourceCode}
                  onChange={(e) => setSourceCode(e.target.value)}
                  placeholder="Paste Python/JS/TS/SQL code or diff for source-aware SAST & patch synthesis..."
                  className="w-full rounded-xl bg-black/50 border border-white/15 p-3 text-xs font-mono text-gray-200 focus:border-violet-400 focus:outline-none"
                />
              </div>
              <div>
                <label className="flex items-center gap-1.5 text-xs text-gray-300 mb-1">
                  <KeyRound className="w-3.5 h-3.5 text-amber-400" /> Sample JWT Token (Optional Auth/Signature Audit)
                </label>
                <textarea
                  rows={2}
                  value={jwtToken}
                  onChange={(e) => setJwtToken(e.target.value)}
                  placeholder="eyJhbGciOi..."
                  className="w-full rounded-xl bg-black/50 border border-white/15 p-3 text-xs font-mono text-gray-200 focus:border-violet-400 focus:outline-none"
                />
                <div className="mt-2 flex items-center gap-2">
                  <button
                    type="button"
                    onClick={handleJwtCheck}
                    className="rounded-lg border border-amber-400/30 bg-amber-500/10 px-3 py-1.5 text-xs font-medium text-amber-300 hover:bg-amber-500/20"
                  >
                    Quick Analyze JWT
                  </button>
                  {jwtResult && (
                    <span className="text-xs text-gray-300">
                      {jwtResult.issues.length === 0 ? 'No obvious structural issues' : `${jwtResult.issues.length} issue(s): ${jwtResult.issues[0]}`}
                    </span>
                  )}
                </div>
              </div>
            </div>

            {catalog && (
              <div className="space-y-3">
                <div>
                  <div className="text-xs font-semibold text-gray-300 mb-1.5">Pin Vulnerability Playbooks ({selectableVulns.length})</div>
                  <div className="flex flex-wrap gap-1.5 max-h-28 overflow-y-auto">
                    {selectableVulns.map((s) => {
                      const active = selectedSkills.includes(s.key);
                      return (
                        <button
                          key={s.key}
                          type="button"
                          onClick={() => toggleSkill(s.key)}
                          title={s.description}
                          className={`px-2.5 py-1 rounded-full text-xs border transition ${
                            active ? 'bg-violet-500/30 border-violet-400 text-white' : 'bg-white/5 border-white/10 text-gray-400 hover:text-white'
                          }`}
                        >
                          {s.name}
                        </button>
                      );
                    })}
                  </div>
                </div>
                <div>
                  <div className="text-xs font-semibold text-gray-300 mb-1.5">Frameworks, Protocols &amp; Cloud ({selectableFrameworks.length})</div>
                  <div className="flex flex-wrap gap-1.5 max-h-24 overflow-y-auto">
                    {selectableFrameworks.map((s) => {
                      const active = selectedSkills.includes(s.key);
                      return (
                        <button
                          key={s.key}
                          type="button"
                          onClick={() => toggleSkill(s.key)}
                          title={s.description}
                          className={`px-2.5 py-1 rounded-full text-xs border transition ${
                            active ? 'bg-emerald-500/25 border-emerald-400 text-white' : 'bg-white/5 border-white/10 text-gray-400 hover:text-white'
                          }`}
                        >
                          {s.category}/{s.name}
                        </button>
                      );
                    })}
                  </div>
                </div>
              </div>
            )}
          </div>
        )}

        {errorMsg && (
          <div className="mt-4 rounded-xl border border-red-400/40 bg-red-500/10 px-4 py-2.5 text-sm text-red-300">
            {errorMsg}
          </div>
        )}
      </form>

      {/* Active Run Telemetry */}
      {activeRun && (
        <div className="space-y-4">
          {/* Summary Strip */}
          <div className="grid grid-cols-2 md:grid-cols-6 gap-3">
            <div className="glass-card rounded-xl p-4">
              <div className="text-xs text-gray-400">Run Status</div>
              <div className="mt-1 flex items-center gap-2">
                <span className={`px-2.5 py-0.5 rounded-full text-xs font-semibold border ${STATUS_BADGE[activeRun.status] || STATUS_BADGE.running}`}>
                  {activeRun.status.toUpperCase()}
                </span>
              </div>
              <div className="text-[11px] text-gray-400 mt-1 truncate">Phase: {activeRun.phase}</div>
            </div>
            <div className="glass-card rounded-xl p-4">
              <div className="text-xs text-gray-400">Agent Graph</div>
              <div className="text-2xl font-bold text-white mt-0.5">{activeRun.agents?.length || 0}</div>
              <div className="text-[11px] text-gray-400">Multi-agent workers</div>
            </div>
            <div className="glass-card rounded-xl p-4">
              <div className="text-xs text-gray-400">Surface Mapped</div>
              <div className="text-2xl font-bold text-cyan-300 mt-0.5">
                {(activeRun.discovered_urls?.length || 0) + (activeRun.api_endpoints?.length || 0)}
              </div>
              <div className="text-[11px] text-gray-400 truncate">
                {activeRun.tech_stack?.length ? activeRun.tech_stack.join(', ') : 'Stack probing'}
              </div>
            </div>
            <div className="glass-card rounded-xl p-4">
              <div className="text-xs text-gray-400">Verified Findings</div>
              <div className="text-2xl font-bold text-red-400 mt-0.5">{activeRun.findings?.length || 0}</div>
              <div className="text-[11px] text-gray-400">
                {activeRun.duplicates_removed?.length || 0} dupes removed
              </div>
            </div>
            <div className="glass-card rounded-xl p-4">
              <div className="text-xs text-gray-400">Max CVSS v3.1</div>
              <div className="text-2xl font-bold text-violet-300 mt-0.5">{(activeRun.cvss_max || 0).toFixed(1)}</div>
              <div className="text-[11px] text-gray-400">Calibrated score</div>
            </div>
            <div className="glass-card rounded-xl p-4">
              <div className="text-xs text-gray-400">Coverage Audit</div>
              <div className="text-2xl font-bold text-emerald-300 mt-0.5">
                {activeRun.coverage ? `${activeRun.coverage.summary.covered_skills_count}` : '—'}
              </div>
              <div className="text-[11px] text-gray-400">
                {activeRun.coverage ? `${activeRun.coverage.summary.gap_count} skill gap(s)` : 'Pending audit'}
              </div>
            </div>
          </div>

          {/* Navigation Tabs */}
          <div className="flex flex-wrap gap-2 border-b border-white/10 pb-2">
            {(
              [
                ['graph', 'Agent Graph & Live Stream', Bot],
                ['findings', `Findings & Patches (${activeRun.findings?.length || 0})`, ShieldAlert],
                ['threat_model', 'Threat Model', Layers],
                ['coverage', 'Coverage & Gap Auditor', CheckCircle2],
                ['history', `Run History (${recentRuns.length})`, Activity],
              ] as const
            ).map(([id, label, Icon]) => (
              <button
                key={id}
                type="button"
                onClick={() => setActiveTab(id)}
                className={`inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-semibold transition ${
                  activeTab === id
                    ? 'bg-violet-600/30 border border-violet-400/50 text-white'
                    : 'bg-white/5 border border-transparent text-gray-400 hover:text-white'
                }`}
              >
                <Icon className="w-3.5 h-3.5" />
                {label}
              </button>
            ))}
          </div>

          {/* Tab Content */}
          {activeTab === 'graph' && (
            <div className="grid lg:grid-cols-2 gap-4">
              <div className="glass-card rounded-2xl p-5 space-y-3">
                <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                  <Bot className="w-4 h-4 text-violet-400" /> Addressable Agent Tree
                </h3>
                <div className="space-y-2.5 max-h-[420px] overflow-y-auto pr-1">
                  {(activeRun.agents || []).map((ag) => (
                    <div
                      key={ag.id}
                      className={`rounded-xl border border-white/10 bg-black/35 p-3.5 ${ag.parent_id ? 'ml-5 border-l-2 border-l-violet-500/60' : ''}`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div>
                          <span className="text-sm font-semibold text-white">{ag.name}</span>
                          <span className="ml-2 text-xs text-gray-400">{ag.role}</span>
                        </div>
                        <span className={`px-2 py-0.5 rounded-full text-[11px] font-semibold border ${STATUS_BADGE[ag.status] || STATUS_BADGE.running}`}>
                          {ag.status}
                        </span>
                      </div>
                      <p className="text-xs text-gray-300 mt-1.5">{ag.summary || ag.task}</p>
                      {ag.skills?.length > 0 && (
                        <div className="flex flex-wrap gap-1 mt-2">
                          {ag.skills.map((sk) => (
                            <span key={sk} className="px-2 py-0.5 rounded bg-white/5 text-[10px] text-violet-300 font-mono">
                              {sk}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>

              <div className="glass-card rounded-2xl p-5 space-y-3">
                <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                  <Terminal className="w-4 h-4 text-emerald-400" /> Real-Time Execution Telemetry (SSE)
                </h3>
                <div className="rounded-xl bg-black/60 border border-white/10 p-3 font-mono text-xs max-h-[420px] overflow-y-auto space-y-1.5">
                  {(activeRun.execution_log || []).map((entry, idx) => (
                    <div key={idx} className="text-gray-300 leading-relaxed">
                      <span className="text-gray-500">[{entry.timestamp?.slice(11, 19)}]</span>{' '}
                      <span className="text-violet-300">[{entry.agent_id}]</span>{' '}
                      <span className={entry.level === 'warning' ? 'text-amber-300' : 'text-emerald-200'}>
                        {entry.message}
                      </span>
                    </div>
                  ))}
                  {liveEvents.length === 0 && (activeRun.execution_log?.length || 0) === 0 && (
                    <div className="text-gray-500">Waiting for real-time telemetry events...</div>
                  )}
                </div>
              </div>
            </div>
          )}

          {activeTab === 'findings' && (
            <div className="space-y-4">
              {(activeRun.findings || []).length === 0 ? (
                <div className="glass-card rounded-2xl p-8 text-center text-gray-400">
                  No confirmed vulnerabilities found in this run. Check Coverage &amp; Open Proof Gaps for details.
                </div>
              ) : (
                activeRun.findings.map((f) => (
                  <div key={f.id} className="glass-card rounded-2xl p-5 border border-white/10 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2.5">
                        <span className={`px-2.5 py-0.5 rounded-full text-xs font-bold border ${severityColor(f.severity)}`}>
                          {f.severity.toUpperCase()}
                        </span>
                        <h4 className="text-base font-semibold text-white">{f.title || f.finding_type}</h4>
                      </div>
                      <div className="flex items-center gap-2 text-xs">
                        {f.cwe && <span className="px-2 py-0.5 rounded bg-white/10 text-gray-200 font-mono">{f.cwe}</span>}
                        {typeof f.cvss_score === 'number' && (
                          <span className="px-2 py-0.5 rounded bg-violet-500/20 text-violet-200 font-mono">
                            CVSS {f.cvss_score.toFixed(1)}
                          </span>
                        )}
                      </div>
                    </div>
                    <div className="text-xs text-gray-300 grid md:grid-cols-2 gap-2">
                      <div><span className="text-gray-500">Target/Endpoint:</span> <code className="text-cyan-300">{f.method || 'GET'} {f.endpoint || activeRun.target}</code></div>
                      <div><span className="text-gray-500">Closure / Confidence:</span> <span className="text-emerald-300">{f.closure_state || 'confirmed'}</span> ({Math.round((f.confidence || 0.85) * 100)}%)</div>
                    </div>
                    {f.poc_description && (
                      <div className="text-xs bg-black/45 rounded-xl p-3 border border-white/10 font-mono text-amber-200">
                        PoC: {f.poc_description}
                      </div>
                    )}
                    {f.evidence && (
                      <p className="text-xs text-gray-300"><strong className="text-white">Evidence:</strong> {f.evidence}</p>
                    )}
                    {f.counterevidence && (
                      <p className="text-xs text-gray-400"><strong className="text-gray-200">Counterevidence Check:</strong> {f.counterevidence}</p>
                    )}
                    {f.patch_code && (
                      <div className="space-y-1.5">
                        <div className="text-xs font-semibold text-emerald-300 flex items-center gap-1.5">
                          <FileCode className="w-3.5 h-3.5" /> Blue-Team Auto-Fix Patch
                        </div>
                        <pre className="text-xs bg-black/60 border border-emerald-500/20 rounded-xl p-3 overflow-x-auto text-emerald-200 font-mono">
                          {f.patch_code}
                        </pre>
                      </div>
                    )}
                  </div>
                ))
              )}

              {(activeRun.open_proof_gaps?.length || 0) > 0 && (
                <div className="glass-card rounded-2xl p-5 border border-amber-400/30">
                  <h4 className="text-sm font-semibold text-amber-300 flex items-center gap-2 mb-2">
                    <AlertTriangle className="w-4 h-4" /> Open Proof Gaps ({activeRun.open_proof_gaps.length})
                  </h4>
                  <div className="space-y-1.5 text-xs text-gray-300">
                    {activeRun.open_proof_gaps.map((g) => (
                      <div key={g.id}>• {g.finding_type} at {g.endpoint} — {g.counterevidence}</div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {activeTab === 'threat_model' && (
            <div className="glass-card rounded-2xl p-6 space-y-4">
              {activeRun.threat_model ? (
                <>
                  <div>
                    <div className="text-xs text-gray-400">Normalized Target Identity</div>
                    <div className="text-sm font-mono text-cyan-300">{activeRun.threat_model.target_identity}</div>
                  </div>
                  <p className="text-sm text-gray-200">{activeRun.threat_model.overview}</p>
                  <div className="grid md:grid-cols-2 gap-4">
                    <div className="rounded-xl bg-black/40 border border-white/10 p-4">
                      <h4 className="text-xs font-semibold uppercase tracking-wider text-violet-300 mb-2">Trust Boundaries</h4>
                      <ul className="space-y-1.5 text-xs text-gray-300">
                        {(activeRun.threat_model.trust_boundaries || []).map((tb, i) => (
                          <li key={i}>• {tb}</li>
                        ))}
                      </ul>
                    </div>
                    <div className="rounded-xl bg-black/40 border border-white/10 p-4">
                      <h4 className="text-xs font-semibold uppercase tracking-wider text-emerald-300 mb-2">Severity Calibration</h4>
                      <div className="space-y-1.5 text-xs text-gray-300">
                        {Object.entries(activeRun.threat_model.severity_calibration || {}).map(([sev, rule]) => (
                          <div key={sev}><strong className="uppercase text-white">{sev}:</strong> {String(rule)}</div>
                        ))}
                      </div>
                    </div>
                  </div>
                </>
              ) : (
                <div className="text-sm text-gray-400">Threat model is being derived...</div>
              )}
            </div>
          )}

          {activeTab === 'coverage' && (
            <div className="glass-card rounded-2xl p-6 space-y-4">
              {activeRun.coverage ? (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="text-sm text-gray-200">
                      Attested Surfaces: <strong>{activeRun.coverage.summary.total_entries}</strong> • Covered Skills:{' '}
                      <strong className="text-emerald-300">{activeRun.coverage.summary.covered_skills_count}</strong> • Gaps:{' '}
                      <strong className="text-amber-300">{activeRun.coverage.summary.gap_count}</strong>
                    </div>
                    <span className={`px-3 py-1 rounded-full text-xs font-semibold border ${activeRun.coverage.complete ? 'bg-emerald-500/15 border-emerald-400/40 text-emerald-300' : 'bg-amber-500/15 border-amber-400/40 text-amber-300'}`}>
                      {activeRun.coverage.complete ? 'AUDIT COMPLETE' : 'GAPS PRESENT'}
                    </span>
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-white/10 text-gray-400">
                          <th className="py-2 pr-3">Agent</th>
                          <th className="py-2 pr-3">Surface</th>
                          <th className="py-2 pr-3">Vulnerability Class</th>
                          <th className="py-2 pr-3">Outcome</th>
                          <th className="py-2">Evidence</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-white/5 text-gray-300">
                        {activeRun.coverage.agent_reported.map((row) => (
                          <tr key={row.id}>
                            <td className="py-2 pr-3 font-mono text-violet-300">{row.agent_name}</td>
                            <td className="py-2 pr-3 truncate max-w-[180px]">{row.surface}</td>
                            <td className="py-2 pr-3">{row.vulnerability_class}</td>
                            <td className="py-2 pr-3">{row.outcome_label}</td>
                            <td className="py-2 text-gray-400">{row.evidence}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  {activeRun.coverage.gaps.length > 0 && (
                    <div className="rounded-xl bg-amber-500/10 border border-amber-400/30 p-4">
                      <div className="text-xs font-semibold text-amber-300 mb-1.5">Machine-Observed Skill Coverage Gaps</div>
                      <div className="flex flex-wrap gap-1.5">
                        {activeRun.coverage.gaps.map((g) => (
                          <span key={g.skill} className="px-2 py-0.5 rounded bg-black/40 border border-amber-400/30 text-[11px] text-amber-200 font-mono">
                            {g.skill}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                </>
              ) : (
                <div className="text-sm text-gray-400">Coverage ledger will assemble at the end of the run.</div>
              )}
            </div>
          )}

          {activeTab === 'history' && (
            <div className="glass-card rounded-2xl p-5 space-y-2">
              {recentRuns.length === 0 ? (
                <div className="text-sm text-gray-400">No historical runs recorded yet.</div>
              ) : (
                recentRuns.map((r) => (
                  <button
                    key={r.run_id}
                    type="button"
                    onClick={async () => {
                      const snap = await getStrixRun(r.run_id);
                      setActiveRun(snap);
                      setActiveTab('findings');
                    }}
                    className="w-full text-left rounded-xl border border-white/10 bg-black/30 hover:border-violet-400/40 p-3 flex items-center justify-between transition"
                  >
                    <div>
                      <div className="text-sm font-semibold text-white">{r.target}</div>
                      <div className="text-xs text-gray-400 font-mono">{r.run_id} • {r.scan_mode} • {r.created_at?.slice(0, 19)}</div>
                    </div>
                    <div className="flex items-center gap-3">
                      <span className="text-xs text-gray-300">{r.finding_count} finding(s)</span>
                      <span className={`px-2 py-0.5 rounded-full text-[11px] border ${STATUS_BADGE[r.status] || STATUS_BADGE.completed}`}>
                        {r.status}
                      </span>
                    </div>
                  </button>
                ))
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
