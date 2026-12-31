"""Agent — summarize_librarian.

Subclasses BaseAgent. Takes raw text, notes, article text, or a URL/topic and
distills it into a structured knowledge card. If the topic looks like an HTTP(S) URL,
optionally fetches plain text with httpx.get(url, timeout=10.0, follow_redirects=True),
safely strips HTML tags, cap at 8,000 chars; if fetch fails, fall back gracefully
to summarizing the topic text itself.
"""

import re
from typing import Optional

import httpx

from agents.base import BaseAgent


def _strip_html(text: str) -> str:
    """Remove HTML tags safely, preserving readable text content."""
    clean = re.sub(r'<script[^>]*>.*?</script>', '', text, flags=re.S)
    clean = re.sub(r'<style[^>>]*>.*?</style>', '', clean, flags=re.S)
    clean = re.sub(r'<[^>]+>', '', clean)
    entities = {
        '&amp;': '&',
        '&lt;': '<',
        '&gt;': '>',
        '&quot;': '"',
        '&#39;': "'",
    }
    for entity, char in entities.items():
        clean = clean.replace(entity, char)
    return clean.strip()


class SummarizeLibrarian(BaseAgent):
    """Summarize librarian: distills text/notes/URLs into structured knowledge cards."""

    def __init__(self):
        super().__init__(
            name="summarize_librarian",
            purpose="Compress long-form input into a library entry",
        )