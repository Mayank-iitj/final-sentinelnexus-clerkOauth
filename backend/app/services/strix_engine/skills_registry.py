"""Strix Playbook & Framework Knowledge Registry."""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml
from jinja2 import Environment, StrictUndefined
from loguru import logger

_KNOWLEDGE_DIR = Path(__file__).resolve().parent / "knowledge"
_FRONTMATTER_PATTERN = re.compile(r"^---\s*\r?\n(?P<body>.*?)\r?\n---\s*\r?\n", re.DOTALL)
_JINJA_ENV = Environment(
    autoescape=False,  # noqa: S701
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
    keep_trailing_newline=True,
)

INTERNAL_CATEGORIES = frozenset({"scan_modes", "coordination", "analysis"})

SCAN_MODE_CONFIGS: Dict[str, Dict[str, Any]] = {
    "quick": {
        "max_turns": 8,
        "max_workers": 2,
        "max_crawl_pages": 12,
        "max_probes_per_endpoint": 4,
        "default_vulnerabilities": [
            "sql_injection",
            "xss",
            "authentication_jwt",
            "information_disclosure",
            "open_redirect",
        ],
    },
    "standard": {
        "max_turns": 16,
        "max_workers": 4,
        "max_crawl_pages": 30,
        "max_probes_per_endpoint": 8,
        "default_vulnerabilities": [
            "sql_injection",
            "xss",
            "ssrf",
            "idor",
            "authentication_jwt",
            "broken_function_level_authorization",
            "path_traversal_lfi_rfi",
            "header_injection",
            "information_disclosure",
            "open_redirect",
            "csrf",
        ],
    },
    "deep": {
        "max_turns": 30,
        "max_workers": 6,
        "max_crawl_pages": 60,
        "max_probes_per_endpoint": 14,
        "default_vulnerabilities": [
            "sql_injection",
            "nosql_injection",
            "xss",
            "ssrf",
            "idor",
            "rce",
            "ssti",
            "xxe",
            "authentication_jwt",
            "broken_function_level_authorization",
            "mass_assignment",
            "insecure_deserialization",
            "path_traversal_lfi_rfi",
            "prototype_pollution",
            "race_conditions",
            "http_request_smuggling",
            "header_injection",
            "argument_injection",
            "information_disclosure",
            "business_logic",
            "csrf",
            "open_redirect",
            "llm_prompt_injection",
        ],
    },
    "diff": {
        "max_turns": 14,
        "max_workers": 3,
        "max_crawl_pages": 15,
        "max_probes_per_endpoint": 6,
        "default_vulnerabilities": [
            "sql_injection",
            "xss",
            "ssrf",
            "idor",
            "authentication_jwt",
            "broken_function_level_authorization",
            "mass_assignment",
            "rce",
            "information_disclosure",
        ],
    },
}

TECH_TO_SKILLS: Dict[str, List[str]] = {
    "fastapi": ["frameworks/fastapi", "vulnerabilities/mass_assignment", "vulnerabilities/ssrf"],
    "nextjs": ["frameworks/nextjs", "vulnerabilities/xss", "vulnerabilities/ssrf", "vulnerabilities/open_redirect"],
    "react": ["frameworks/nextjs", "vulnerabilities/xss", "vulnerabilities/browser_security"],
    "django": ["frameworks/django", "vulnerabilities/ssti", "vulnerabilities/sql_injection", "vulnerabilities/csrf"],
    "nestjs": ["frameworks/nestjs", "vulnerabilities/prototype_pollution", "vulnerabilities/mass_assignment"],
    "spring": ["frameworks/springboot", "vulnerabilities/insecure_deserialization", "vulnerabilities/ssti"],
    "springboot": ["frameworks/springboot", "vulnerabilities/insecure_deserialization", "vulnerabilities/ssti"],
    "graphql": ["protocols/graphql", "vulnerabilities/idor", "vulnerabilities/broken_function_level_authorization"],
    "oauth": ["protocols/oauth", "vulnerabilities/authentication_jwt", "vulnerabilities/open_redirect"],
    "clerk": ["protocols/oauth", "vulnerabilities/authentication_jwt", "vulnerabilities/idor"],
    "auth0": ["technologies/auth0", "protocols/oauth", "vulnerabilities/authentication_jwt"],
    "firebase": ["technologies/firebase", "vulnerabilities/broken_function_level_authorization"],
    "supabase": ["technologies/supabase", "vulnerabilities/idor", "vulnerabilities/sql_injection"],
    "aws": ["cloud/aws", "vulnerabilities/ssrf", "vulnerabilities/information_disclosure"],
    "kubernetes": ["cloud/kubernetes", "vulnerabilities/ssrf", "vulnerabilities/rce"],
    "llm": ["technologies/llm_applications", "vulnerabilities/llm_prompt_injection", "vulnerabilities/agentic_system_security"],
}


@dataclass(frozen=True)
class SkillInfo:
    name: str
    category: str
    key: str
    description: str
    path: Path
    is_internal: bool = False
    is_template: bool = False


def _parse_skill_file(path: Path) -> tuple[Dict[str, str], str]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    m = _FRONTMATTER_PATTERN.match(raw)
    if not m:
        return {}, raw.lstrip()
    try:
        parsed = yaml.safe_load(m.group("body"))
    except yaml.YAMLError as err:
        logger.warning(f"Invalid skill frontmatter in {path}: {err}")
        parsed = None
    if not isinstance(parsed, dict):
        return {}, raw[m.end():].lstrip()
    meta = {str(k): "" if v is None else str(v) for k, v in parsed.items()}
    return meta, raw[m.end():].lstrip()


class SkillRegistry:
    """Loads, indexes, and resolves Strix security playbooks and frameworks."""

    def __init__(self, knowledge_dir: Path | None = None) -> None:
        self.knowledge_dir = knowledge_dir or _KNOWLEDGE_DIR
        self._skills: Dict[str, SkillInfo] = {}
        self._by_name: Dict[str, List[SkillInfo]] = {}
        self._index()

    def _index(self) -> None:
        self._skills.clear()
        self._by_name.clear()
        if not self.knowledge_dir.is_dir():
            logger.warning(f"Strix knowledge directory not found: {self.knowledge_dir}")
            return
        for md_path in sorted(self.knowledge_dir.rglob("*.md")):
            if md_path.name in {"README.md", "__init__.py"} or md_path.name.startswith("__"):
                continue
            rel = md_path.relative_to(self.knowledge_dir)
            if len(rel.parts) == 1:
                category = "root"
            else:
                category = rel.parts[0]
            name = md_path.stem
            key = f"{category}/{name}"
            meta, _ = _parse_skill_file(md_path)
            desc = " ".join(meta.get("description", "").split())
            info = SkillInfo(
                name=name,
                category=category,
                key=key,
                description=desc,
                path=md_path,
                is_internal=category in INTERNAL_CATEGORIES,
                is_template=meta.get("template") == "jinja",
            )
            self._skills[key] = info
            self._by_name.setdefault(name, []).append(info)

    def list_skills(self, include_internal: bool = True) -> List[SkillInfo]:
        return [
            s for s in self._skills.values()
            if include_internal or not s.is_internal
        ]

    def grouped_skills(self, include_internal: bool = True) -> Dict[str, List[Dict[str, Any]]]:
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for info in self.list_skills(include_internal=include_internal):
            grouped.setdefault(info.category, []).append(
                {
                    "name": info.name,
                    "key": info.key,
                    "category": info.category,
                    "description": info.description,
                    "internal": info.is_internal,
                }
            )
        return grouped

    def resolve(self, skill_name: str) -> Optional[SkillInfo]:
        if "/" in skill_name:
            return self._skills.get(skill_name)
        matches = self._by_name.get(skill_name, [])
        return matches[0] if matches else None

    def load_body(
        self,
        skill_name: str,
        *,
        supports_images: bool = False,
        coverage_tools: bool = True,
    ) -> Optional[str]:
        info = self.resolve(skill_name)
        if info is None:
            return None
        _, body = _parse_skill_file(info.path)
        if info.is_template:
            try:
                body = _JINJA_ENV.from_string(body).render(
                    supports_images=supports_images,
                    coverage_tools=coverage_tools,
                )
            except Exception as err:
                logger.warning(f"Failed rendering template skill {info.key}: {err}")
        return body

    def load_many(self, skill_names: List[str], *, max_chars_per_skill: int = 3500) -> Dict[str, str]:
        loaded: Dict[str, str] = {}
        for name in skill_names:
            body = self.load_body(name)
            if body:
                loaded[name] = body[:max_chars_per_skill]
        return loaded

    def select_for_scan(
        self,
        *,
        scan_mode: str = "standard",
        detected_tech: Optional[List[str]] = None,
        requested_skills: Optional[List[str]] = None,
        has_source: bool = False,
    ) -> List[str]:
        mode = scan_mode if scan_mode in SCAN_MODE_CONFIGS else "standard"
        selected: List[str] = []
        seen: set[str] = set()

        def _add(key_or_name: str) -> None:
            info = self.resolve(key_or_name)
            if info and info.key not in seen:
                seen.add(info.key)
                selected.append(info.key)

        _add(f"scan_modes/{mode}")
        _add("analysis/counterevidence")
        _add("analysis/severity_calibration")
        if has_source:
            _add("analysis/source_aware_discovery")
            _add("analysis/fix_verification")
            _add("custom/source_aware_sast")
            _add("custom/dependency_cve_scanning")

        for vuln in SCAN_MODE_CONFIGS[mode]["default_vulnerabilities"]:
            _add(f"vulnerabilities/{vuln}")

        for tech in detected_tech or []:
            t_low = tech.lower().strip()
            for token, mapped in TECH_TO_SKILLS.items():
                if token in t_low:
                    for item in mapped:
                        _add(item)

        for req in requested_skills or []:
            _add(req)

        return selected


@lru_cache(maxsize=1)
def get_skill_registry() -> SkillRegistry:
    return SkillRegistry()
