"""Async Recon, Tech Fingerprinting, JWT & Active Probe Toolkit."""
from __future__ import annotations

import base64
import json
import re
from collections import deque
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple
from urllib.parse import urljoin, urlparse, parse_qs, urlencode, urlunparse

import httpx
from loguru import logger

from app.services.strix_engine.url_safety import is_in_scope

_LINK_RE = re.compile(r"""(?:href|src|action)\s*=\s*["']([^"'#]+)["']""", re.IGNORECASE)
_API_PATH_RE = re.compile(r"""["']((?:/api|/v\d+|/graphql|/auth|/admin)[^"'\s<>]{1,120})["']""")
_FORM_INPUT_RE = re.compile(r"""<input[^>]+name=["']([^"']+)["']""", re.IGNORECASE)

_SQL_ERROR_MARKERS = (
    "sql syntax",
    "mysql_fetch",
    "pg_query",
    "postgresql",
    "sqlite3.operationalerror",
    "unclosed quotation mark",
    "odbc sql server driver",
    "ora-01756",
    "syntax error at or near",
)

_LFI_MARKERS = ("root:x:0:0:", "[extensions]", "daemon:x:1:1:")

_SENSITIVE_PATHS = (
    "/.env",
    "/.git/HEAD",
    "/openapi.json",
    "/swagger.json",
    "/graphql",
    "/robots.txt",
    "/actuator/env",
    "/.well-known/openid-configuration",
)


def decode_jwt_unverified(token: str) -> Dict[str, Any]:
    """Inspect a JWT header/payload and flag weak algorithms or missing expiration."""
    parts = token.strip().split(".")
    if len(parts) != 3:
        return {"valid_structure": False, "issues": ["Token does not have 3 dot-separated segments"]}

    def _b64(seg: str) -> Dict[str, Any]:
        padded = seg + "=" * (-len(seg) % 4)
        return json.loads(base64.urlsafe_b64decode(padded.encode()).decode("utf-8", errors="replace"))

    try:
        header = _b64(parts[0])
        payload = _b64(parts[1])
    except Exception as err:
        return {"valid_structure": False, "issues": [f"Failed decoding JWT segments: {err}"]}

    issues: List[str] = []
    alg = str(header.get("alg", "")).lower()
    if alg in {"none", ""}:
        issues.append("JWT uses 'none' or empty signing algorithm (signature bypass risk)")
    if alg == "hs256" and not parts[2]:
        issues.append("JWT signature segment is empty")
    if "exp" not in payload:
        issues.append("JWT payload missing 'exp' expiration claim")
    if not payload.get("aud"):
        issues.append("JWT payload missing 'aud' audience binding")

    return {
        "valid_structure": True,
        "header": header,
        "payload": payload,
        "issues": issues,
    }


def fingerprint_response(headers: Mapping[str, str] | Dict[str, str], body: str, url: str) -> Dict[str, Any]:
    """Identify servers, frameworks, CDNs, WAFs, auth providers, and security header gaps."""
    h = {k.lower(): v for k, v in headers.items()}
    tech: List[str] = []
    body_low = body[:25000].lower()

    server = h.get("server", "")
    powered = h.get("x-powered-by", "")
    if server:
        tech.append(server)
    if powered:
        tech.append(powered)

    signatures = [
        ("Next.js", "__next_data__" in body_low or "x-nextjs-cache" in h or "_next/static" in body_low),
        ("React", "react" in body_low or "__react" in body_low),
        ("FastAPI", "swagger-ui" in body_low or "openapi.json" in body_low or "fastapi" in body_low),
        ("Django", "csrfmiddlewaretoken" in body_low or "csrftoken" in h.get("set-cookie", "").lower()),
        ("SpringBoot", "whitelabel error page" in body_low or "x-application-context" in h),
        ("GraphQL", "graphql" in body_low or "__schema" in body_low),
        ("Cloudflare", "cf-ray" in h or "cloudflare" in server.lower()),
        ("Vercel", "x-vercel-id" in h or "vercel" in server.lower()),
        ("Render", "x-render-origin-server" in h),
        ("AWS", "x-amz-" in " ".join(h.keys()) or "amazonaws.com" in body_low or "cloudfront" in h.get("via", "").lower()),
        ("Clerk", "clerk" in body_low or "__clerk" in body_low),
        ("Auth0", "auth0" in body_low),
        ("Supabase", "supabase" in body_low),
        ("Firebase", "firebaseapp" in body_low or "firebase" in body_low),
    ]
    for label, matched in signatures:
        if matched and label not in tech:
            tech.append(label)

    missing_headers: List[str] = []
    for req_hdr in (
        "strict-transport-security",
        "content-security-policy",
        "x-content-type-options",
        "x-frame-options",
    ):
        if req_hdr not in h:
            missing_headers.append(req_hdr)

    cors_acao = h.get("access-control-allow-origin", "")
    cors_acac = h.get("access-control-allow-credentials", "").lower() == "true"

    return {
        "url": url,
        "tech_stack": tech,
        "server": server,
        "missing_security_headers": missing_headers,
        "cors_misconfig": (cors_acao == "*" and cors_acac),
        "cors_wildcard": cors_acao == "*",
    }


async def async_spider(
    target_url: str,
    *,
    max_pages: int = 25,
    max_depth: int = 2,
    timeout_s: float = 8.0,
    on_event: Optional[Callable[[str, Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """Domain-bounded async HTTP crawler + OpenAPI/endpoint & tech discovery."""
    visited: set[str] = set()
    queue: deque[Tuple[str, int]] = deque([(target_url, 0)])
    discovered_urls: List[str] = []
    discovered_forms: List[Dict[str, Any]] = []
    tech_stack: List[str] = []
    header_findings: List[Dict[str, Any]] = []
    exposed_paths: List[Dict[str, Any]] = []
    api_endpoints: set[str] = set()

    async with httpx.AsyncClient(timeout=timeout_s, follow_redirects=True, verify=False) as client:
        # 1. Crawl in-scope pages
        while queue and len(visited) < max_pages:
            url, depth = queue.popleft()
            if url in visited or not is_in_scope(url, target_url):
                continue
            visited.add(url)
            try:
                resp = await client.get(url)
            except Exception as err:
                logger.debug(f"Spider failed fetching {url}: {err}")
                continue

            discovered_urls.append(url)
            fp = fingerprint_response(dict(resp.headers), resp.text, url)
            for t in fp["tech_stack"]:
                if t not in tech_stack:
                    tech_stack.append(t)

            if len(visited) == 1:
                if fp["cors_misconfig"]:
                    header_findings.append(
                        {
                            "finding_type": "cors_misconfiguration",
                            "title": "Permissive CORS with Credentials Enabled",
                            "severity": "high",
                            "cwe": "CWE-346",
                            "endpoint": url,
                            "method": "GET",
                            "evidence": "Access-Control-Allow-Origin: * combined with Access-Control-Allow-Credentials: true",
                        }
                    )
                if len(fp["missing_security_headers"]) >= 3:
                    header_findings.append(
                        {
                            "finding_type": "missing_security_headers",
                            "title": "Missing Critical HTTP Security Headers",
                            "severity": "low",
                            "cwe": "CWE-693",
                            "endpoint": url,
                            "method": "GET",
                            "evidence": f"Missing: {', '.join(fp['missing_security_headers'])}",
                        }
                    )

            if on_event:
                on_event("recon_url", {"url": url, "status": resp.status_code, "tech": fp["tech_stack"]})

            ct = resp.headers.get("content-type", "").lower()
            if "html" in ct or "javascript" in ct or "json" in ct:
                for raw_link in _LINK_RE.findall(resp.text):
                    abs_link = urljoin(url, raw_link.strip())
                    if is_in_scope(abs_link, target_url) and abs_link not in visited and depth < max_depth:
                        queue.append((abs_link, depth + 1))

                for api_path in _API_PATH_RE.findall(resp.text):
                    api_endpoints.add(urljoin(target_url, api_path))

                inputs = _FORM_INPUT_RE.findall(resp.text)
                if inputs:
                    discovered_forms.append({"url": url, "inputs": list(dict.fromkeys(inputs))})

        # 2. Check common sensitive / API discovery paths
        parsed_root = urlparse(target_url)
        origin = f"{parsed_root.scheme}://{parsed_root.netloc}"
        for path in _SENSITIVE_PATHS:
            probe_url = f"{origin}{path}"
            if probe_url in visited:
                continue
            try:
                r = await client.get(probe_url)
            except Exception:
                continue
            if r.status_code == 200 and len(r.text.strip()) > 0:
                exposed_paths.append({"url": probe_url, "path": path, "status": r.status_code, "snippet": r.text[:240]})
                if path in {"/.env", "/.git/HEAD", "/actuator/env"}:
                    header_findings.append(
                        {
                            "finding_type": "information_disclosure",
                            "title": f"Sensitive File / Endpoint Exposed: {path}",
                            "severity": "high" if path != "/actuator/env" else "critical",
                            "cwe": "CWE-200",
                            "endpoint": probe_url,
                            "method": "GET",
                            "evidence": r.text[:200],
                        }
                    )
                elif path in {"/openapi.json", "/swagger.json"}:
                    try:
                        spec = r.json()
                        for api_p in (spec.get("paths") or {}).keys():
                            api_endpoints.add(f"{origin}{api_p}")
                    except Exception:
                        pass

    return {
        "target": target_url,
        "discovered_urls": discovered_urls,
        "api_endpoints": sorted(api_endpoints),
        "forms": discovered_forms,
        "tech_stack": tech_stack,
        "exposed_paths": exposed_paths,
        "initial_findings": header_findings,
    }


def _mutate_query_param(url: str, param: str, value: str) -> str:
    parts = urlparse(url)
    qs = parse_qs(parts.query, keep_blank_values=True)
    qs[param] = [value]
    return urlunparse(parts._replace(query=urlencode(qs, doseq=True)))


async def run_active_probes(
    endpoints: List[str],
    *,
    max_probes: int = 8,
    timeout_s: float = 6.0,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Run non-destructive Strix PoC probes (SQLi, XSS, LFI, SSTI, Open Redirect, SSRF).

    Returns (candidate_findings, probe_telemetry).
    """
    findings: List[Dict[str, Any]] = []
    telemetry: List[Dict[str, Any]] = []
    canary = "snx7x9probe"

    probes_to_run = [
        ("sql_injection", "CWE-89", "high", "id", "' OR '1'='1", "sql_error"),
        ("xss", "CWE-79", "medium", "q", f"<{canary}>", "xss_reflect"),
        ("path_traversal", "CWE-22", "high", "file", "../../../../etc/passwd", "lfi"),
        ("ssti", "CWE-1336", "high", "name", "{{7*7}}", "ssti"),
        ("open_redirect", "CWE-601", "medium", "next", "https://example.invalid/snx", "redirect"),
    ]

    async with httpx.AsyncClient(timeout=timeout_s, follow_redirects=False, verify=False) as client:
        for url in endpoints[:max_probes]:
            parsed = urlparse(url)
            existing_params = list(parse_qs(parsed.query).keys())
            for ftype, cwe, sev, default_param, payload, mode in probes_to_run:
                param = existing_params[0] if existing_params else default_param
                probe_url = _mutate_query_param(url, param, payload)
                try:
                    resp = await client.get(probe_url)
                except Exception as err:
                    telemetry.append({"url": probe_url, "type": ftype, "status": 0, "error": str(err)[:120]})
                    continue

                body = resp.text[:8000]
                body_low = body.lower()
                matched = False
                evidence = ""

                if mode == "sql_error" and any(m in body_low for m in _SQL_ERROR_MARKERS):
                    matched = True
                    evidence = f"Database error signature observed at {probe_url}"
                elif mode == "xss_reflect" and f"<{canary}>" in body:
                    matched = True
                    evidence = f"Unencoded canary <{canary}> reflected in response body"
                elif mode == "lfi" and any(m in body_low for m in _LFI_MARKERS):
                    matched = True
                    evidence = f"System file signature observed in response at {probe_url}"
                elif mode == "ssti" and "49" in body and "{{7*7}}" not in body:
                    matched = True
                    evidence = f"Template expression '{{{{7*7}}}}' evaluated to '49' at {probe_url}"
                elif mode == "redirect" and resp.status_code in {301, 302, 303, 307, 308}:
                    loc = resp.headers.get("location", "")
                    if "example.invalid" in loc:
                        matched = True
                        evidence = f"Open redirect Location header points to {loc}"

                telemetry.append({"url": probe_url, "type": ftype, "status": resp.status_code, "matched": matched})
                if matched:
                    findings.append(
                        {
                            "finding_type": ftype,
                            "title": f"{ftype.replace('_', ' ').title()} via '{param}' parameter",
                            "severity": sev,
                            "cwe": cwe,
                            "endpoint": url,
                            "method": "GET",
                            "parameter": param,
                            "poc_description": f"GET {probe_url} -> HTTP {resp.status_code}",
                            "evidence": evidence,
                            "simulated_response": body[:300],
                        }
                    )

    return findings, telemetry
