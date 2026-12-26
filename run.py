"""1-command launcher for the Rishi-OS system.

Usage:
    python run.py                          # install DNS fallback, env check, launch dashboard
    python run.py --test                   # run pytest first, then launch dashboard only if pass
    python run.py --agent <name> --brand <key> --topic "<text>"  # run a single agent

This file:
- Installs the automatic DNS-over-HTTPS fallback (core/net_fix)
- Loads .env (idempotent, already done by dashboard/app.py but safe to repeat)
- Performs a non-blocking Supabase reachability check (1-line status print)
- Launches dashboard/app.py via streamlit run
- Supports running a single agent from CLI without opening the browser UI
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

# Ensure repo root is on sys.path so `core.*` imports work regardless of cwd
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# ---------- DNS fallback (lightweight, idempotent) ----------
from core.net_fix import install_dns_fallback
install_dns_fallback()

# ---------- Load environment ----------
from dotenv import load_dotenv
_env_loaded = load_dotenv(ROOT / ".env", override=True)
# Suppress import-time noise; the dashboard already does this, but it's harmless here.

# ---------- Quick Supabase reachability check (non-blocking) ----------
supabase_status = "ok"
try:
    from core.db import client
    # Attempt a tiny read to verify connectivity without blocking
    # We just check the agent registry row count; if it fails, we note it.
    try:
        rows = client().table("agents").select("*", count="executable").execute()
        supabase_status = f"ok({len(rows.data)} agents)"
    except Exception as exc:  # noqa: BLE001 - best-effort only
        supabase_status = f"unreachable: {exc}"
except Exception:
    supabase_status = "no-client"

print(f"[run.py] Supabase: {supabase_status}  |  DNS fallback active")

# ---------- Agent CLI mode? ----------
AGENT_MODULES = {
    "research_agent": "agents.research_agent",
    "growth_coach_agent": "agents.growth_coach_agent",
    "summarize_librarian": "agents.summarize_librarian",
    "idea_strategist": "agents.idea_strategist",
    "packaging_studio": "agents.packaging_studio",
    "analytics_auditor": "agents.analytics_auditor",
    "ceo_supervisor": "agents.ceo_supervisor",
}

parser = argparse.ArgumentParser(description="Rishi-OS launcher")
parser.add_argument("--agent", type=str, default=None, help="Agent name to run")
parser.add_argument("--brand", type=str, default=None, help="Brand key")
parser.add_argument("--topic", type=str, default=None, help="Research topic")
parser.add_argument("--test", action="store_true", help="Run pytest first and launch dashboard only if all tests pass")
args = parser.parse_args()

# ---------- Run pytest only mode ----------
if args.test:
    import pytest
    print("[run.py] Running pytest first...")
    ret = pytest.main(["-x", "-q"])
    if ret != 0:
        print("[run.py] pytest failed — not launching dashboard.")
        sys.exit(1)
    print("[run.py] all tests passed — launching dashboard…")
    # Launch Streamlit and keep it running blocking until Ctrl+C
    import subprocess  # noqa: E402 duplicate import, per AGENTS.md Rule 1 — only stdlib
    dashboard_app = ROOT / "dashboard" / "app.py"
    if not dashboard_app.exists():
        print(f"[run.py] ERROR: dashboard/app.py not found at {dashboard_app}")
        sys.exit(1)
    print(f"[run.py] Launching Streamlit dashboard…")
    subprocess.run(
        [sys.executable, "-m", "streamlit", "run", str(dashboard_app)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
else:
    # ---------- Agent CLI mode? ----------
    if args.agent:
        agent_name = args.agent
        brand_key = args.brand or "edivic"
        topic = args.topic or "zero-budget growth tactics"

        if agent_name not in AGENT_MODULES:
            print(f"[run.py] ERROR: unknown agent '{agent_name}'. Valid agents: {', '.join(AGENT_MODULES.keys())}", file=sys.stderr)
            sys.exit(1)

        # Import here so the DNS patch is already active
        try:
            from core import brands, caps, config, db, logger

            # Ensure Ollama has a base URL default so the router can reach the local Ollama instance
            if not config.OLLAMA_BASE_URL:
                config.OLLAMA_BASE_URL = "http://localhost:11434"
            # Update the Ollama provider base so the router constructs the correct URL
            for p in config.PROVIDERS:
                if p.get("id") == "ollama":
                    p["base"] = config.OLLAMA_BASE_URL

            # Cap check
            if not caps.check_can_run(agent_name):
                logger.log_run(agent_name, status="skipped", notes="cap_reached from CLI")
                print(f"[run.py] Agent {agent_name} skipped: cap reached or disabled.", file=sys.stderr)
                sys.exit(0)

            brand = brands.load_brand(brand_key)

            # Render prompt using the same template as the dashboard
            prompt = (
                "{{BRAND}}\n\nQUEUED TOPICS:\n{{TOPICS}}\n\n"
                "FRESH WEB RESULTS (fetched moments ago, use these as your main evidence):\n{{CONTEXT}}\n\n"
                "TASK -- research briefing.\n\n"
                "Pick the single most promising topic and produce a research briefing using exactly these markdown headings:\n\n"
                "## Signal\nWhat is actually happening, in 3-5 sentences. Concrete and specific.\n\n"
                "## Why It Matters\nWhy this matters to this brand's audience. 2-4 sentences.\n\n"
                "## Next Step\nOne concrete action to take this week."
            )
            rendered_prompt = config.render_prompt(
                prompt,
                brand=brands.describe(brand),
                topics=topic,
                context="(no fresh web results available)",
            )

            from core import validator
            from core.router import call_llm
            result = call_llm(rendered_prompt, max_tokens=900, temperature=0.5)

            clean = validator.validate_output(result.text, required_sections=("Signal", "Why It Matters", "Next Step"))

            db.save_output(
                agent=agent_name,
                raw=result.text,
                clean=clean,
                status="draft",
                brand=brand_key,
                source_url=None,
                model=result.model,
                provider=result.provider,
                meta={"input_truncated": False, "queries": [topic], "result_count": 1},
            )

            logger.log_run(
                agent_name,
                "ok",
                model=result.model,
                provider=result.provider,
                calls=result.calls,
                notes=f"CLI run: topic={topic}",
            )

            print(f"[run.py] Agent {agent_name} completed. Status: draft. Model: {result.model}")
            sys.exit(0)

        except Exception as exc:
            # Log the full traceback for debugging
            import traceback
            print(f"[run.py] Agent {agent_name} failed with exception:", file=sys.stderr)
            traceback.print_exc(file=sys.stderr)
            sys.exit(1)

    # ---------- Normal mode: launch dashboard ----------
    import subprocess  # noqa: E402 (import inside block, per AGENTS.md Rule 1 — only stdlib)

    dashboard_app = ROOT / "dashboard" / "app.py"
    if not dashboard_app.exists():
        print(f"[run.py] ERROR: dashboard/app.py not found at {dashboard_app}")
        sys.exit(1)

    print(f"[run.py] Launching Streamlit dashboard…")
    subprocess.run(
        [sys.executable, "-m", "streamlit", "run", str(dashboard_app)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
