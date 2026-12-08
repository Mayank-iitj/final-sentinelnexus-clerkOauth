"""SARIF 2.1.0 + STRIDE Exporter (ported from Strix strix/report/sarif.py)."""
from __future__ import annotations

import hashlib
import re
from pathlib import PurePosixPath
from typing import Any, Dict, List, Optional, Tuple

SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
SARIF_VERSION = "2.1.0"
TOOL_NAME = "SentinelNexus Strix Engine"
TOOL_INFORMATION_URI = "https://strix.ai"
_SYNTHETIC_LOCATION_URI = "SECURITY.md"

_SEVERITY_TO_LEVEL = {
    "critical": "error",
    "high": "error",
    "medium": "warning",
    "low": "note",
    "info": "note",
    "informational": "note",
    "none": "note",
}

_SEVERITY_TO_SCORE = {
    "critical": "9.5",
    "high": "8.0",
    "medium": "5.5",
    "low": "3.0",
    "info": "1.0",
    "informational": "1.0",
    "none": "0.0",
}

CWE_TO_STRIDE: Dict[str, Tuple[str, ...]] = {
    "287": ("S",),
    "290": ("S",),
    "294": ("S",),
    "306": ("S", "E"),
    "345": ("S", "T"),
    "346": ("S",),
    "352": ("T", "S"),
    "384": ("S",),
    "521": ("S",),
    "613": ("S",),
    "640": ("S",),
    "259": ("S", "I"),
    "798": ("S", "I"),
    "1391": ("S",),
    "20": ("T",),
    "73": ("T", "I"),
    "78": ("T", "E"),
    "79": ("T", "I"),
    "89": ("T",),
    "91": ("T",),
    "94": ("T", "E"),
    "434": ("T",),
    "502": ("T", "E"),
    "915": ("E", "T"),
    "918": ("T", "I"),
    "1336": ("T", "E"),
    "117": ("R",),
    "223": ("R",),
    "778": ("R",),
    "200": ("I",),
    "201": ("I",),
    "209": ("I",),
    "256": ("I",),
    "311": ("I",),
    "319": ("I",),
    "327": ("I",),
    "328": ("I",),
    "522": ("I",),
    "525": ("I",),
    "532": ("I",),
    "538": ("I",),
    "598": ("I",),
    "400": ("D",),
    "770": ("D",),
    "1333": ("D",),
    "269": ("E",),
    "284": ("E",),
    "285": ("E",),
    "639": ("E",),
    "732": ("E",),
    "862": ("E",),
    "863": ("E",),
    "1220": ("E",),
    "22": ("T", "I"),
    "611": ("I", "T"),
}
_DEFAULT_STRIDE_LEGS: Tuple[str, ...] = ("T", "I")

STRIDE_NAMES = {
    "S": "Spoofing",
    "T": "Tampering",
    "R": "Repudiation",
    "I": "Information Disclosure",
    "D": "Denial of Service",
    "E": "Elevation of Privilege",
}


def stride_legs_for_cwe(cwe: Optional[str]) -> Tuple[str, ...]:
    if not cwe:
        return _DEFAULT_STRIDE_LEGS
    digits = "".join(c for c in str(cwe) if c.isdigit())
    return CWE_TO_STRIDE.get(digits, _DEFAULT_STRIDE_LEGS) if digits else _DEFAULT_STRIDE_LEGS


def normalize_cwe(cwe: Optional[str]) -> Optional[str]:
    if not cwe:
        return None
    m = re.search(r"(\d+)", str(cwe))
    return f"CWE-{m.group(1)}" if m else None


def _is_safe_repo_relpath(path: str) -> bool:
    if not path or "://" in path or path.startswith("/") or "\\" in path:
        return False
    p = PurePosixPath(path)
    return not p.is_absolute() and ".." not in p.parts


def _rule_id(finding: Dict[str, Any]) -> str:
    cwe = normalize_cwe(finding.get("cwe"))
    if cwe:
        return cwe
    cve = finding.get("cve")
    if isinstance(cve, str) and cve.strip():
        return cve.strip().upper()
    ftype = str(finding.get("finding_type") or finding.get("id") or "strix-finding")
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", ftype).strip("-") or "strix-finding"


def _security_severity(finding: Dict[str, Any]) -> str:
    score = finding.get("cvss_score")
    if isinstance(score, (int, float)) and 0.0 <= float(score) <= 10.0:
        return f"{float(score):.1f}"
    sev = str(finding.get("severity") or "medium").lower()
    return _SEVERITY_TO_SCORE.get(sev, "5.5")


def _build_locations(finding: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], bool]:
    locs: List[Dict[str, Any]] = []
    code_locs = finding.get("code_locations") or []
    if isinstance(code_locs, list):
        for cl in code_locs:
            if not isinstance(cl, dict):
                continue
            fpath = str(cl.get("file") or "").replace("\\", "/")
            if _is_safe_repo_relpath(fpath):
                region: Dict[str, Any] = {"startLine": max(1, int(cl.get("start_line") or 1))}
                if cl.get("end_line"):
                    region["endLine"] = max(region["startLine"], int(cl["end_line"]))
                loc: Dict[str, Any] = {
                    "physicalLocation": {
                        "artifactLocation": {"uri": fpath, "uriBaseId": "%SRCROOT%"},
                        "region": region,
                    }
                }
                if cl.get("snippet"):
                    loc["physicalLocation"]["region"]["snippet"] = {"text": str(cl["snippet"])[:500]}
                locs.append(loc)

    endpoint = finding.get("endpoint") or finding.get("target")
    if not locs and isinstance(endpoint, str) and endpoint.strip():
        locs.append(
            {
                "physicalLocation": {
                    "artifactLocation": {"uri": _SYNTHETIC_LOCATION_URI, "uriBaseId": "%SRCROOT%"},
                    "region": {"startLine": 1},
                },
                "logicalLocations": [
                    {
                        "name": endpoint.strip()[:256],
                        "fullyQualifiedName": f"{finding.get('method', 'GET')} {endpoint.strip()}"[:256],
                        "kind": "endpoint",
                    }
                ],
            }
        )
        return locs, True

    if not locs:
        locs.append(
            {
                "physicalLocation": {
                    "artifactLocation": {"uri": _SYNTHETIC_LOCATION_URI, "uriBaseId": "%SRCROOT%"},
                    "region": {"startLine": 1},
                }
            }
        )
        return locs, True
    return locs, False


def _build_fixes(finding: Dict[str, Any]) -> List[Dict[str, Any]]:
    fixes: List[Dict[str, Any]] = []
    for cl in finding.get("code_locations") or []:
        if not isinstance(cl, dict):
            continue
        fpath = str(cl.get("file") or "").replace("\\", "/")
        if not _is_safe_repo_relpath(fpath) or not cl.get("fix_after"):
            continue
        start = max(1, int(cl.get("start_line") or 1))
        end = max(start, int(cl.get("end_line") or start))
        fixes.append(
            {
                "description": {"text": f"Apply SentinelNexus Strix remediation in {fpath}"},
                "artifactChanges": [
                    {
                        "artifactLocation": {"uri": fpath, "uriBaseId": "%SRCROOT%"},
                        "replacements": [
                            {
                                "deletedRegion": {"startLine": start, "endLine": end},
                                "insertedContent": {"text": str(cl["fix_after"])},
                            }
                        ],
                    }
                ],
            }
        )
    return fixes


def build_sarif_report(
    vulnerability_reports: List[Dict[str, Any]],
    *,
    tool_version: str = "1.8.0-strix-port",
    repository_context: Optional[Dict[str, Any]] = None,
    coverage: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Generate an OASIS SARIF 2.1.0 document with CWE, CVSS, STRIDE tags, fixes, and coverage."""
    rules_by_id: Dict[str, Dict[str, Any]] = {}
    rule_index_by_id: Dict[str, int] = {}
    results: List[Dict[str, Any]] = []

    for report in vulnerability_reports:
        rule_id = _rule_id(report)
        cwe = normalize_cwe(report.get("cwe"))
        stride_legs = stride_legs_for_cwe(cwe or rule_id)
        sev = str(report.get("severity") or "medium").lower()
        level = _SEVERITY_TO_LEVEL.get(sev, "warning")

        if rule_id not in rules_by_id:
            rule_index_by_id[rule_id] = len(rules_by_id)
            title = str(report.get("title") or report.get("finding_type") or rule_id)
            desc = str(report.get("description") or report.get("message") or title)
            remediation = str(report.get("remediation") or report.get("remediation_steps") or "")
            tags = ["security", *(f"stride:{leg}" for leg in stride_legs)]
            if cwe:
                tags.append(f"external/cwe/{cwe.lower()}")
            rule_obj: Dict[str, Any] = {
                "id": rule_id,
                "name": re.sub(r"[^A-Za-z0-9]+", "", title.title())[:64] or rule_id,
                "shortDescription": {"text": title},
                "fullDescription": {"text": desc},
                "defaultConfiguration": {"level": level},
                "help": {
                    "text": remediation or desc,
                    "markdown": f"**{title}**\n\n{desc}\n\n**Remediation:** {remediation}" if remediation else desc,
                },
                "properties": {
                    "security-severity": _security_severity(report),
                    "tags": tags,
                    "stride": [STRIDE_NAMES[leg] for leg in stride_legs],
                },
            }
            if cwe:
                num = cwe.split("-")[1]
                rule_obj["helpUri"] = f"https://cwe.mitre.org/data/definitions/{num}.html"
            rules_by_id[rule_id] = rule_obj

        locations, is_synthetic = _build_locations(report)
        fp_seed = f"{rule_id}|{report.get('endpoint', '')}|{report.get('finding_type', '')}|{report.get('parameter', '')}"
        primary_fp = hashlib.sha256(fp_seed.encode()).hexdigest()[:32]
        res: Dict[str, Any] = {
            "ruleId": rule_id,
            "ruleIndex": rule_index_by_id[rule_id],
            "level": level,
            "kind": "fail",
            "message": {
                "text": str(
                    report.get("description")
                    or report.get("message")
                    or report.get("title")
                    or rule_id
                )
            },
            "locations": locations,
            "partialFingerprints": {"primaryLocationLineHash": primary_fp},
            "properties": {
                "security-severity": _security_severity(report),
                "synthetic_location": is_synthetic,
                "stride": list(stride_legs),
                "strix": {
                    k: report[k]
                    for k in (
                        "id",
                        "finding_type",
                        "severity",
                        "cvss_score",
                        "cvss_vector",
                        "endpoint",
                        "method",
                        "parameter",
                        "cwe",
                        "poc_description",
                        "counterevidence",
                        "confidence",
                    )
                    if report.get(k) not in (None, "")
                },
            },
        }
        fixes = _build_fixes(report)
        if fixes:
            res["fixes"] = fixes
        results.append(res)

    if coverage and isinstance(coverage.get("agent_reported"), list):
        cov_rule_id = "STRIX-COVERAGE"
        if cov_rule_id not in rules_by_id:
            rule_index_by_id[cov_rule_id] = len(rules_by_id)
            rules_by_id[cov_rule_id] = {
                "id": cov_rule_id,
                "name": "StrixCoverageLedger",
                "shortDescription": {"text": "Security surface coverage attestation"},
                "defaultConfiguration": {"level": "note"},
                "properties": {"tags": ["coverage"]},
            }
        for row in coverage["agent_reported"]:
            outcome = row.get("outcome", "needs_follow_up")
            if outcome in {"no_issue_found", "ruled_out"}:
                kind = "pass"
            elif outcome == "not_applicable":
                kind = "notApplicable"
            elif outcome == "needs_follow_up":
                kind = "open"
            else:
                continue
            results.append(
                {
                    "ruleId": cov_rule_id,
                    "ruleIndex": rule_index_by_id[cov_rule_id],
                    "level": "note",
                    "kind": kind,
                    "message": {
                        "text": f"[{row.get('outcome_label', outcome)}] {row.get('vulnerability_class')} on {row.get('surface')}: {row.get('evidence', '')}"
                    },
                    "locations": [
                        {
                            "physicalLocation": {
                                "artifactLocation": {"uri": _SYNTHETIC_LOCATION_URI, "uriBaseId": "%SRCROOT%"},
                                "region": {"startLine": 1},
                            }
                        }
                    ],
                }
            )

    run: Dict[str, Any] = {
        "tool": {
            "driver": {
                "name": TOOL_NAME,
                "version": tool_version,
                "informationUri": TOOL_INFORMATION_URI,
                "rules": list(rules_by_id.values()),
            }
        },
        "results": results,
    }
    if coverage:
        run["invocations"] = [
            {
                "executionSuccessful": bool(coverage.get("complete", False)),
                "properties": {
                    "run_status": coverage.get("run_status"),
                    "gap_count": coverage.get("summary", {}).get("gap_count", 0),
                },
            }
        ]
    if repository_context:
        uri = repository_context.get("repositoryUri")
        if uri:
            prov: Dict[str, Any] = {"repositoryUri": uri}
            if repository_context.get("commitSha"):
                prov["revisionId"] = repository_context["commitSha"]
            if repository_context.get("branch"):
                prov["branch"] = repository_context["branch"]
            run["versionControlProvenance"] = [prov]

    return {
        "$schema": SARIF_SCHEMA,
        "version": SARIF_VERSION,
        "runs": [run],
    }
