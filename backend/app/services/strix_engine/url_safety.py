"""URL Safety & Scope Boundary Guardrails (ported from Strix url_safety.py)."""
from __future__ import annotations

import ipaddress
import socket
from typing import Tuple
from urllib.parse import SplitResult, urlsplit

_BLOCKED_METADATA_HOSTS = frozenset({
    "169.254.169.254",
    "metadata.google.internal",
    "metadata.goog",
    "100.100.100.200",
})


def _looks_numeric(label: str) -> bool:
    lowered = label.lower()
    if lowered.startswith("0x"):
        return len(lowered) > 2 and all(c in "0123456789abcdef" for c in lowered[2:])
    return bool(lowered) and all(c.isdigit() for c in lowered)


def parse_web_url(value: str) -> SplitResult | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if "://" not in cleaned:
        cleaned = f"https://{cleaned}"
    if "\\" in cleaned or any(c.isspace() for c in cleaned):
        return None
    try:
        parsed = urlsplit(cleaned)
        port = parsed.port
    except ValueError:
        return None
    hostname = parsed.hostname
    if (
        parsed.scheme not in {"http", "https"}
        or not hostname
        or parsed.username is not None
        or parsed.password is not None
        or "%" in parsed.netloc
    ):
        return None
    if port is not None and not (1 <= port <= 65535):
        return None
    return parsed


def validate_scan_target(
    target: str,
    *,
    allow_private_targets: bool = False,
) -> Tuple[bool, str, str]:
    """Validate an HTTP(S) target URL for active scanning.

    Returns (is_valid, normalized_url, reason).
    Rejects cloud metadata endpoints always, and rejects loopback/private
    RFC1918 addresses unless ``allow_private_targets=True``.
    """
    parsed = parse_web_url(target)
    if parsed is None:
        return False, "", "Invalid HTTP(S) target URL."

    hostname = (parsed.hostname or "").lower().rstrip(".")
    if hostname in _BLOCKED_METADATA_HOSTS:
        return False, "", f"Blocked cloud metadata host: {hostname}"

    if not allow_private_targets:
        if hostname == "localhost" or hostname.endswith((".localhost", ".local", ".internal")):
            return False, "", f"Private/local hostname '{hostname}' is blocked in production scope."
        try:
            ip = ipaddress.ip_address(hostname)
            if not ip.is_global:
                return False, "", f"Non-global IP address '{hostname}' is blocked by SSRF policy."
        except ValueError:
            labels = hostname.split(".")
            if len(labels) < 2 or all(_looks_numeric(lbl) for lbl in labels):
                return False, "", f"Ambiguous or single-label hostname '{hostname}' is blocked."
            try:
                resolved = socket.getaddrinfo(hostname, None)
                for _, _, _, _, sockaddr in resolved:
                    ip_str = sockaddr[0]
                    ip_obj = ipaddress.ip_address(ip_str)
                    if ip_obj.is_link_local or ip_obj.is_loopback or ip_obj.is_private:
                        return False, "", f"Target '{hostname}' resolves to non-global IP {ip_str}."
            except socket.gaierror:
                # Allow DNS resolution errors to be handled by the HTTP client later
                pass

    base = f"{parsed.scheme}://{parsed.netloc}{parsed.path.rstrip('/')}"
    return True, base, "ok"


def is_in_scope(candidate_url: str, root_url: str) -> bool:
    """Return True if candidate_url shares the same host (or subdomain) and web scheme."""
    c = parse_web_url(candidate_url)
    r = parse_web_url(root_url)
    if c is None or r is None:
        return False
    c_host = (c.hostname or "").lower().rstrip(".")
    r_host = (r.hostname or "").lower().rstrip(".")
    return c_host == r_host or c_host.endswith(f".{r_host}")
