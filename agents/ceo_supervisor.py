"""Agent — ceo_supervisor.

Subclasses BaseAgent. Reads recent outputs and queued tasks from core.db
(fail-soft) plus the brand/topic. Outputs an executive daily briefing in Markdown.

Name in Supabase:  ceo_supervisor
"""

from typing import Optional

from agents.base import BaseAgent
from agents.registry import get_agent
from core import db
from core.config import settings


class CeoSupervisor(BaseAgent):
    """CEO supervisor: produces an executive daily briefing Markdown."""

    def __init__(self):
        super().__init__(
            name="ceo_supervisor",
            purpose="Daily cross-agent review and prioritisation",
        )

    # ── Execute ──────────────────────────────────────────────────────────────

    def execute(self, topic: str, brand: dict, extra: Optional[dict] = None) -> dict:
        """Produce an executive daily briefing Markdown.

        Sections:
        - Today's Top 3 Priorities
        - Pending Review Decisions
        - Risks & Bottlenecks
        - Next Agent Actions
        """

        # Fetch recent outputs and queued tasks (fail-soft)
        try:
            recent_outputs = db.list_outputs(limit=10)
        except Exception:
            recent_outputs = []
        try:
            queued_tasks = db.list_tasks(status="queued", limit=10)
        except Exception:
            queued_tasks = []

        # Format outputs summary
        output_lines = []
        for o in recent_outputs[:5]:
            oid = o.get("id", "")[:8]
            agent = o.get("agent", "")
            brand_name = o.get("brand", "")
            status = o.get("status", "")
            output_lines.append("- **{0}... {1} / {2}** — {3}".format(oid, agent, brand_name, status))

        # Format queued tasks summary
        task_lines = []
        for t in queued_tasks[:5]:
            pid = t.get("id", "")[:8]
            a = t.get("agent", "")
            payload = t.get("payload", {}) or {}
            topic_text = payload.get("topic", "")[:40] if isinstance(payload, dict) else ""
            task_lines.append("- **{0}... {1}** — {2}".format(pid, a, topic_text))

        brand_context = "Brand: **{name}** (voice: {voice})\\n".format(name=brand.get("name", ""), voice=brand.get("voice", ""))

        from core import llm

        prompt = """You are the CEO of a 7-agent AI operating system. Produce an executive daily
briefing Markdown for the team with exactly 4 sections (in this order):

1. Today's Top 3 Priorities
2. Pending Review Decisions
3. Risks & Bottlenecks
4. Next Agent Actions

Use the data below to inform the briefing.

Recent outputs:
{output_lines}

Queued tasks:
{task_lines}

Brand context:
{brand_context}

Write each section as 2-3 sentences. End with a brief 1-sentence summary after the 4 sections.
""".format(output_lines="\\n".join(output_lines) if output_lines else "*No recent outputs*", task_lines="\\n".join(task_lines) if task_lines else "*No queued tasks*", brand_context=brand_context)

        try:
            llm_resp = llm.generate(prompt, max_tokens=1024)
            content = llm_resp.content if llm_resp and llm_resp.content else ""
        except Exception as e:
            content = "LLM error: {0}".format(e)

        # Construct the markdown output
        lines = content.splitlines()
        # Parse sections
        sections = {
            "Today's Top 3 Priorities": "",
            "Pending Review Decisions": "",
            "Risks & Bottlenecks": "",
            "Next Agent Actions": "",
        }

        current_section = None
        for line in lines:
            stripped = line.strip()
            if not stripped:
                continue
            lower = stripped.lower()
            if lower.startswith("today's top") or lower.startswith("top 3 priorities"):
                current_section = "Today's Top 3 Priorities"
            elif lower.startswith("pending review") or lower.startswith("review decisions"):
                current_section = "Pending Review Decisions"
            elif lower.startswith("risks") or lower.startswith("bottlenecks"):
                current_section = "Risks & Bottlenecks"
            elif lower.startswith("next agent") or lower.startswith("next actions"):
                current_section = "Next Agent Actions"
            elif current_section:
                sections[current_section] += " " + stripped

        lines_out = []
        for sec_name, sec_text in sections.items():
            if sec_text.strip():
                lines_out.append("## {0}".format(sec_name))
                lines_out.append(sec_text.strip())
            else:
                lines_out.append("## {0}".format(sec_name))
                lines_out.append("")

        markdown = chr(10).join(lines_out)

        return {
            "raw": markdown,
            "clean": markdown,
            "source_url": None,
            "meta": {
                "topic": topic,
                "outputs_count": len(recent_outputs),
                "queued_tasks_count": len(queued_tasks),
                "model": llm_resp.model if llm_resp else "",
                "provider": llm_resp.provider if llm_resp else "",
            },
        }