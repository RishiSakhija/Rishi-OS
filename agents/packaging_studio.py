"""Agent — packaging_studio.

Subclasses BaseAgent. Takes an idea/topic + brand voice (always/never strictly enforced)
and optionally reads the latest idea_strategist output for that brand as context.
Outputs ready-to-post platform deliverables in clean Markdown.
"""

from typing import Optional

from agents.base import BaseAgent


class PackagingStudio(BaseAgent):
    """Packaging studio: turns ideas into ready-to-post platform deliverables."""

    def __init__(self):
        super().__init__(
            name="packaging_studio",
            purpose="Draft platform-ready posts from one angle",
        )