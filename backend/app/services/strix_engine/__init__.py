"""
Strix Autonomous Pentesting Engine for SentinelNexus
=====================================================
Modular port of usestrix/strix core engine, algorithms, playbooks,
and verification pipelines adapted for FastAPI + async execution.
"""

from app.services.strix_engine.skills_registry import SkillRegistry, get_skill_registry

__all__ = ["SkillRegistry", "get_skill_registry"]
