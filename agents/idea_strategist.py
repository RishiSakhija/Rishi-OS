"""Agent — idea_strategist.

Subclasses BaseAgent. Takes a topic/signal + brand rules and optionally pulls the
latest 2 research_agent outputs for that brand as grounding context.
Generates 5 high-signal content/growth campaign angles in crisp Markdown.
"""

from typing import Optional

from agents.base import BaseAgent


class IdeaStrategist(BaseAgent):
    """Idea strategist: turns a signal into 5 ranked content angles."""

    def __init__(self):
        super().__init__(
            name="idea_strategist",
            purpose="Turn signal into ranked content angles",
        )