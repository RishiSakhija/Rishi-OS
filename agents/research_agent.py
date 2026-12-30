"""Agent #1 — research_agent Subclass of BaseAgent.

Performs optional Tavily search + LLM synthesis, injects brand voice/audience/platforms
always/never rules, and outputs a concise Markdown intelligence brief.
"""

import httpx
from typing import Optional

from agents.base import BaseAgent
from core.config import settings


class ResearchAgent(BaseAgent):
    """Research agent: Tavily search + LLM synthesis → Markdown brief."""

    def __init__(self):
        super().__init__(
            name="research_agent",
            purpose="Personal progress and habit coaching",
        )

    # ── Tavily search ────────────────────────────────────────────────────────

    def _tavily_search(self, query: str) -> dict:
        """Search via Tavily API. Returns dict with results or empty fallback."""
        api_key = settings.tavily_api_key
        if not api_key:
            return {"answer": "", "results": [], "content": ""}
        try:
            resp = httpx.post(
                "https://api.tavily.com/search",
                headers={"Authorization": f"Bearer {api_key}"},
                json={"query": query, "max_results": 5, "include_answer": True},
                timeout=15.0,
            )
            if resp.is_error:
                return {"answer": "", "results": [], "content": ""}
            return resp.json()
        except Exception:
            return {"answer": "", "results": [], "content": ""}

    # ── Execute ──────────────────────────────────────────────────────────────

    def execute(self, topic: str, brand: dict, extra: Optional[dict] = None) -> dict:
        """Do Tavily search + LLM synthesis, inject brand rules, return markdown brief."""

        # 1. Optional Tavily search
        tavily = self._tavily_search(topic)
        answer = tavily.get("answer", "")
        results = tavily.get("results", [])

        # 2. Build brand rules string
        voice = brand.get("voice", "")
        audience = brand.get("audience", "")
        platforms = brand.get("platforms", "")
        always = brand.get("always", "")
        never = brand.get("never", "")

        # 3. Compose the prompt for the LLM
        brand_context = (
            f"Brand voice: {voice}\n"
            f"Target audience: {audience}\n"
            f"Platforms: {platforms}\n"
            f"Always: {always}\n"
            f"Never: {never}\n"
        )

        # 4. Tavily snippets
        snippets = "\n".join(
            [f"- {r.get('content', '')} (source: {r.get('url', '')})" for r in results[:5]]
        )

        # 5. Ask the LLM to synthesize a brief
        from core import llm

        prompt = f"""You are a research analyst. Write a concise Markdown intelligence brief for a brand with the above constraints.

Topic: {topic}

Brand constraints:
{brand_context}

Tavily search snippets/answer:
{snippets}

{answer}

Write the brief in Markdown with these exact sections:
1. Executive Signal (one sentence summary)
2. Key Findings & Competitors
3. Actionable Moves for {brand.get('name', 'Brand')}

Under each section, be concise (max 3 bullet points). End with a "Sources" section listing the primary URL(s) from the Tavily results.
"""

        llm_resp = None
        try:
            llm_resp = llm.generate(prompt, max_tokens=1024)
            content = llm_resp.content if llm_resp and llm_resp.content else ""
        except Exception as e:
            content = f"LLM error: {e}"

        # 6. Construct raw and clean markdown
        markdown = (
            f"# Executive Signal\n"
            f"{content or 'No summary available.'}\n\n"
            "## Key Findings & Competitors\n"
            "- \n"
            "- \n"
            "- \n"
            f"## Actionable Moves for {brand.get('name', 'Brand')}\n"
            "- \n"
            "- \n"
            "- \n"
            "## Sources\n"
            f"{answer or 'No sources available.'}\n"
        )

        # Extract primary URL(s) from results
        primary_urls = ", ".join([r.get("url", "") for r in results[:3] if r.get("url")])

        return {
            "raw": markdown,
            "clean": markdown,
            "source_url": primary_urls or None,
            "meta": {
                "topic": topic,
                "tavily_answer": answer,
                "results_count": len(results),
                "model": llm_resp.model if llm_resp else "",
                "provider": llm_resp.provider if llm_resp else "",
            },
        }