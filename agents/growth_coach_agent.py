"""Agent — growth_coach_agent.

Subclasses BaseAgent. Uses brand context + topic to produce a practical growth
experiment plan in Markdown.

Name in Supabase:  growth_coach_agent
"""

from typing import Optional

from agents.base import BaseAgent


class GrowthCoachAgent(BaseAgent):
    """Growth coach: produces a practical growth experiment plan."""

    def __init__(self):
        super().__init__(
            name="growth_coach_agent",
            purpose="Personal progress and habit coaching",
        )

    # ── Execute ──────────────────────────────────────────────────────────────

    def execute(self, topic: str, brand: dict, extra: Optional[dict] = None) -> dict:
        """Produce a growth experiment plan in Markdown.

        Sections:
        - Primary Bottleneck
        - 3 Concrete 7-Day Experiments
        - KPIs to Track
        - Kill Criteria
        """

        voice = brand.get("voice", "")
        audience = brand.get("audience", "")
        always = brand.get("always", "")
        never = brand.get("never", "")

        brand_context = (
            f"Brand voice: {voice}\n"
            f"Target audience: {audience}\n"
            f"Always: {always}\n"
            f"Never: {never}\n"
        )

        from core import llm

        prompt = f"""You are a growth coach. Produce a practical growth experiment plan
in Markdown for a brand with the constraints above.

Topic: {topic}

Brand constraints:
{brand_context}

Write the plan in Markdown with exactly 4 sections, using these section headers
(in order):
1. Primary Bottleneck
2. 3 Concrete 7-Day Experiments
3. KPIs to Track
4. Kill Criteria

Under each section, provide exactly 1 bullet point (concise, actionable).
End with a brief 1-sentence summary after the 4 sections.
"""

        try:
            llm_resp = llm.generate(prompt, max_tokens=1024)
            content = llm_resp.content if llm_resp and llm_resp.content else ""
        except Exception as e:
            content = f"LLM error: {e}"

        # Construct the markdown output
        lines = content.split("\n")
        # Try to find and extract the 4 sections + summary
        sections = {
            "Primary Bottleneck": "",
            "3 Concrete 7-Day Experiments": "",
            "KPIs to Track": "",
            "Kill Criteria": "",
        }

        current_section = None
        for line in lines:
            stripped = line.strip()
            if not stripped:
                continue
            lower = stripped.lower()
            if lower.startswith("primary bottleneck"):
                current_section = "Primary Bottleneck"
            elif lower.startswith("3 concrete"):
                current_section = "3 Concrete 7-Day Experiments"
            elif lower.startswith("kpis to track") or lower.startswith("kips to track"):
                current_section = "KPIs to Track"
            elif lower.startswith("kill criteria"):
                current_section = "Kill Criteria"
            elif current_section and current_section != "Kill Criteria":
                # Accumulate text under current section
                sections[current_section] += " " + stripped
            elif current_section == "Kill Criteria":
                sections[current_section] = stripped

        # Build clean markdown
        lines_out = []
        for sec_name, sec_text in sections.items():
            if sec_text.strip():
                lines_out.append(f"## {sec_name}")
                lines_out.append(sec_text.strip())
            else:
                lines_out.append(f"## {sec_name}")
                lines_out.append("")

        markdown = "\n".join(lines_out)

        return {
            "raw": markdown,
            "clean": markdown,
            "source_url": None,
            "meta": {
                "topic": topic,
                "model": llm_resp.model if llm_resp else "",
                "provider": llm_resp.provider if llm_resp else "",
            },
        }