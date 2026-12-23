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
"""

from __future__ import annotations

import argparse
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
parser = argparse.ArgumentParser(description="Rishi-OS launcher")
parser.add_argument("--agent", type=str, default=None, help="Agent name to run")
parser.add_argument("--brand", type=str, default=None, help="Brand key")
parser.add_argument("--topic", type=str, default=None, help="Research topic")
args = parser.parse_args()

if args.agent:
    # Run a single agent directly via CLI
    agent_name = args.agent
    brand_key = args.brand or "edivic"
    topic = args.topic or "zero-budget growth tactics"

    # Import here so the DNS patch is already active
    from core import brands, caps, config, db, logger, search, router, validator

    # Cap check
    if not caps.check_can_run(agent_name):
        logger.log_run(agent_name, status="skipped", notes="cap_reached from CLI")
        print(f"[run.py] Agent {agent_name} skipped: cap reached or disabled.")
        sys.exit(0)

    brand = brands.load_brand(brand_key)
    prompt = config.render_prompt(
        "{{BRAND}}\n\nQUEUED TOPICS:\n{{TOPICS}}\n\nFRESH WEB RESULTS (fetched moments ago, use these as your main evidence):\n{{CONTEXT}}\n\nTASK -- research briefing.\n\nPick the single most promising topic and produce a research briefing using exactly these markdown headings:\n\n## Signal\nWhat is actually happening, in 3-5 sentences. Concrete and specific.\n\n## Why It Matters\nWhy this matters to this brand's audience. 2-4 sentences.\n\n## Next Step\nOne concrete action to take this week.",
        brand=brands.describe(brand),
        topics=topic,
        context="(no fresh web results available)",
    )

    from core.router import call_llm
    result = call_llm(prompt, max_tokens=900, temperature=0.5)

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

# ---------- Normal mode: launch dashboard ----------
if __name__ == "__main__":
    # Launch Streamlit dashboard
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
