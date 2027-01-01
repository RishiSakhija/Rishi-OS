"""Agent — analytics_auditor.

Subclasses BaseAgent. Reads recent rows from core.db.list_outputs(limit=20) and
core.db.list_logs(limit=20) (fail-soft if empty) plus the topic/brand context.
Outputs an operational audit in Markdown.

Name in Supabase:  analytics_auditor
"""

from typing import Optional

from agents.base import BaseAgent
from agents.registry import get_agent
from core import db
from core.config import settings


class AnalyticsAuditor(BaseAgent):
    """Analytics auditor: produces an operational audit Markdown from outputs + logs."""

    def __init__(self):
        super().__init__(
            name="analytics_auditor",
            purpose="Read metrics, report what worked",
        )

    # ── Helpers ──────────────────────────────────────────────────────────────

    def _format_outputs(self, outputs: list) -> str:
        """Format a list of output dicts into a markdown summary."""
        if not outputs:
            return "*No outputs found*"
        lines = []
        for o in outputs[:20]:
            agent = o.get("agent", "")
            brand = o.get("brand", "")
            status = o.get("status", "")
            created = o.get("created_at", "")[:10] if o.get("created_at") else ""
            snippets = (o.get("clean") or o.get("raw", "")[:60].replace("\n", " "))
            lines.append(f"- **{agent} / {brand}** — {status} — {created} — {snippets}")
        return "\n".join(lines)

    def _format_logs(self, logs: list) -> str:
        """Format a list of log dicts into a markdown summary."""
        if not logs:
            return "*No logs found*"
        lines = []
        for l in logs[:20]:
            agent = l.get("agent", "")
            status = l.get("status", "")
            provider = l.get("provider", "") or "(unknown)"
            duration = l.get("duration_ms", "")
            notes = (l.get("notes", "")[:40].replace("\n", " "))
            lines.append(f"- **{agent}** — {status} — {provider} — {duration}ms — {notes}")
        return "\n".join(lines)

    # ── Execute ──────────────────────────────────────────────────────────────

    def execute(self, topic: str, brand: dict, extra: Optional[dict] = None) -> dict:
        """Produce an operational audit Markdown from outputs and logs."""

        # Fetch recent outputs and logs (fail-soft)
        try:
            outputs = db.list_outputs(limit=20)
        except Exception:
            outputs = []
        try:
            logs = db.list_logs(limit=20)
        except Exception:
            logs = []

        outputs_text = self._format_outputs(outputs)
        logs_text = self._format_logs(logs)

        voice = brand.get("voice", "")
        audience = brand.get("audience", "")
        brand_context = f"Brand voice: {voice}\nTarget audience: {audience}\n"

        from core import llm

        prompt = f"""You are an analytics auditor. Produce an operational audit Markdown
from the outputs and logs data below, with the brand context.

Brand context:
{brand_context}

Recent outputs:
{outputs_text}

Recent logs:
{logs_text}

Produce an operational audit in Markdown with exactly these 4 sections (in order):
1. Pipeline Health
2. Approval & Output Quality Signals
3. Latency / Provider Observations
4. Top 3 Fixes

Each section should be 2-3 concise sentences. End with a brief 1-sentence summary.
"""

        try:
            llm_resp = llm.generate(prompt, max_tokens=1024)
            content = llm_resp.content if llm_resp and llm_resp.content else ""
        except Exception as e:
            content = f"LLM error: {e}"

        # Construct the markdown output
        lines = content.split("\n")
        # Simple section parsing
        sections = {
            "Pipeline Health": "",
            "Approval & Output Quality Signals": "",
            "Latency / Provider Observations": "",
            "Top 3 Fixes": "",
        }

        current_section = None
        for line in lines:
            stripped = line.strip()
            if not stripped:
                continue
            lower = stripped.lower()
            if lower.startswith("pipeline health"):
                current_section = "Pipeline Health"
            elif lower.startswith("approval") or lower.startswith("output quality"):
                current_section = "Approval & Output Quality Signals"
            elif lower.startswith("latency") or lower.startswith("provider"):
                current_section = "Latency / Provider Observations"
            elif lower.startswith("top 3 fixes") or lower.startswith("top three fixes"):
                current_section = "Top 3 Fixes"
            elif current_section:
                sections[current_section] += " " + stripped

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
                "outputs_count": len(outputs),
                "logs_count": len(logs),
                "model": llm_resp.model if llm_resp else "",
                "provider": llm_resp.provider if llm_resp else "",
            },
        }