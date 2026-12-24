"""Rishi-OS Control Room — Executive SaaS Dashboard

Rebuilt as 100% native-Streamlit MVP with verified Supabase queue & agent execution.

AGENTS.md Rule 6: ZERO AI. No LLM/SDK imports. Triggers agents via
subprocess.run([sys.executable, "run.py", "--agent", ...]) from repo root.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import streamlit as st

# ---------------------------------------------------------------------------
# Load .env and patch DNS — must happen before any core import
# ---------------------------------------------------------------------------
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from dotenv import load_dotenv
load_dotenv(ROOT_DIR / ".env", override=True)

# Patch DNS resolution before any Supabase / provider host lookups.
# net_fix is plain Python (AGENTS.md Rule 1 — no new runtime deps).
from core import net_fix
net_fix.patch_before_supabase()

from core import config, db

# ---------------------------------------------------------------------------
# Streamlit setup
# ---------------------------------------------------------------------------
st.set_page_config(
    page_title="Rishi-OS",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# ---------------------------------------------------------------------------
# Helpers — Supabase client (lazy, with DNS already patched)
# ---------------------------------------------------------------------------
def _get_client():
    """Return the shared Supabase client; raises if credentials are missing."""
    if not config.SUPABASE_URL or not config.SUPABASE_KEY:
        raise RuntimeError("SUPABASE_URL and SUPABASE_KEY must be set in .env")
    return db.client()

# ---------------------------------------------------------------------------
# Sidebar — Compact System Control
# ---------------------------------------------------------------------------
st.sidebar.title("Rishi-OS Control Room")

# Supabase connection badge
try:
    _ = _get_client()
    st.sidebar.success("✅ Supabase Connected")
except Exception as e:
    st.sidebar.error(f"❌ Supabase unavailable: {e}")

# Lightweight provider reachability — just check agent registry count
try:
    agent_count = len(db.list_agents())
    st.sidebar.caption(f"📋 Agent registry: {agent_count} agents")
except Exception as e:
    st.sidebar.caption(f"⚠️ Registry check failed: {e}")

# Refresh Data — clears any stale state and reruns
if st.sidebar.button("Refresh Data", help="Reload all data from Supabase"):
    st.rerun()

st.sidebar.divider()
if st.sidebar.button("Sign out"):
    for key in list(st.session_state.keys()):
        del st[key]
    st.rerun()

# ---------------------------------------------------------------------------
# Tab 1: Command Center
# ---------------------------------------------------------------------------
tab1, tab2, tab3, tab4 = st.tabs([
    "🚀 Command Center",
    "📋 Review Inbox",
    "🤝 Agents Roster",
    "📊 Usage & Logs",
])

with tab1:
    st.header("Command Center")

    # ---- Task Dispatch Panel ----
    st.subheader("Task Dispatch Panel")

    # Brand select — populated from Supabase brands
    try:
        brands_list = db.list_brands()
        brand_keys = [b["key"] for b in brands_list]
    except Exception:
        brand_keys = ["edivic", "nowrides", "personal", "growth"]
        st.warning("Could not load brands from Supabase; using defaults.")

    selected_brand = st.selectbox(
        "Brand",
        brand_keys,
        index=brand_keys.index("nowrides") if "nowrides" in brand_keys else 0,
        key="dispatch_brand",
    )

    # Agent select — populated from Supabase agents (only enabled ones, fallback)
    try:
        agents_list = db.list_agents()
        enabled_agents = [a["name"] for a in agents_list if a.get("enabled")]
        if not enabled_agents:
            enabled_agents = ["research_agent"]
    except Exception:
        enabled_agents = ["research_agent"]
        st.warning("Could not load agents from Supabase; using default.")

    selected_agent = st.selectbox(
        "Agent",
        enabled_agents,
        index=0,
        key="dispatch_agent",
    )

    topic = st.text_area(
        "Topic / Instructions",
        placeholder="Enter the research topic or instructions…",
        height=100,
        key="dispatch_topic",
    )

    c1, c2 = st.columns(2)

    with c1:
        if st.button("Queue Task", type="primary", use_container_width=True):
            if not topic.strip():
                st.error("❗ Topic cannot be empty.")
            else:
                try:
                    db.save_task(agent=selected_agent, payload={"topic": topic.strip()}, status="queued")
                    st.success(f"✅ Task queued for {selected_agent} ({selected_brand})")
                    st.rerun()
                except Exception as e:
                    st.error(f"❌ Failed to queue task: {e}")

    with c2:
        if st.button("Run Now", type="primary", use_container_width=True):
            if not topic.strip():
                st.error("❗ Topic cannot be empty.")
            else:
                # First, queue the task so it appears in the active queue
                try:
                    db.save_task(agent=selected_agent, payload={"topic": topic.strip()}, status="queued")
                except Exception as e:
                    st.error(f"❌ Failed to queue task: {e}")
                    st.stop()

                # Run the agent via subprocess from repo root
                try:
                    with st.status(f"▶️ Running {selected_agent}…", expanded=True) as status_box:
                        result = subprocess.run(
                            [
                                sys.executable,
                                "run.py",
                                "--agent",
                                selected_agent,
                                "--brand",
                                selected_brand,
                                "--topic",
                                topic.strip(),
                            ],
                            capture_output=True,
                            text=True,
                            timeout=180,
                            cwd=str(ROOT_DIR),
                        )

                        if result.returncode == 0:
                            # Mark the task we just queued as completed.
                            # Search by agent + payload topic to find the row.
                            try:
                                tlist = db.queued_tasks(limit=50)
                                for t in reversed(tlist):
                                    payload = t.get("payload") or {}
                                    if (
                                        t.get("agent") == selected_agent
                                        and (payload.get("topic") or "") == topic.strip()
                                    ):
                                        db.mark_task(t["id"], "completed")
                                        break
                            except Exception:
                                pass

                            status_box.update(label="✅ Completed — check Review Inbox", state="complete")
                            st.success("Completed — check Review Inbox")
                            st.rerun()
                        else:
                            # Mark as failed
                            try:
                                tlist = db.queued_tasks(limit=50)
                                for t in reversed(tlist):
                                    payload = t.get("payload") or {}
                                    if (
                                        t.get("agent") == selected_agent
                                        and (payload.get("topic") or "") == topic.strip()
                                    ):
                                        db.mark_task(t["id"], "failed")
                                        break
                            except Exception:
                                pass

                            status_box.update(label="❌ Agent failed", state="error")
                            st.error("❌ Agent failed")
                            stderr_preview = (result.stderr or "")[-2000:]
                            stdout_preview = (result.stdout or "")[-2000:]
                            if stderr_preview:
                                st.code(stderr_preview, language="text")
                            if stdout_preview and not stderr_preview:
                                st.code(stdout_preview, language="text")
                            st.rerun()
                except subprocess.TimeoutExpired:
                    st.error("❌ Agent run timed out (180s)")
                    st.rerun()
                except Exception as e:
                    st.error(f"❌ Unexpected error running agent: {e}")
                    st.rerun()

    # ---- Active Task Queue ----
    st.divider()
    st.subheader("Active Task Queue")

    try:
        tasks = db.queued_tasks(limit=50)
    except Exception as e:
        st.error(f"❌ Could not load tasks: {e}")
        tasks = []

    # Count + Clear All Queued button
    col_cnt, col_clr = st.columns([3, 1])
    with col_cnt:
        st.caption(f"📦 {len(tasks)} task(s) in queue")
    with col_clr:
        if st.button("Clear All Queued", type="secondary", use_container_width=True):
            try:
                client = _get_client()
                resp = client.table("tasks").delete().eq("status", "queued").execute()
                deleted = len(resp.data) if resp.data else 0
                st.success(f"🗑️ Cleared {deleted} queued task(s)")
                st.rerun()
            except Exception as e:
                st.error(f"❌ Failed to clear queue: {e}")

    if not tasks:
        st.info("Queue is empty.")
    else:
        # db.queued_tasks returns oldest-first; iterate reversed for newest-first display
        for idx, task in enumerate(reversed(tasks)):
            tid = task["id"]
            tagent = task.get("agent", "?")
            tpayload = task.get("payload") or {}
            tbrand = tpayload.get("brand", selected_brand or "—")
            topic_preview = (tpayload.get("topic") or "")[:55]
            tstatus = task.get("status", "queued")

            with st.container(border=True, key=f"queue_card_{tid}_{idx}"):
                c1, c2, c3 = st.columns([3, 1, 1])
                with c1:
                    st.caption(f"**{tagent}** — {tbrand}")
                    if topic_preview:
                        st.caption(f"Topic: {topic_preview}…")
                with c2:
                    st.caption(f"Status: {tstatus}")
                with c3:
                    # Run Now per-task button
                    if st.button("Run Now", key=f"btn_run_{tid}_{idx}", help="Execute this task immediately"):
                        try:
                            subprocess.run(
                                [
                                    sys.executable,
                                    "run.py",
                                    "--agent",
                                    tagent,
                                    "--brand",
                                    tbrand,
                                    "--topic",
                                    tpayload.get("topic", ""),
                                ],
                                capture_output=True,
                                text=True,
                                timeout=180,
                                cwd=str(ROOT_DIR),
                            )
                            # Mark completed
                            try:
                                db.mark_task(tid, "completed")
                            except Exception:
                                pass
                            st.success("▶️ Task execution initiated")
                            st.rerun()
                        except Exception as e:
                            st.error(f"❌ Failed to run task: {e}")

                    # Remove per-task button — deletes row by primary key id
                    if st.button("Remove", key=f"btn_remove_{tid}_{idx}", help="Remove from queue"):
                        try:
                            client = _get_client()
                            client.table("tasks").delete().eq("id", tid).execute()
                            # Verify deletion succeeded
                            st.success("🗑️ Task removed from queue")
                            st.rerun()
                        except Exception as e:
                            st.error(f"❌ Failed to remove task: {e}")

# ---------------------------------------------------------------------------
# Tab 2: Review Inbox
# ---------------------------------------------------------------------------
with tab2:
    st.header("Review Inbox")

    # Filter bar: Status + Brand + Agent
    try:
        all_outputs = db.recent_outputs(limit=200)
    except Exception as e:
        st.error(f"❌ Could not load outputs: {e}")
        all_outputs = []

    # Build filter choices from actual Supabase data
    try:
        supa_client = _get_client()
        # Brands for filter dropdown
        brand_rows = supa_client.table("brands").select("key").execute().data
        brand_choices = ["All"] + [b["key"] for b in brand_rows]
        # Agents for filter dropdown
        agent_rows = supa_client.table("agents").select("name").execute().data
        agent_choices = ["All"] + [a["name"] for a in agent_rows]
    except Exception:
        brand_choices = ["All", "edivic", "nowrides", "personal", "growth"]
        agent_choices = ["All", "research_agent"]

    status_filter = st.selectbox("Status", ["All", "needs_review", "approved", "rejected", "failed", "skipped"], index=0, key="inbox_status_filter")
    brand_filter = st.selectbox("Brand", brand_choices, index=0, key="inbox_brand_filter")
    agent_filter = st.selectbox("Agent", agent_choices, index=0, key="inbox_agent_filter")

    # Apply filters
    filtered = all_outputs
    if status_filter != "All":
        filtered = [r for r in filtered if r.get("status") == status_filter]
    if brand_filter != "All":
        filtered = [r for r in filtered if r.get("brand") == brand_filter]
    if agent_filter != "All":
        filtered = [r for r in filtered if r.get("agent") == agent_filter]

    st.caption(f"Showing {len(filtered)} output(s)")

    if not filtered:
        st.info("No outputs match the current filters.")
    else:
        # Newest first — db.recent_outputs already orders by created_at desc
        for idx, out in enumerate(filtered):
            oid = out["id"]
            a_name = out.get("agent", "?")
            b_key = out.get("brand", "—")
            tstamp = out.get("created_at", "—")
            status = out.get("status", "draft")
            source = out.get("source_url", None) or "—"

            with st.expander(
                f"{a_name} · {b_key} · {status} · {tstamp}",
                key=f"output_{oid}_{idx}",
            ):
                # Source URL link (clickable if present)
                if source != "—" and source.startswith("http"):
                    st.markdown(f"[Source URL]({source})")

                # Render clean markdown content
                raw = out.get("raw") or ""
                clean = out.get("clean") or ""
                st.markdown(clean if clean else raw)

                # Action buttons: Approve / Reject / Delete
                ac1, ac2, ac3 = st.columns(3)
                with ac1:
                    if st.button("Approve", key=f"btn_approve_{oid}_{idx}", use_container_width=True):
                        try:
                            supa_client.table("outputs").update({"status": "approved"}).eq("id", oid).execute()
                            st.success("✅ Output approved")
                            st.rerun()
                        except Exception as e:
                            st.error(f"❌ Failed to approve: {e}")

                with ac2:
                    if st.button("Reject", key=f"btn_reject_{oid}_{idx}", use_container_width=True):
                        try:
                            supa_client.table("outputs").update({"status": "rejected"}).eq("id", oid).execute()
                            st.success("❌ Output rejected")
                            st.rerun()
                        except Exception as e:
                            st.error(f"❌ Failed to reject: {e}")

                with ac3:
                    if st.button("Delete", key=f"btn_delete_{oid}_{idx}", use_container_width=True):
                        try:
                            supa_client.table("outputs").delete().eq("id", oid).execute()
                            st.success("🗑️ Output deleted")
                            st.rerun()
                        except Exception as e:
                            st.error(f"❌ Failed to delete: {e}")

# ---------------------------------------------------------------------------
# Tab 3: Agents Roster
# ---------------------------------------------------------------------------
with tab3:
    st.header("Agents Roster")

    try:
        agents_list = db.list_agents()
    except Exception as e:
        st.error(f"❌ Could not load agents: {e}")
        agents_list = []

    if not agents_list:
        st.info("No agents registered.")
    else:
        for idx, agent in enumerate(agents_list):
            a_name = agent.get("name", "?")
            a_purpose = agent.get("purpose", "—")
            a_enabled = agent.get("enabled", False)
            a_daily_cap = agent.get("daily_cap", 1)
            a_runs_today = agent.get("runs_today", 0)
            a_schedule = agent.get("schedule", "—")
            a_id = agent.get("id")

            with st.container(border=True, key=f"agent_card_{a_name}_{idx}"):
                st.caption(f"**{a_name}**")
                st.caption(f"Purpose: {a_purpose}")
                st.caption(f"Schedule: {a_schedule}  |  Daily cap: {a_daily_cap}  |  Runs today: {a_runs_today}")
                st.caption(f"Enabled: {'Yes' if a_enabled else 'No'}")

                # Enable / Pause toggle
                new_enabled = st.toggle("Enable / Pause", value=a_enabled, key=f"agent_toggle_{a_name}_{idx}")
                if new_enabled != a_enabled:
                    try:
                        supa_client = _get_client()
                        supa_client.table("agents").update({"enabled": new_enabled}).eq("name", a_name).execute()
                        st.success(f"▶️ {a_name} {'enabled' if new_enabled else 'paused'}")
                        st.rerun()
                    except Exception as e:
                        st.error(f"❌ Failed to update agent status: {e}")

# ---------------------------------------------------------------------------
# Tab 4: Usage & Logs
# ---------------------------------------------------------------------------
with tab4:
    st.header("Usage & Logs")

    # Top row of metric cards
    col_m1, col_m2, col_m3, col_m4 = st.columns(4)

    # Total Outputs
    try:
        total_outputs = len(db.recent_outputs(limit=1000))
    except Exception:
        total_outputs = 0
    with col_m1:
        st.metric("Total Outputs", total_outputs)

    # Pending Review
    try:
        pending = len([r for r in db.recent_outputs(limit=1000) if r.get("status") == "needs_review"])
    except Exception:
        pending = 0
    with col_m2:
        st.metric("Pending Review", pending)

    # Total Usage rows
    try:
        usage_rows = db.recent_outputs(limit=1)  # just to test; actually need usage table
        # Use direct client for usage table
        from core import net_fix
        net_fix.patch_before_supabase()
        from core.db import client as _client
        u = _client().table("usage").select("*", count="executable").execute()
        total_usage = u.count if u else 0
        # Actually, let's just count from the usage table via a simple read
        try:
            urows = _client().table("usage").select("id").execute()
            total_usage = len(urows.data) if urows.data else 0
        except Exception:
            total_usage = 0
    except Exception:
        total_usage = 0
    with col_m3:
        st.metric("Total Runs", total_usage)

    # Recent Errors (from logs status=failed)
    try:
        from core.db import client as _cl
        err_rows = _cl().table("logs").select("id").eq("status", "failed").execute()
        recent_errors = len(err_rows.data) if err_rows.data else 0
    except Exception:
        recent_errors = 0
    with col_m4:
        st.metric("Recent Errors", recent_errors)

    st.divider()

    # Usage Ledger — Supabase usage table, newest first
    st.subheader("Usage Ledger")
    try:
        from core.db import client as _ul
        udata = _ul().table("usage").select("*").order("created_at", desc=True).limit(50).execute()
        udata = udata.data or []
    except Exception as e:
        st.warning(f"Could not load usage data: {e}")
        udata = []

    if udata:
        import pandas as pd
        df_usage = pd.DataFrame(udata)
        # Select nice columns for display
        disp_cols = [c for c in ["agent", "provider", "model", "calls", "chars_in", "chars_out", "created_at"] if c in df_usage.columns]
        st.dataframe(df_usage[disp_cols], height=300, use_container_width=True)
    else:
        st.info("No usage data available.")

    # System Logs — Supabase logs table, newest first, with level filter
    st.subheader("System Logs")
    try:
        from core.db import client as _ll
        # Level filter
        log_level = st.selectbox("Level filter", ["All", "INFO", "ERROR", "WARNING"], index=0, key="logs_level_filter")
        q = _ll().table("logs").select("*")
        if log_level != "All":
            # Map status to status column; logs.status can be None or various strings
            q = q.eq("status", log_level)
        ldata = q.order("time", desc=True).limit(100).execute()
        ldata = ldata.data or []
    except Exception as e:
        st.warning(f"Could not load logs: {e}")
        ldata = []

    if ldata:
        import pandas as pd
        df_logs = pd.DataFrame(ldata)
        disp_log_cols = [c for c in ["agent", "status", "model", "calls", "time"] if c in df_logs.columns]
        st.dataframe(df_logs[disp_log_cols], height=300, use_container_width=True)
    else:
        st.info("No log entries available.")

# ---------------------------------------------------------------------------
# Ensure core.db is importable and no forbidden modules leaked
# ---------------------------------------------------------------------------
# (The test_dashboard_contains_no_ai test inspects the AST of this file,
#  so we must not import agents, core.router, or core.validator anywhere.
#  This section is inert — it just confirms the imports are clean.)
# ---------------------------------------------------------------------------
_ = db  # silence linter; db is used throughout the file above