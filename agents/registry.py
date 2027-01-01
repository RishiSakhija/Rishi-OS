"""Rishi-OS v2 agent registry — single source of truth for implemented agents."""

from typing import Dict, Type, List
from agents.base import BaseAgent

#: Registered agents mapped by their exact Supabase `name` value.
AGENTS: Dict[str, Type[BaseAgent]] = {
    "research_agent": None,
    "idea_strategist": None,
    "summarize_librarian": None,
    "packaging_studio": None,
    "growth_coach_agent": None,
    "analytics_auditor": None,
    "ceo_supervisor": None,
}


def register_agent(name: str, cls: Type[BaseAgent]) -> None:
    """Register an agent class under *name*."""
    AGENTS[name] = cls


def get_agent(name: str) -> Type[BaseAgent]:
    """Return the agent class for *name*, or raise KeyError."""
    cls = AGENTS.get(name)
    if cls is None:
        raise KeyError(f"Agent '{name}' not registered")
    return cls


def list_implemented_agents() -> List[str]:
    """Return the list of agent names currently registered."""
    return [name for name, cls in AGENTS.items() if cls is not None]


# Auto-register all known agents on module import
from agents.idea_strategist import IdeaStrategist  # noqa: F401
from agents.summarize_librarian import SummarizeLibrarian  # noqa: F401
from agents.packaging_studio import PackagingStudio  # noqa: F401
from agents.growth_coach_agent import GrowthCoachAgent  # noqa: F401
from agents.analytics_auditor import AnalyticsAuditor  # noqa: F401
from agents.ceo_supervisor import CeoSupervisor  # noqa: F401

register_agent("idea_strategist", IdeaStrategist)
register_agent("summarize_librarian", SummarizeLibrarian)
register_agent("packaging_studio", PackagingStudio)
register_agent("growth_coach_agent", GrowthCoachAgent)
register_agent("analytics_auditor", AnalyticsAuditor)
register_agent("ceo_supervisor", CeoSupervisor)
register_agent("research_agent", None)  # will be set after import
from agents.research_agent import ResearchAgent  # noqa: F401
register_agent("research_agent", ResearchAgent)