'use client';

import React, { useEffect, useState } from 'react';
import Link from 'next/link';
import {
  Activity,
  Bot,
  CheckCircle2,
  Cpu,
  Database,
  Eye,
  FileCode,
  Globe,
  KeyRound,
  Layers,
  Lock,
  Play,
  RefreshCw,
  RotateCcw,
  Shield,
  ShieldAlert,
  Sliders,
  Zap,
} from 'lucide-react';
import {
  buildApiCatalog,
  canaryPatch,
  checkClientScripts,
  configureConnector,
  containThreat,
  createAutoPr,
  createOnboardingBundle,
  deployVirtualPatch,
  evaluateWaap,
  generateCompliancePackage,
  generateSbom,
  getDefenseOverview,
  issueHoneytoken,
  registerPentestSchedule,
  resolveDecision,
  rollbackPatch,
  runDlpScan,
  runPostureAudit,
  runShadowDiscovery,
  scanRotateSecrets,
  testConnector,
  triggerPentestSchedule,
  updateAutonomyPolicy,
} from '../../lib/api';

type PillarTab = 'onboarding' | 'waap' | 'self_healing' | 'ir_deception' | 'posture_dlp' | 'governance';

export default function EnterpriseDefensePage() {
  const [tab, setTab] = useState<PillarTab>('onboarding');
  const [overview, setOverview] = useState<any>(null);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Pillar 1 state
  const [domain, setDomain] = useState('app.example.com');
  const [onboardingRes, setOnboardingRes] = useState<any>(null);
  const [shadowRes, setShadowRes] = useState<any>(null);
  const [catalogRes, setCatalogRes] = useState<any>(null);
  const [manifestText, setManifestText] = useState('fastapi==0.115.6\nhttpx==0.27.2\n"next": "^15.1.0"');
  const [sbomRes, setSbomRes] = useState<any>(null);

  // Pillar 2 state
  const [waapPath, setWaapPath] = useState('/api/v1/checkout');
  const [waapPayload, setWaapPayload] = useState('{"price": -25, "workflow_step": "confirm_payment"}');
  const [waapUa, setWaapUa] = useState('Mozilla/5.0');
  const [waapRes, setWaapRes] = useState<any>(null);
  const [sriRes, setSriRes] = useState<any>(null);

  // Pillar 3 state
  const [cveName, setCveName] = useState('CVE-2026-4401');
  const [patchRegex, setPatchRegex] = useState('\\$\\{jndi:');
  const [autoPrRes, setAutoPrRes] = useState<any>(null);
  const [secretInput, setSecretInput] = useState(
    'STRIPE_KEY="' + 'sk_' + 'live_' + '1234567890abcdef1234567890abcdef"'
  );
  const [secretRes, setSecretRes] = useState<any>(null);

  // Pillar 4 & 5 state
  const [containIp, setContainIp] = useState('198.51.100.42');
  const [containReason, setContainReason] = useState('BOLA & Credential Stuffing Burst');
  const [dlpInput, setDlpInput] = useState(
    'Customer SSN 123-45-6789, email sec@corp.com, AWS ' + 'AKIA' + 'IOSFODNN7EXAMPLE'
  );
  const [dlpRes, setDlpRes] = useState<any>(null);
  const [postureRes, setPostureRes] = useState<any>(null);

  // Pillar 6 state
  const [autonomyMode, setAutonomyMode] = useState<'monitor' | 'approve_chatops' | 'autopilot'>('approve_chatops');
  const [confidence, setConfidence] = useState(0.85);
  const [residency, setResidency] = useState<'US' | 'EU' | 'APAC'>('US');
  const [complianceRes, setComplianceRes] = useState<any>(null);
  const [connProvider, setConnProvider] = useState('slack');
  const [connUrl, setConnUrl] = useState('https://hooks.slack.com/services/T000/B000/XXXX');

  const loadOverview = async () => {
    try {
      const ov = await getDefenseOverview();
      setOverview(ov);
      if (ov?.autonomy?.mode) setAutonomyMode(ov.autonomy.mode);
      if (ov?.autonomy?.confidence_threshold) setConfidence(ov.autonomy.confidence_threshold);
      if (ov?.autonomy?.data_residency) setResidency(ov.autonomy.data_residency);
    } catch {
      // ignore initial load error
    }
  };

  useEffect(() => {
    void loadOverview();
  }, []);

  const runAction = async (label: string, fn: () => Promise<void>) => {
    setBusy(true);
    setStatusMsg(null);
    try {
      await fn();
      await loadOverview();
      setStatusMsg(`${label} completed.`);
    } catch (err: any) {
      setStatusMsg(`Error (${label}): ${err?.message || 'Request failed'}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="mesh-background min-h-screen text-white pb-20">
      <header className="sticky top-0 z-40 border-b border-white/10 bg-black/45 backdrop-blur-xl">
        <div className="section-shell flex h-16 items-center justify-between">
          <div className="flex items-center gap-3">
            <Shield className="w-6 h-6 text-emerald-400" />
            <span className="font-display text-lg font-bold">SentinelNexus • Autonomous Enterprise Defense (WAAP)</span>
          </div>
          <div className="flex items-center gap-3">
            <Link href="/cyberpentest" className="rounded-full border border-violet-400/40 bg-violet-500/15 px-4 py-1.5 text-xs font-semibold text-violet-200 hover:bg-violet-500/25">
              Strix &amp; PentAGI Console
            </Link>
            <Link href="/dashboard" className="rounded-full border border-white/20 px-4 py-1.5 text-xs text-gray-200 hover:border-white/40">
              Dashboard
            </Link>
          </div>
        </div>
      </header>

      <div className="section-shell pt-8 space-y-6">
        {/* Live Telemetry Summary Strip */}
        <div className="grid grid-cols-2 md:grid-cols-6 gap-3">
          <div className="glass-card rounded-xl p-4">
            <div className="text-xs text-gray-400">Autonomy Mode</div>
            <div className="text-base font-bold text-emerald-300 mt-1 uppercase">{overview?.autonomy?.mode || autonomyMode}</div>
            <div className="text-[11px] text-gray-400">Threshold {Math.round(confidence * 100)}% • {residency}</div>
          </div>
          <div className="glass-card rounded-xl p-4">
            <div className="text-xs text-gray-400">WAAP Baselines</div>
            <div className="text-2xl font-bold text-cyan-300 mt-0.5">{overview?.waap_baselines ?? 0}</div>
            <div className="text-[11px] text-gray-400">EWMA Endpoint Models</div>
          </div>
          <div className="glass-card rounded-xl p-4">
            <div className="text-xs text-gray-400">Virtual Patches</div>
            <div className="text-2xl font-bold text-violet-300 mt-0.5">{overview?.virtual_patches?.length ?? 0}</div>
            <div className="text-[11px] text-gray-400">Surgical Edge Rules</div>
          </div>
          <div className="glass-card rounded-xl p-4">
            <div className="text-xs text-gray-400">Quarantined IPs</div>
            <div className="text-2xl font-bold text-red-400 mt-0.5">{overview?.containment?.quarantined_ips?.length ?? 0}</div>
            <div className="text-[11px] text-gray-400">{overview?.containment?.revoked_token_count ?? 0} revoked tokens</div>
          </div>
          <div className="glass-card rounded-xl p-4">
            <div className="text-xs text-gray-400">Honeytokens</div>
            <div className="text-2xl font-bold text-amber-300 mt-0.5">{overview?.deception?.honeytokens?.length ?? 0}</div>
            <div className="text-[11px] text-gray-400">{overview?.deception?.trap_hits?.length ?? 0} trap hit(s)</div>
          </div>
          <div className="glass-card rounded-xl p-4">
            <div className="text-xs text-gray-400">24/7 Pentest Jobs</div>
            <div className="text-2xl font-bold text-white mt-0.5">{overview?.pentest_schedules?.length ?? 0}</div>
            <div className="text-[11px] text-gray-400">Continuous Strix Engine</div>
          </div>
        </div>

        {statusMsg && (
          <div className="rounded-xl border border-emerald-400/30 bg-emerald-500/10 px-4 py-2.5 text-xs text-emerald-200 flex items-center justify-between">
            <span>{statusMsg}</span>
            {busy && <RefreshCw className="w-3.5 h-3.5 animate-spin" />}
          </div>
        )}

        {/* 6-Pillar Navigation */}
        <div className="flex flex-wrap gap-2 border-b border-white/10 pb-3">
          {(
            [
              ['onboarding', '1. Onboarding, API & SBOM', Globe],
              ['waap', '2. Next-Gen WAAP & Bots', ShieldAlert],
              ['self_healing', '3. Virtual Patch & Auto-PR', Zap],
              ['ir_deception', '4. Containment & Honeytokens', Lock],
              ['posture_dlp', '5. DLP, CSPM/TLS & IAM', Eye],
              ['governance', '6. Autonomy, Compliance & SIEM', Sliders],
            ] as const
          ).map(([id, label, Icon]) => (
            <button
              key={id}
              type="button"
              onClick={() => setTab(id)}
              className={`inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-semibold transition ${
                tab === id
                  ? 'bg-emerald-600/25 border border-emerald-400/50 text-white'
                  : 'bg-white/5 border border-white/10 text-gray-400 hover:text-white'
              }`}
            >
              <Icon className="w-3.5 h-3.5" />
              {label}
            </button>
          ))}
        </div>

        {/* PILLAR 1 */}
        {tab === 'onboarding' && (
          <div className="grid lg:grid-cols-2 gap-5">
            <div className="glass-card rounded-2xl p-6 space-y-4">
              <h2 className="text-lg font-bold">Zero-Config Onboarding &amp; Shadow IT Discovery</h2>
              <div className="flex gap-2">
                <input
                  value={domain}
                  onChange={(e) => setDomain(e.target.value)}
                  className="flex-1 rounded-xl bg-black/45 border border-white/15 px-3 py-2 text-sm text-white"
                  placeholder="app.example.com"
                />
                <button
                  type="button"
                  onClick={() => runAction('Onboarding Bundle', async () => setOnboardingRes(await createOnboardingBundle(domain)))}
                  className="rounded-xl bg-emerald-600/30 border border-emerald-400/40 px-3 py-2 text-xs font-semibold"
                >
                  Gen Configs
                </button>
                <button
                  type="button"
                  onClick={() => runAction('Shadow IT Discovery', async () => setShadowRes(await runShadowDiscovery(domain)))}
                  className="rounded-xl bg-cyan-600/30 border border-cyan-400/40 px-3 py-2 text-xs font-semibold"
                >
                  Scan Shadow IT
                </button>
              </div>
              {onboardingRes && (
                <pre className="text-[11px] bg-black/60 p-3 rounded-xl border border-white/10 overflow-x-auto max-h-56 text-emerald-200 font-mono">
                  {JSON.stringify(onboardingRes.configs, null, 2)}
                </pre>
              )}
              {shadowRes && (
                <div className="text-xs space-y-1 bg-black/40 p-3 rounded-xl border border-white/10 max-h-48 overflow-y-auto">
                  <div className="font-semibold text-cyan-300">Discovered Hosts ({shadowRes.total_discovered})</div>
                  {(shadowRes.subdomains || []).slice(0, 12).map((s: any) => (
                    <div key={s.host} className="flex justify-between text-gray-300">
                      <span>{s.host}</span>
                      <span className="text-amber-300 font-mono">{s.environment}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="glass-card rounded-2xl p-6 space-y-4">
              <h2 className="text-lg font-bold">Dynamic API Catalog &amp; CycloneDX 1.5 SBOM</h2>
              <textarea
                rows={4}
                value={manifestText}
                onChange={(e) => setManifestText(e.target.value)}
                className="w-full rounded-xl bg-black/45 border border-white/15 p-3 text-xs font-mono text-gray-200"
              />
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => runAction('CycloneDX SBOM', async () => setSbomRes(await generateSbom(manifestText, domain)))}
                  className="rounded-xl bg-violet-600/30 border border-violet-400/40 px-4 py-2 text-xs font-semibold"
                >
                  Generate CycloneDX SBOM + OSV CVEs
                </button>
                <button
                  type="button"
                  onClick={() =>
                    runAction('API Catalog', async () =>
                      setCatalogRes(
                        await buildApiCatalog({
                          openapi_spec: { paths: { '/api/v1/users': { get: { security: [{ bearer: [] }] } }, '/api/v0/legacy': { get: { deprecated: true } } } },
                          observed_paths: [{ method: 'POST', path: '/api/internal/shadow-export' }, { method: 'GET', path: '/ws/events' }],
                          graphql_sdl: 'type Query { viewer: User }',
                          grpc_proto: 'rpc StreamAudit (Req) returns (Resp);',
                        })
                      )
                    )
                  }
                  className="rounded-xl bg-white/10 border border-white/20 px-4 py-2 text-xs font-semibold"
                >
                  Catalog REST / GraphQL / gRPC / WS
                </button>
              </div>
              {sbomRes && (
                <div className="text-xs bg-black/45 p-3 rounded-xl border border-white/10">
                  <strong className="text-violet-300">CycloneDX {sbomRes.specVersion}:</strong> {sbomRes.summary.component_count} components,{' '}
                  <span className="text-amber-300">{sbomRes.summary.vulnerability_count} OSV vulnerabilities</span>
                </div>
              )}
              {catalogRes && (
                <div className="text-xs bg-black/45 p-3 rounded-xl border border-white/10 space-y-1">
                  <div className="text-cyan-300 font-semibold">
                    Total APIs: {catalogRes.total_apis} • Shadow: {catalogRes.shadow_apis} • Zombie: {catalogRes.zombie_apis}
                  </div>
                  {(catalogRes.apis || []).map((a: any, i: number) => (
                    <div key={i} className="flex justify-between text-gray-300 font-mono">
                      <span>[{a.protocol}] {a.method} {a.path}</span>
                      <span className={a.status === 'shadow' ? 'text-red-300' : a.status === 'zombie' ? 'text-amber-300' : 'text-emerald-300'}>{a.status}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}

        {/* PILLAR 2 */}
        {tab === 'waap' && (
          <div className="grid lg:grid-cols-2 gap-5">
            <div className="glass-card rounded-2xl p-6 space-y-4">
              <h2 className="text-lg font-bold">Behavioral WAAP, Business Logic, BOLA &amp; AI-Agent Shield</h2>
              <div className="grid grid-cols-2 gap-2">
                <input value={waapPath} onChange={(e) => setWaapPath(e.target.value)} className="rounded-xl bg-black/45 border border-white/15 px-3 py-2 text-xs text-white" />
                <input value={waapUa} onChange={(e) => setWaapUa(e.target.value)} className="rounded-xl bg-black/45 border border-white/15 px-3 py-2 text-xs text-white" placeholder="User-Agent" />
              </div>
              <textarea rows={3} value={waapPayload} onChange={(e) => setWaapPayload(e.target.value)} className="w-full rounded-xl bg-black/45 border border-white/15 p-3 text-xs font-mono text-gray-200" />
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() =>
                    runAction('WAAP Evaluation', async () =>
                      setWaapRes(
                        await evaluateWaap({
                          path: waapPath,
                          payload: JSON.parse(waapPayload || '{}'),
                          headers: { 'User-Agent': waapUa, 'X-Agent-Id': 'mcp-client-1' },
                          actor_id: 'user-1',
                          actor_role: 'user',
                          resource_owner_id: 'user-2',
                          allowed_agent_scopes: ['/api/v1/read'],
                        })
                      )
                    )
                  }
                  className="rounded-xl bg-red-600/30 border border-red-400/40 px-4 py-2 text-xs font-semibold"
                >
                  Simulate &amp; Evaluate Runtime Request
                </button>
                <button
                  type="button"
                  onClick={() =>
                    runAction('Client-Side SRI Check', async () =>
                      setSriRes(await checkClientScripts([{ src: 'https://untrusted-cdn.example/skimmer.js' }]))
                    )
                  }
                  className="rounded-xl bg-amber-600/25 border border-amber-400/40 px-4 py-2 text-xs font-semibold"
                >
                  Inspect Browser Scripts (Magecart)
                </button>
              </div>
              {waapRes && (
                <pre className="text-[11px] bg-black/60 p-3 rounded-xl border border-white/10 overflow-x-auto max-h-64 text-cyan-200 font-mono">
                  {JSON.stringify(waapRes, null, 2)}
                </pre>
              )}
              {sriRes && (
                <div className="text-xs bg-amber-500/10 border border-amber-400/30 p-3 rounded-xl text-amber-200">
                  Checked {sriRes.checked} script(s): {sriRes.alerts?.length || 0} Magecart/SRI alert(s)
                </div>
              )}
            </div>

            <div className="glass-card rounded-2xl p-6 space-y-3">
              <h2 className="text-lg font-bold">Client-Side CSP Violations &amp; Active Protections</h2>
              <ul className="text-xs text-gray-300 space-y-2">
                <li className="flex items-center gap-2"><CheckCircle2 className="w-4 h-4 text-emerald-400" /> Behavioral EWMA Payload &amp; Param Anomaly Baseline</li>
                <li className="flex items-center gap-2"><CheckCircle2 className="w-4 h-4 text-emerald-400" /> Business Logic Guard (Negative Price, Coupon Replay, Workflow Skip)</li>
                <li className="flex items-center gap-2"><CheckCircle2 className="w-4 h-4 text-emerald-400" /> OWASP API1 (BOLA/IDOR) &amp; API5 (BFLA) Role/Tenant Enforcer</li>
                <li className="flex items-center gap-2"><CheckCircle2 className="w-4 h-4 text-emerald-400" /> AI-Agent &amp; MCP Non-Human Identity Scope/RPM Governance</li>
                <li className="flex items-center gap-2"><CheckCircle2 className="w-4 h-4 text-emerald-400" /> Browser SRI Hash Verification &amp; CSP Violation Telemetry</li>
              </ul>
            </div>
          </div>
        )}

        {/* PILLAR 3 */}
        {tab === 'self_healing' && (
          <div className="grid lg:grid-cols-2 gap-5">
            <div className="glass-card rounded-2xl p-6 space-y-4">
              <h2 className="text-lg font-bold">Instant Surgical Virtual Patching &amp; Canary Rollback</h2>
              <div className="grid grid-cols-2 gap-2">
                <input value={cveName} onChange={(e) => setCveName(e.target.value)} className="rounded-xl bg-black/45 border border-white/15 px-3 py-2 text-xs text-white" />
                <input value={patchRegex} onChange={(e) => setPatchRegex(e.target.value)} className="rounded-xl bg-black/45 border border-white/15 px-3 py-2 text-xs font-mono text-white" />
              </div>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() =>
                    runAction('Deploy Virtual Patch', async () => {
                      await deployVirtualPatch({ cve_or_finding: cveName, path_pattern: '/api/*', blocked_pattern: patchRegex, mode: 'canary' });
                    })
                  }
                  className="rounded-xl bg-violet-600/35 border border-violet-400/40 px-4 py-2 text-xs font-semibold"
                >
                  Deploy Canary Virtual Patch
                </button>
                <button
                  type="button"
                  onClick={() =>
                    runAction('Schedule 24/7 Pentest', async () => {
                      const s = await registerPentestSchedule({ target: `https://${domain}`, interval_minutes: 60, scan_mode: 'standard' });
                      await triggerPentestSchedule(s.schedule_id);
                    })
                  }
                  className="rounded-xl bg-cyan-600/30 border border-cyan-400/40 px-4 py-2 text-xs font-semibold"
                >
                  Schedule &amp; Trigger 24/7 Strix Scan
                </button>
              </div>
              <div className="space-y-2 max-h-52 overflow-y-auto">
                {(overview?.virtual_patches || []).map((vp: any) => (
                  <div key={vp.patch_id} className="rounded-xl bg-black/45 border border-white/10 p-3 flex items-center justify-between text-xs">
                    <div>
                      <div className="font-semibold text-white">{vp.cve_or_finding} <span className="text-violet-300 font-mono">({vp.mode} / {vp.status})</span></div>
                      <div className="text-gray-400 font-mono">{vp.path_pattern} • /{vp.blocked_pattern}/</div>
                    </div>
                    <div className="flex gap-1.5">
                      <button type="button" onClick={() => runAction('Canary Verify', async () => { await canaryPatch(vp.patch_id); })} className="px-2.5 py-1 rounded bg-emerald-500/20 text-emerald-300">Canary</button>
                      <button type="button" onClick={() => runAction('Rollback Patch', async () => { await rollbackPatch(vp.patch_id); })} className="px-2.5 py-1 rounded bg-red-500/20 text-red-300">Rollback</button>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div className="glass-card rounded-2xl p-6 space-y-4">
              <h2 className="text-lg font-bold">Auto-PR Diff Generator &amp; Secret Hygiene Rotation</h2>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() =>
                    runAction('Generate Auto-PR', async () =>
                      setAutoPrRes(
                        await createAutoPr({
                          provider: 'github',
                          repo_full_name: 'Mayank-iitj/sentinelnexus-demo',
                          file_path: 'backend/app/routes.py',
                          original_code: 'return eval(user_input)\n',
                          patched_code: 'return ast.literal_eval(user_input)\n',
                        })
                      )
                    )
                  }
                  className="rounded-xl bg-emerald-600/30 border border-emerald-400/40 px-4 py-2 text-xs font-semibold"
                >
                  Generate Tested Auto-PR Diff
                </button>
              </div>
              {autoPrRes && (
                <pre className="text-[11px] bg-black/60 p-3 rounded-xl border border-white/10 text-emerald-300 font-mono overflow-x-auto">
                  {autoPrRes.unified_diff}
                </pre>
              )}
              <div className="flex gap-2">
                <input value={secretInput} onChange={(e) => setSecretInput(e.target.value)} className="flex-1 rounded-xl bg-black/45 border border-white/15 px-3 py-2 text-xs font-mono text-white" />
                <button
                  type="button"
                  onClick={() => runAction('Secret Scan & Rotate', async () => setSecretRes(await scanRotateSecrets(secretInput, true)))}
                  className="rounded-xl bg-amber-600/30 border border-amber-400/40 px-3 py-2 text-xs font-semibold"
                >
                  Scan &amp; Rotate
                </button>
              </div>
              {secretRes && (
                <div className="text-xs bg-black/45 p-3 rounded-xl border border-white/10 text-amber-200">
                  Detected: {secretRes.secrets_detected} • Rotations Executed: {secretRes.rotations_executed?.length || 0}
                </div>
              )}
            </div>
          </div>
        )}

        {/* PILLAR 4 */}
        {tab === 'ir_deception' && (
          <div className="grid lg:grid-cols-2 gap-5">
            <div className="glass-card rounded-2xl p-6 space-y-4">
              <h2 className="text-lg font-bold">Sub-Second Containment &amp; Automated RCA</h2>
              <div className="grid grid-cols-2 gap-2">
                <input value={containIp} onChange={(e) => setContainIp(e.target.value)} className="rounded-xl bg-black/45 border border-white/15 px-3 py-2 text-xs text-white" />
                <input value={containReason} onChange={(e) => setContainReason(e.target.value)} className="rounded-xl bg-black/45 border border-white/15 px-3 py-2 text-xs text-white" />
              </div>
              <button
                type="button"
                onClick={() => runAction('Sub-Second Containment', async () => { await containThreat({ ip: containIp, token_id: 'jwt-comp-99', reason: containReason }); })}
                className="rounded-xl bg-red-600/35 border border-red-400/40 px-4 py-2 text-xs font-semibold"
              >
                Execute Quarantine + Revoke Token + Build RCA
              </button>
              <div className="space-y-2 max-h-56 overflow-y-auto">
                {(overview?.containment?.recent_incidents || []).map((inc: any) => (
                  <div key={inc.incident_id} className="rounded-xl bg-black/45 border border-white/10 p-3 text-xs space-y-1">
                    <div className="font-semibold text-red-300">{inc.incident_id} • {inc.reason}</div>
                    <div className="text-gray-300">{inc.rca?.executive_summary}</div>
                  </div>
                ))}
              </div>
            </div>

            <div className="glass-card rounded-2xl p-6 space-y-4">
              <h2 className="text-lg font-bold">Deception &amp; Honeytokens</h2>
              <button
                type="button"
                onClick={() => runAction('Issue Canary Honeytoken', async () => { await issueHoneytoken('prod-admin-trap', '/api/v1/defense/trap/admin-keys'); })}
                className="rounded-xl bg-amber-600/30 border border-amber-400/40 px-4 py-2 text-xs font-semibold"
              >
                Issue Canary Honeytoken &amp; Decoy Route
              </button>
              <div className="space-y-2 max-h-56 overflow-y-auto text-xs">
                {(overview?.deception?.honeytokens || []).map((ht: any) => (
                  <div key={ht.token} className="rounded-xl bg-black/45 border border-white/10 p-3 flex justify-between">
                    <span className="font-mono text-amber-200">{ht.token}</span>
                    <span className="text-gray-400">Hits: {ht.hits}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}

        {/* PILLAR 5 */}
        {tab === 'posture_dlp' && (
          <div className="grid lg:grid-cols-2 gap-5">
            <div className="glass-card rounded-2xl p-6 space-y-4">
              <h2 className="text-lg font-bold">Runtime Response DLP &amp; PII/PCI/PHI Redaction</h2>
              <textarea rows={3} value={dlpInput} onChange={(e) => setDlpInput(e.target.value)} className="w-full rounded-xl bg-black/45 border border-white/15 p-3 text-xs font-mono text-gray-200" />
              <button
                type="button"
                onClick={() => runAction('DLP Scan & Redact', async () => setDlpRes(await runDlpScan(dlpInput)))}
                className="rounded-xl bg-emerald-600/30 border border-emerald-400/40 px-4 py-2 text-xs font-semibold"
              >
                Scan &amp; Mask Sensitive Data
              </button>
              {dlpRes && (
                <div className="rounded-xl bg-black/55 border border-white/10 p-3 text-xs font-mono text-emerald-300">
                  {dlpRes.redacted_text}
                </div>
              )}
            </div>

            <div className="glass-card rounded-2xl p-6 space-y-4">
              <h2 className="text-lg font-bold">CSPM, TLS Posture &amp; Identity Governance</h2>
              <button
                type="button"
                onClick={() =>
                  runAction('CSPM & IAM Audit', async () =>
                    setPostureRes(
                      await runPostureAudit({
                        host: domain,
                        iam_policies: [{ name: 'ci-deploy', Action: '*', Resource: '*' }],
                        identities: [{ email: 'legacy-admin@corp.com', role: 'admin', days_inactive: 75, mfa_enabled: false }],
                      })
                    )
                  )
                }
                className="rounded-xl bg-cyan-600/30 border border-cyan-400/40 px-4 py-2 text-xs font-semibold"
              >
                Run TLS, Cloud IAM &amp; Identity Governance Audit
              </button>
              {postureRes && (
                <pre className="text-[11px] bg-black/60 p-3 rounded-xl border border-white/10 overflow-x-auto max-h-56 text-cyan-200 font-mono">
                  {JSON.stringify(postureRes, null, 2)}
                </pre>
              )}
            </div>
          </div>
        )}

        {/* PILLAR 6 */}
        {tab === 'governance' && (
          <div className="grid lg:grid-cols-2 gap-5">
            <div className="glass-card rounded-2xl p-6 space-y-4">
              <h2 className="text-lg font-bold">Autonomy Controls, Residency &amp; Compliance Packages</h2>
              <div className="grid grid-cols-3 gap-2">
                <select value={autonomyMode} onChange={(e) => setAutonomyMode(e.target.value as any)} className="rounded-xl bg-black/45 border border-white/15 px-3 py-2 text-xs text-white">
                  <option value="monitor">Monitor Only</option>
                  <option value="approve_chatops">Approve via Slack/Teams</option>
                  <option value="autopilot">Full Autopilot</option>
                </select>
                <input type="number" step="0.05" min="0.1" max="1" value={confidence} onChange={(e) => setConfidence(Number(e.target.value))} className="rounded-xl bg-black/45 border border-white/15 px-3 py-2 text-xs text-white" />
                <select value={residency} onChange={(e) => setResidency(e.target.value as any)} className="rounded-xl bg-black/45 border border-white/15 px-3 py-2 text-xs text-white">
                  <option value="US">US Residency</option>
                  <option value="EU">EU Residency</option>
                  <option value="APAC">APAC Residency</option>
                </select>
              </div>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => runAction('Update Autonomy Policy', async () => { await updateAutonomyPolicy({ mode: autonomyMode, confidence_threshold: confidence, data_residency: residency }); })}
                  className="rounded-xl bg-violet-600/35 border border-violet-400/40 px-4 py-2 text-xs font-semibold"
                >
                  Save Autonomy &amp; Residency
                </button>
                <button
                  type="button"
                  onClick={() => runAction('7-Framework Compliance Package', async () => setComplianceRes(await generateCompliancePackage()))}
                  className="rounded-xl bg-emerald-600/30 border border-emerald-400/40 px-4 py-2 text-xs font-semibold"
                >
                  Generate 7-Framework Audit Package
                </button>
              </div>
              {complianceRes && (
                <div className="grid grid-cols-2 gap-2 text-xs">
                  {(complianceRes.packages || []).map((p: any) => (
                    <div key={p.framework} className="rounded-xl bg-black/45 border border-emerald-500/20 p-2.5">
                      <div className="font-semibold text-emerald-300">{p.framework}</div>
                      <div className="text-gray-400">{p.controls_mapped} controls mapped</div>
                    </div>
                  ))}
                </div>
              )}
              {(overview?.autonomy?.decision_ledger || []).slice(0, 3).map((d: any) => (
                <div key={d.decision_id} className="rounded-xl bg-black/40 border border-white/10 p-3 text-xs flex justify-between items-center">
                  <div>
                    <div className="text-white font-semibold">{d.action_type} ({d.decision})</div>
                    <div className="text-gray-400">{d.reasoning}</div>
                  </div>
                  {!d.rolled_back && (
                    <button type="button" onClick={() => runAction('Rollback Action', async () => { await resolveDecision(d.decision_id, false); })} className="px-2.5 py-1 rounded bg-red-500/20 text-red-300">
                      Rollback
                    </button>
                  )}
                </div>
              ))}
            </div>

            <div className="glass-card rounded-2xl p-6 space-y-4">
              <h2 className="text-lg font-bold">SIEM / SOAR, Ticketing &amp; ChatOps Connectors</h2>
              <div className="grid grid-cols-3 gap-2">
                <select value={connProvider} onChange={(e) => setConnProvider(e.target.value)} className="rounded-xl bg-black/45 border border-white/15 px-3 py-2 text-xs text-white">
                  <option value="slack">Slack</option>
                  <option value="teams">Microsoft Teams</option>
                  <option value="splunk">Splunk HEC</option>
                  <option value="microsoft_sentinel">Microsoft Sentinel</option>
                  <option value="crowdstrike">CrowdStrike</option>
                  <option value="jira">Jira</option>
                  <option value="servicenow">ServiceNow</option>
                  <option value="github_actions">GitHub Actions</option>
                </select>
                <input value={connUrl} onChange={(e) => setConnUrl(e.target.value)} className="col-span-2 rounded-xl bg-black/45 border border-white/15 px-3 py-2 text-xs text-white" />
              </div>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => runAction('Configure Connector', async () => { await configureConnector({ provider: connProvider, webhook_url: connUrl }); })}
                  className="rounded-xl bg-cyan-600/30 border border-cyan-400/40 px-4 py-2 text-xs font-semibold"
                >
                  Save Connector
                </button>
                <button
                  type="button"
                  onClick={() => runAction('Dispatch Test Alert', async () => { await testConnector(connProvider); })}
                  className="rounded-xl bg-white/10 border border-white/20 px-4 py-2 text-xs font-semibold"
                >
                  Send Test Webhook
                </button>
              </div>
              <div className="text-xs text-gray-300 space-y-1">
                <div className="font-semibold text-gray-400">Configured Connectors ({overview?.connectors?.configured?.length || 0})</div>
                {(overview?.connectors?.configured || []).map((c: any) => (
                  <div key={c.provider} className="rounded-lg bg-black/40 p-2 flex justify-between font-mono">
                    <span className="text-cyan-300">{c.provider}</span>
                    <span className="text-gray-400 truncate max-w-[260px]">{c.webhook_url}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}
      </div>
    </main>
  );
}
