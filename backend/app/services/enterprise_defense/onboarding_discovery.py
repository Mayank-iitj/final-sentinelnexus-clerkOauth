"""Pillar 1: Universal Onboarding, Shadow IT Discovery, Dynamic API Cataloging & CycloneDX SBOM."""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx

from app.services.pentagi_engine.exploit_intel import ExploitIntelSearcher, parse_dependencies_from_source
from app.services.strix_engine.url_safety import validate_scan_target

_COMMON_SUBDOMAINS = ("staging", "dev", "api", "admin", "beta", "internal", "sandbox", "cdn")


def generate_onboarding_bundle(
    *,
    target_domain: str,
    sentinel_edge_url: str = "https://final-sentinelnexus-clerkoauth.onrender.com",
    mode: str = "all",
) -> Dict[str, Any]:
    """Generate zero-config agentless onboarding configs (DNS, Nginx, Cloudflare Worker, K8s sidecar, eBPF)."""
    clean_domain = re.sub(r"^https?://", "", target_domain.strip()).split("/")[0] or "app.example.com"
    tenant_token = uuid.uuid4().hex[:12]

    configs = {
        "dns_cname": {
            "title": "DNS Edge Routing (Zero-Code)",
            "record_type": "CNAME",
            "host": clean_domain,
            "value": f"{tenant_token}.edge.sentinelnexus.sec",
            "ttl": 300,
        },
        "nginx_reverse_proxy": (
            f"# SentinelNexus Agentless WAAP Reverse Proxy\n"
            f"server {{\n"
            f"    listen 443 ssl http2;\n"
            f"    server_name {clean_domain};\n"
            f"    location / {{\n"
            f"        proxy_set_header X-Sentinel-Tenant {tenant_token};\n"
            f"        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;\n"
            f"        proxy_pass {sentinel_edge_url};\n"
            f"    }}\n"
            f"}}"
        ),
        "cloudflare_worker": (
            f"// Cloudflare Edge Worker — Zero-Config WAAP Forwarder\n"
            f"export default {{\n"
            f"  async fetch(request) {{\n"
            f"    const resp = await fetch(request);\n"
            f"    const hdrs = new Headers(resp.headers);\n"
            f"    hdrs.set('X-Sentinel-WAAP', 'active');\n"
            f"    return new Response(resp.body, {{ status: resp.status, headers: hdrs }});\n"
            f"  }}\n"
            f"}};"
        ),
        "kubernetes_sidecar": (
            f"apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: sentinelnexus-waap-sidecar\n"
            f"spec:\n  template:\n    spec:\n      containers:\n"
            f"      - name: sentinel-envoy-filter\n        image: ghcr.io/sentinelnexus/waap-sidecar:1.8.0\n"
            f"        env:\n        - name: SENTINEL_EDGE_URL\n          value: \"{sentinel_edge_url}\"\n"
            f"        - name: TENANT_ID\n          value: \"{tenant_token}\""
        ),
        "ebpf_daemonset": (
            f"apiVersion: apps/v1\nkind: DaemonSet\nmetadata:\n  name: sentinelnexus-ebpf-sensor\n"
            f"spec:\n  template:\n    spec:\n      hostPID: true\n      containers:\n"
            f"      - name: ebpf-sensor\n        image: ghcr.io/sentinelnexus/ebpf-sensor:1.8.0\n"
            f"        securityContext:\n          capabilities:\n            add: [\"BPF\", \"PERFMON\", \"NET_ADMIN\"]"
        ),
    }
    if mode != "all" and mode in configs:
        return {"domain": clean_domain, "tenant_token": tenant_token, "configs": {mode: configs[mode]}}
    return {"domain": clean_domain, "tenant_token": tenant_token, "configs": configs}


async def discover_shadow_it(domain: str, *, allow_private: bool = False) -> Dict[str, Any]:
    """Uncover subdomains, staging environments, and unauthenticated endpoints via crt.sh + probing."""
    clean = re.sub(r"^https?://", "", domain.strip()).split("/")[0].lower()
    if not clean or "." not in clean:
        return {"domain": clean, "subdomains": [], "unauthenticated_endpoints": [], "error": "Invalid domain"}

    subdomains: Dict[str, Dict[str, Any]] = {}
    # 1. Certificate Transparency (crt.sh) lookup
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(f"https://crt.sh/?q=%25.{clean}&output=json")
            if r.status_code == 200:
                for row in r.json()[:80]:
                    for name in str(row.get("name_value", "")).splitlines():
                        host = name.strip().lstrip("*.").lower()
                        if host.endswith(clean) and host not in subdomains:
                            env_type = "staging" if any(k in host for k in ("staging", "dev", "test", "qa", "beta")) else "production"
                            subdomains[host] = {"host": host, "source": "crt.sh", "environment": env_type, "reachable": None}
    except Exception:
        pass

    # 2. Seed common shadow/staging host candidates
    for prefix in _COMMON_SUBDOMAINS:
        cand = f"{prefix}.{clean}"
        if cand not in subdomains:
            subdomains[cand] = {
                "host": cand,
                "source": "heuristic_probe",
                "environment": "staging" if prefix in {"staging", "dev", "beta", "sandbox"} else "shadow_candidate",
                "reachable": None,
            }

    # 3. Probe top candidates safely
    probe_list = list(subdomains.keys())[:8]
    unauth_endpoints: List[Dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=4.0, follow_redirects=False, verify=False) as client:
        for host in probe_list:
            ok, norm_url, _ = validate_scan_target(f"https://{host}", allow_private_targets=allow_private)
            if not ok:
                continue
            try:
                resp = await client.get(norm_url)
                subdomains[host]["reachable"] = True
                subdomains[host]["status_code"] = resp.status_code
                if resp.status_code < 400 and subdomains[host]["environment"] != "production":
                    unauth_endpoints.append({"url": norm_url, "status": resp.status_code, "risk": "Exposed non-production/shadow host"})
            except Exception:
                subdomains[host]["reachable"] = False

    return {
        "domain": clean,
        "total_discovered": len(subdomains),
        "subdomains": list(subdomains.values())[:40],
        "unauthenticated_endpoints": unauth_endpoints,
    }


def catalog_apis(
    *,
    openapi_spec: Optional[Dict[str, Any]] = None,
    observed_paths: Optional[List[Dict[str, Any]]] = None,
    graphql_sdl: Optional[str] = None,
    grpc_proto: Optional[str] = None,
) -> Dict[str, Any]:
    """Dynamic REST, GraphQL, gRPC & WebSocket API cataloger flagging shadow and zombie APIs."""
    documented: set[tuple[str, str]] = set()
    catalog: List[Dict[str, Any]] = []

    if openapi_spec and isinstance(openapi_spec.get("paths"), dict):
        for path, methods in openapi_spec["paths"].items():
            if not isinstance(methods, dict):
                continue
            for method, meta in methods.items():
                m_up = method.upper()
                if m_up not in {"GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"}:
                    continue
                documented.add((m_up, path))
                deprecated = bool(isinstance(meta, dict) and meta.get("deprecated"))
                is_zombie = deprecated or "/v0/" in path or "/legacy/" in path
                catalog.append(
                    {
                        "protocol": "REST",
                        "method": m_up,
                        "path": path,
                        "documented": True,
                        "status": "zombie" if is_zombie else "active",
                        "auth_required": bool(isinstance(meta, dict) and meta.get("security")),
                    }
                )

    for obs in observed_paths or []:
        m_up = str(obs.get("method", "GET")).upper()
        path = str(obs.get("path", "/"))
        proto = "WebSocket" if path.startswith(("ws://", "wss://", "/ws")) else str(obs.get("protocol", "REST"))
        if (m_up, path) not in documented:
            is_zombie = "/v0/" in path or "/v1-beta/" in path or "/old/" in path
            catalog.append(
                {
                    "protocol": proto,
                    "method": m_up,
                    "path": path,
                    "documented": False,
                    "status": "zombie" if is_zombie else "shadow",
                    "auth_required": bool(obs.get("auth_required", False)),
                }
            )

    if graphql_sdl:
        cleaned_sdl = re.sub(r"#[^\n]*", "", graphql_sdl)
        cleaned_sdl = re.sub(r"\([^)]*\)", "", cleaned_sdl)
        for m in re.finditer(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*:", cleaned_sdl):
            catalog.append(
                {
                    "protocol": "GraphQL",
                    "method": "POST",
                    "path": f"/graphql#{m.group(1)}",
                    "documented": True,
                    "status": "active",
                    "auth_required": True,
                }
            )

    if grpc_proto:
        for m in re.finditer(r"rpc\s+([A-Za-z0-9_]+)\s*\(", grpc_proto):
            catalog.append(
                {
                    "protocol": "gRPC",
                    "method": "RPC",
                    "path": f"/{m.group(1)}",
                    "documented": True,
                    "status": "active",
                    "auth_required": True,
                }
            )

    shadow_count = sum(1 for c in catalog if c["status"] == "shadow")
    zombie_count = sum(1 for c in catalog if c["status"] == "zombie")
    return {
        "total_apis": len(catalog),
        "shadow_apis": shadow_count,
        "zombie_apis": zombie_count,
        "apis": catalog,
    }


async def generate_cyclonedx_sbom(
    *,
    manifest_text: str,
    project_name: str = "sentinelnexus-target",
    check_osv: bool = True,
) -> Dict[str, Any]:
    """Generate CycloneDX 1.5 SBOM with optional OSV.dev vulnerability enrichment."""
    deps = parse_dependencies_from_source(manifest_text)
    components: List[Dict[str, Any]] = []
    vulnerabilities: List[Dict[str, Any]] = []

    for eco, pkg, ver in deps:
        purl_eco = eco.lower()
        purl = f"pkg:{purl_eco}/{pkg}@{ver}"
        components.append(
            {
                "type": "library",
                "name": pkg,
                "version": ver,
                "purl": purl,
                "ecosystem": eco,
            }
        )
        if check_osv:
            osv = await ExploitIntelSearcher.query_osv(pkg, ecosystem=eco, version=ver, timeout_s=4.0)
            for v in osv.get("vulns", [])[:5]:
                vulnerabilities.append(
                    {
                        "id": v["id"],
                        "affects": [{"ref": purl}],
                        "description": v.get("summary", ""),
                    }
                )

    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": f"urn:uuid:{uuid.uuid4()}",
        "version": 1,
        "metadata": {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "component": {"type": "application", "name": project_name},
        },
        "components": components,
        "vulnerabilities": vulnerabilities,
        "summary": {
            "component_count": len(components),
            "vulnerability_count": len(vulnerabilities),
        },
    }
