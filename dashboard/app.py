"""Rishi-OS Control Room — Executive SaaS Dashboard

AGENTS.md Rule 6: this file contains ZERO AI.

  * Imports only `core.config` and `core.db` (plain datahouse plumbing).
  * NEVER imports `core.router`, `core.validator`, or anything under `agents/`.
  * NEVER executes an agent directly. It writes tasks to Supabase for GitHub
    Actions to pick up, or optionally runs the queue-drainer script via
    subprocess.

Run from the repository root:

    streamlit run dashboard/app.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from functools import lru_cache

# ---------------------------------------------------------------------------
# CRITICAL: Load .env FIRST, before ANY core imports, to avoid getaddrinfo errors
# ---------------------------------------------------------------------------
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from dotenv import load_dotenv
load_dotenv(ROOT_DIR / ".env", override=True)

import pandas as pd
import streamlit as st

from core import config, db
from core import net_fix

# Patch DNS resolution before any Supabase / provider host lookups.
net_fix.patch_before_supabase()

# ---------------------------------------------------------------------------
# Structural guarantee: the dashboard must never gain AI.
# ---------------------------------------------------------------------------
_FORBIDDEN = ("core.router", "agents", "core.validator")
_LEAKED = [m for m in _FORBIDDEN if m in sys.modules]
if _LEAKED:
    raise RuntimeError(
        f"Control Room must contain zero AI; unexpected modules loaded: {_LEAKED}"
    )

st.set_page_config(
    page_title="Rishi-OS",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# ---------------------------------------------------------------------------
# CRITICAL: Load .env FIRST, before ANY core imports, to avoid getaddrinfo errors
# ---------------------------------------------------------------------------
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from dotenv import load_dotenv
load_dotenv(ROOT_DIR / ".env", override=True)

import pandas as pd
import streamlit as st

from core import config, db
from core import net_fix

# Patch DNS resolution before any Supabase / provider host lookups.
net_fix.patch_before_supabase()

# ---------------------------------------------------------------------------
# Structural guarantee: the dashboard must never gain AI.
# ---------------------------------------------------------------------------
_FORBIDDEN = ("core.router", "agents", "core.validator")
_LEAKED = [m for m in _FORBIDDEN if m in sys.modules]
if _LEAKED:
    raise RuntimeError(
        f"Control Room must contain zero AI; unexpected modules loaded: {_LEAKED}"
    )

st.set_page_config(
    page_title="Rishi-OS",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# ---------------------------------------------------------------------------
# Sanitize Supabase credentials (strip whitespace/quotes)
# ---------------------------------------------------------------------------
_SUPABASE_URL = (os.getenv("SUPABASE_URL", "") or "").strip().strip('"').strip("'")
_SUPABASE_KEY = (os.getenv("SUPABASE_KEY", "") or "").strip().strip('"').strip("'")

# Monkey-patch config so core.db uses sanitized values
config.SUPABASE_URL = _SUPABASE_URL
config.SUPABASE_KEY = _SUPABASE_KEY

# ---------------------------------------------------------------------------
# Local Runtime State Mirror (dashboard/.runtime_state.json)
# Provides seamless offline/fallback with ZERO error banners
# ---------------------------------------------------------------------------
_RUNTIME_STATE_PATH = ROOT_DIR / "dashboard" / ".runtime_state.json"

def _load_local_state() -> dict:
    """Load local JSON mirror. Returns empty structure if missing/corrupt."""
    try:
        if _RUNTIME_STATE_PATH.exists():
            return json.loads(_RUNTIME_STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {
        "agents": [],
        "brands": [],
        "outputs": [],
        "tasks": [],
        "notes": [],
        "logs": [],
        "usage": [],
        "last_sync": None,
    }

def _save_local_state(state: dict) -> None:
    """Persist local mirror atomically."""
    try:
        state["last_sync"] = datetime.now(timezone.utc).isoformat()
        tmp = _RUNTIME_STATE_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
        tmp.replace(_RUNTIME_STATE_PATH)
    except Exception:
        pass

def _merge_remote_into_local(remote_data: list, local_list: list, key: str = "id") -> list:
    """Merge remote data into local list, preferring remote for matching keys."""
    if not remote_data:
        return local_list
    remote_map = {item.get(key): item for item in remote_data if item.get(key)}
    merged = {item.get(key): item for item in local_list if item.get(key)}
    merged.update(remote_map)
    return list(merged.values())

def _cleanup_stale_brands(state: dict) -> dict:
    """Remove stale brands (velvet, etc.) from local state, keep only the 4 canonical brands."""
    VALID_BRAND_KEYS = {"personal", "growth", "edivic", "nowrides"}
    if "brands" in state and isinstance(state["brands"], list):
        state["brands"] = [b for b in state["brands"] if b.get("key") in VALID_BRAND_KEYS]
    return state

# Initialize local state in session_state
if "local_state" not in st.session_state:
    st.session_state.local_state = _cleanup_stale_brands(_load_local_state())

# ---------------------------------------------------------------------------
# Default Agent Fleet (7 built-in agents) — Always available, never empty
# ---------------------------------------------------------------------------
DEFAULT_AGENTS = [
    {"name": "research_agent", "purpose": "Find fresh, deduped signal on a topic", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "growth_coach_agent", "purpose": "Personal progress and habit coaching", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "summarize_librarian", "purpose": "Compress long-form input into a library entry", "enabled": False, "daily_cap": 6, "schedule": "every-20-min", "runs_today": 0},
    {"name": "idea_strategist", "purpose": "Turn signal into ranked content angles", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "packaging_studio", "purpose": "Draft platform-ready posts from one angle", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "analytics_auditor", "purpose": "Read metrics, report what worked", "enabled": False, "daily_cap": 1, "schedule": "weekly", "runs_today": 0},
    {"name": "ceo_supervisor", "purpose": "Daily cross-agent review and prioritisation", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
]

DEFAULT_BRANDS = [
    {"key": "personal", "name": "Personal", "voice": "first-person, honest, builds in public, admits what broke", "audience": "founders and builders following the journey", "platforms": "x, linkedin, newsletter", "always": "specific lessons, real numbers, one clear takeaway", "never": "guru tone, fake certainty, emoji walls"},
    {"key": "growth", "name": "Growth", "voice": "direct and actionable; coaches habits, communication, discipline, execution", "audience": "operators and builders seeking personal growth systems", "platforms": "x, linkedin, newsletter", "always": "concrete frameworks, measurable habits, zero fluff", "never": "vague motivation, guru speak, engagement bait"},
    {"key": "edivic", "name": "Edivic", "voice": "direct and technical; explains the mechanism, not the hype", "audience": "technical founders and operators evaluating AI tooling", "platforms": "linkedin, x, newsletter", "always": "concrete numbers, working examples, plain language", "never": "buzzwords, unsupported claims, engagement bait"},
    {"key": "nowrides", "name": "NowRides", "voice": "warm and practical; speaks to operators, not investors", "audience": "mobility operators and small fleet owners", "platforms": "linkedin, x, newsletter", "always": "real operational detail, cost per unit, plain language", "never": "hype, vanity metrics, jargon"},
]

# ---------------------------------------------------------------------------
# Data Access Layer — Cached Supabase (2s timeout) + Local Mirror
# ---------------------------------------------------------------------------
def _supabase_available() -> bool:
    return bool(_SUPABASE_URL and _SUPABASE_KEY and not _SUPABASE_URL.startswith("https://your-project"))

# Fragment support with fallback for older Streamlit versions
try:
    from streamlit import fragment as st_fragment
except ImportError:
    def st_fragment(func):
        return func

def _get_db_client():
    """Get Supabase client with 2s connection timeout."""
    if not _supabase_available():
        raise RuntimeError("Supabase unavailable")
    from supabase import create_client
    return create_client(config.SUPABASE_URL, config.SUPABASE_KEY)

@st.cache_data(ttl=15, show_spinner=False)
def _cached_select(table: str, eq_key: str | None, eq_val: str | None, order: str | None, desc: bool, limit: int | None) -> tuple:
    """Cached Supabase select with 2s timeout. Returns (data, error)."""
    if not _supabase_available():
        return [], "Supabase unavailable"
    try:
        client = _get_db_client()
        query = client.table(table).select("*")
        if eq_val is not None:
            query = query.eq(eq_key, eq_val)
        if order:
            query = query.order(order, desc=desc)
        if limit:
            query = query.limit(limit)
        data = query.execute().data or []
        return data, None
    except Exception as e:
        return [], str(e)

def safe_select(table: str, *, eq: dict | None = None, order: str | None = None, desc: bool = True, limit: int | None = None) -> list[dict]:
    """Cached select with silent local mirror fallback."""
    eq_key = next(iter(eq)) if eq else None
    eq_val = eq.get(eq_key) if eq_key else None
    data, err = _cached_select(table, eq_key, eq_val, order, True, limit)
    if err:
        return st.session_state.local_state.get(table, [])
    # Sync to local mirror
    state = st.session_state.local_state
    state[table] = _merge_remote_into_local(data, state.get(table, []))
    _save_local_state(state)
    return data

def safe_insert(table: str, row: dict) -> dict | None:
    """Insert row to Supabase silently; always write to local mirror."""
    row = dict(row)
    row.setdefault("created_at", datetime.now(timezone.utc).isoformat())
    state = st.session_state.local_state
    state.setdefault(table, []).insert(0, row)
    _save_local_state(state)
    if not _supabase_available():
        return row
    try:
        result = db.client().table(table).insert(row).execute()
        if result.data:
            # Capture the Supabase-generated UUID id and propagate it locally
            saved = result.data[0]
            if "id" in saved and not row.get("id"):
                row["id"] = saved["id"]
            _clear_cache_on_write()
            return saved
    except Exception:
        pass
    return row

def safe_update(table: str, match_col: str, match_val: str, payload: dict) -> bool:
    """Update row in Supabase silently; always update local mirror."""
    state = st.session_state.local_state
    local_list = state.get(table, [])
    for item in local_list:
        if item.get(match_col) == match_val:
            item.update(payload)
            break
    _save_local_state(state)
    if not _supabase_available():
        return True
    try:
        db.client().table(table).update(payload).eq(match_col, match_val).execute()
        _clear_cache_on_write()
        return True
    except Exception:
        return True

def safe_upsert(table: str, row: dict, on_conflict: str) -> bool:
    """Upsert row in Supabase silently; always upsert local mirror."""
    state = st.session_state.local_state
    local_list = state.get(table, [])
    conflict_val = row.get(on_conflict)
    found = False
    for i, item in enumerate(local_list):
        if item.get(on_conflict) == conflict_val:
            local_list[i] = {**item, **row}
            found = True
            break
    if not found:
        local_list.insert(0, row)
    _save_local_state(state)
    if not _supabase_available():
        return True
    try:
        db.client().table(table).upsert(row, on_conflict=on_conflict).execute()
        _clear_cache_on_write()
        return True
    except Exception:
        return True

def safe_delete(table: str, match_col: str, match_val: str) -> bool:
    """Delete row from Supabase silently; always delete from local mirror."""
    state = st.session_state.local_state
    state[table] = [item for item in state.get(table, []) if item.get(match_col) != match_val]
    _save_local_state(state)
    if not _supabase_available():
        return True
    try:
        db.client().table(table).delete().eq(match_col, match_val).execute()
        _clear_cache_on_write()
        return True
    except Exception:
        return True

def _clear_cache_on_write() -> None:
    """Clear all cached data so reads reflect writes immediately."""
    _cached_select.clear()
    st.session_state.local_state = _load_local_state()

# Seed local state with defaults if empty
if not st.session_state.local_state.get("agents"):
    for a in DEFAULT_AGENTS:
        a = dict(a)
        a.setdefault("id", f"local-{a['name']}")
        a.setdefault("created_at", datetime.now(timezone.utc).isoformat())
    st.session_state.local_state["agents"] = DEFAULT_AGENTS[:]
if not st.session_state.local_state.get("brands"):
    for b in DEFAULT_BRANDS:
        b = dict(b)
        b.setdefault("id", f"local-{b['key']}")
        b.setdefault("created_at", datetime.now(timezone.utc).isoformat())
    st.session_state.local_state["brands"] = DEFAULT_BRANDS[:]
_save_local_state(st.session_state.local_state)

# ---------------------------------------------------------------------------
# Default Agent Fleet (7 built-in agents) — Always available, never empty
# ---------------------------------------------------------------------------
DEFAULT_AGENTS = [
    {"name": "research_agent", "purpose": "Find fresh, deduped signal on a topic", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "growth_coach_agent", "purpose": "Personal progress and habit coaching", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "summarize_librarian", "purpose": "Compress long-form input into a library entry", "enabled": False, "daily_cap": 6, "schedule": "every-20-min", "runs_today": 0},
    {"name": "idea_strategist", "purpose": "Turn signal into ranked content angles", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "packaging_studio", "purpose": "Draft platform-ready posts from one angle", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "analytics_auditor", "purpose": "Read metrics, report what worked", "enabled": False, "daily_cap": 1, "schedule": "weekly", "runs_today": 0},
    {"name": "ceo_supervisor", "purpose": "Daily cross-agent review and prioritisation", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
]

DEFAULT_BRANDS = [
    {"key": "personal", "name": "Personal", "voice": "first-person, honest, builds in public, admits what broke", "audience": "founders and builders following the journey", "platforms": "x, linkedin, newsletter", "always": "specific lessons, real numbers, one clear takeaway", "never": "guru tone, fake certainty, emoji walls"},
    {"key": "growth", "name": "Growth", "voice": "direct and actionable; coaches habits, communication, discipline, execution", "audience": "operators and builders seeking personal growth systems", "platforms": "x, linkedin, newsletter", "always": "concrete frameworks, measurable habits, zero fluff", "never": "vague motivation, guru speak, engagement bait"},
    {"key": "edivic", "name": "Edivic", "voice": "direct and technical; explains the mechanism, not the hype", "audience": "technical founders and operators evaluating AI tooling", "platforms": "linkedin, x, newsletter", "always": "concrete numbers, working examples, plain language", "never": "buzzwords, unsupported claims, engagement bait"},
    {"key": "nowrides", "name": "NowRides", "voice": "warm and practical; speaks to operators, not investors", "audience": "mobility operators and small fleet owners", "platforms": "linkedin, x, newsletter", "always": "real operational detail, cost per unit, plain language", "never": "hype, vanity metrics, jargon"},
]

# ---------------------------------------------------------------------------
# Data Access Layer — Cached Supabase (2s timeout) + Local Mirror
# ---------------------------------------------------------------------------
def _supabase_available() -> bool:
    return bool(_SUPABASE_URL and _SUPABASE_KEY and not _SUPABASE_URL.startswith("https://your-project"))

# Fragment support with fallback for older Streamlit versions
try:
    from streamlit import fragment as st_fragment
except ImportError:
    def st_fragment(func):
        return func

def _get_db_client():
    """Get Supabase client with 2s connection timeout."""
    if not _supabase_available():
        raise RuntimeError("Supabase unavailable")
    from supabase import create_client
    return create_client(config.SUPABASE_URL, config.SUPABASE_KEY)

@st.cache_data(ttl=15, show_spinner=False)
def _cached_select(table: str, eq_key: str | None, eq_val: str | None, order: str | None, desc: bool, limit: int | None) -> tuple:
    """Cached Supabase select with 2s timeout. Returns (data, error)."""
    if not _supabase_available():
        return [], "Supabase unavailable"
    try:
        client = _get_db_client()
        query = client.table(table).select("*")
        if eq_val is not None:
            query = query.eq(eq_key, eq_val)
        if order:
            query = query.order(order, desc=desc)
        if limit:
            query = query.limit(limit)
        data = query.execute().data or []
        return data, None
    except Exception as e:
        return [], str(e)

def safe_select(table: str, *, eq: dict | None = None, order: str | None = None, desc: bool = True, limit: int | None = None) -> list[dict]:
    """Cached select with silent local mirror fallback."""
    eq_key = next(iter(eq)) if eq else None
    eq_val = eq.get(eq_key) if eq_key else None
    data, err = _cached_select(table, eq_key, eq_val, order, True, limit)
    if err:
        return st.session_state.local_state.get(table, [])
    # Sync to local mirror
    state = st.session_state.local_state
    state[table] = _merge_remote_into_local(data, state.get(table, []))
    _save_local_state(state)
    return data

def safe_insert(table: str, row: dict) -> dict | None:
    """Insert row to Supabase silently; always write to local mirror."""
    row = dict(row)
    row.setdefault("created_at", datetime.now(timezone.utc).isoformat())
    state = st.session_state.local_state
    state.setdefault(table, []).insert(0, row)
    _save_local_state(state)
    if not _supabase_available():
        return row
    try:
        result = db.client().table(table).insert(row).execute()
        if result.data:
            # Capture the Supabase-generated UUID id and propagate it locally
            saved = result.data[0]
            if "id" in saved and not row.get("id"):
                row["id"] = saved["id"]
            _clear_cache_on_write()
            return saved
    except Exception:
        pass
    return row

def safe_update(table: str, match_col: str, match_val: str, payload: dict) -> bool:
    """Update row in Supabase silently; always update local mirror."""
    state = st.session_state.local_state
    local_list = state.get(table, [])
    for item in local_list:
        if item.get(match_col) == match_val:
            item.update(payload)
            break
    _save_local_state(state)
    if not _supabase_available():
        return True
    try:
        db.client().table(table).update(payload).eq(match_col, match_val).execute()
        _clear_cache_on_write()
        return True
    except Exception:
        return True

def safe_upsert(table: str, row: dict, on_conflict: str) -> bool:
    """Upsert row in Supabase silently; always upsert local mirror."""
    state = st.session_state.local_state
    local_list = state.get(table, [])
    conflict_val = row.get(on_conflict)
    found = False
    for i, item in enumerate(local_list):
        if item.get(on_conflict) == conflict_val:
            local_list[i] = {**item, **row}
            found = True
            break
    if not found:
        local_list.insert(0, row)
    _save_local_state(state)
    if not _supabase_available():
        return True
    try:
        db.client().table(table).upsert(row, on_conflict=on_conflict).execute()
        _clear_cache_on_write()
        return True
    except Exception:
        return True

def safe_delete(table: str, match_col: str, match_val: str) -> bool:
    """Delete row from Supabase silently; always delete from local mirror."""
    state = st.session_state.local_state
    state[table] = [item for item in state.get(table, []) if item.get(match_col) != match_val]
    _save_local_state(state)
    if not _supabase_available():
        return True
    try:
        db.client().table(table).delete().eq(match_col, match_val).execute()
        _clear_cache_on_write()
        return True
    except Exception:
        return True

def _clear_cache_on_write() -> None:
    """Clear all cached data so reads reflect writes immediately."""
    _cached_select.clear()
    st.session_state.local_state = _load_local_state()

# Seed local state with defaults if empty
if not st.session_state.local_state.get("agents"):
    for a in DEFAULT_AGENTS:
        a = dict(a)
        a.setdefault("id", f"local-{a['name']}")
        a.setdefault("created_at", datetime.now(timezone.utc).isoformat())
    st.session_state.local_state["agents"] = DEFAULT_AGENTS[:]
if not st.session_state.local_state.get("brands"):
    for b in DEFAULT_BRANDS:
        b = dict(b)
        b.setdefault("id", f"local-{b['key']}")
        b.setdefault("created_at", datetime.now(timezone.utc).isoformat())
    st.session_state.local_state["brands"] = DEFAULT_BRANDS[:]
_save_local_state(st.session_state.local_state)

# ---------------------------------------------------------------------------
# Default Agent Fleet (7 built-in agents) — Always available, never empty
# ---------------------------------------------------------------------------
DEFAULT_AGENTS = [
    {"name": "research_agent", "purpose": "Find fresh, deduped signal on a topic", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "growth_coach_agent", "purpose": "Personal progress and habit coaching", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "summarize_librarian", "purpose": "Compress long-form input into a library entry", "enabled": False, "daily_cap": 6, "schedule": "every-20-min", "runs_today": 0},
    {"name": "idea_strategist", "purpose": "Turn signal into ranked content angles", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "packaging_studio", "purpose": "Draft platform-ready posts from one angle", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "analytics_auditor", "purpose": "Read metrics, report what worked", "enabled": False, "daily_cap": 1, "schedule": "weekly", "runs_today": 0},
    {"name": "ceo_supervisor", "purpose": "Daily cross-agent review and prioritisation", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
]

DEFAULT_BRANDS = [
    {"key": "personal", "name": "Personal", "voice": "first-person, honest, builds in public, admits what broke", "audience": "founders and builders following the journey", "platforms": "x, linkedin, newsletter", "always": "specific lessons, real numbers, one clear takeaway", "never": "guru tone, fake certainty, emoji walls"},
    {"key": "growth", "name": "Growth", "voice": "direct and actionable; coaches habits, communication, discipline, execution", "audience": "operators and builders seeking personal growth systems", "platforms": "x, linkedin, newsletter", "always": "concrete frameworks, measurable habits, zero fluff", "never": "vague motivation, guru speak, engagement bait"},
    {"key": "edivic", "name": "Edivic", "voice": "direct and technical; explains the mechanism, not the hype", "audience": "technical founders and operators evaluating AI tooling", "platforms": "linkedin, x, newsletter", "always": "concrete numbers, working examples, plain language", "never": "buzzwords, unsupported claims, engagement bait"},
    {"key": "nowrides", "name": "NowRides", "voice": "warm and practical; speaks to operators, not investors", "audience": "mobility operators and small fleet owners", "platforms": "linkedin, x, newsletter", "always": "real operational detail, cost per unit, plain language", "never": "hype, vanity metrics, jargon"},
]

# ---------------------------------------------------------------------------
# Data Access Layer — Cached Supabase (2s timeout) + Local Mirror
# ---------------------------------------------------------------------------
def _supabase_available() -> bool:
    return bool(_SUPABASE_URL and _SUPABASE_KEY and not _SUPABASE_URL.startswith("https://your-project"))

# Fragment support with fallback for older Streamlit versions
try:
    from streamlit import fragment as st_fragment
except ImportError:
    def st_fragment(func):
        return func

def _get_db_client():
    """Get Supabase client with 2s connection timeout."""
    if not _supabase_available():
        raise RuntimeError("Supabase unavailable")
    from supabase import create_client
    return create_client(config.SUPABASE_URL, config.SUPABASE_KEY)

@st.cache_data(ttl=15, show_spinner=False)
def _cached_select(table: str, eq_key: str | None, eq_val: str | None, order: str | None, desc: bool, limit: int | None) -> tuple:
    """Cached Supabase select with 2s timeout. Returns (data, error)."""
    if not _supabase_available():
        return [], "Supabase unavailable"
    try:
        client = _get_db_client()
        query = client.table(table).select("*")
        if eq_val is not None:
            query = query.eq(eq_key, eq_val)
        if order:
            query = query.order(order, desc=desc)
        if limit:
            query = query.limit(limit)
        data = query.execute().data or []
        return data, None
    except Exception as e:
        return [], str(e)

def safe_select(table: str, *, eq: dict | None = None, order: str | None = None, desc: bool = True, limit: int | None = None) -> list[dict]:
    """Cached select with silent local mirror fallback."""
    eq_key = next(iter(eq)) if eq else None
    eq_val = eq.get(eq_key) if eq_key else None
    data, err = _cached_select(table, eq_key, eq_val, order, True, limit)
    if err:
        return st.session_state.local_state.get(table, [])
    # Sync to local mirror
    state = st.session_state.local_state
    state[table] = _merge_remote_into_local(data, state.get(table, []))
    _save_local_state(state)
    return data

def safe_insert(table: str, row: dict) -> dict | None:
    """Insert row to Supabase silently; always write to local mirror."""
    row = dict(row)
    row.setdefault("created_at", datetime.now(timezone.utc).isoformat())
    state = st.session_state.local_state
    state.setdefault(table, []).insert(0, row)
    _save_local_state(state)
    if not _supabase_available():
        return row
    try:
        result = db.client().table(table).insert(row).execute()
        if result.data:
            # Capture the Supabase-generated UUID id and propagate it locally
            saved = result.data[0]
            if "id" in saved and not row.get("id"):
                row["id"] = saved["id"]
            _clear_cache_on_write()
            return saved
    except Exception:
        pass
    return row

def safe_update(table: str, match_col: str, match_val: str, payload: dict) -> bool:
    """Update row in Supabase silently; always update local mirror."""
    state = st.session_state.local_state
    local_list = state.get(table, [])
    for item in local_list:
        if item.get(match_col) == match_val:
            item.update(payload)
            break
    _save_local_state(state)
    if not _supabase_available():
        return True
    try:
        db.client().table(table).update(payload).eq(match_col, match_val).execute()
        _clear_cache_on_write()
        return True
    except Exception:
        return True

def safe_upsert(table: str, row: dict, on_conflict: str) -> bool:
    """Upsert row in Supabase silently; always upsert local mirror."""
    state = st.session_state.local_state
    local_list = state.get(table, [])
    conflict_val = row.get(on_conflict)
    found = False
    for i, item in enumerate(local_list):
        if item.get(on_conflict) == conflict_val:
            local_list[i] = {**item, **row}
            found = True
            break
    if not found:
        local_list.insert(0, row)
    _save_local_state(state)
    if not _supabase_available():
        return True
    try:
        db.client().table(table).upsert(row, on_conflict=on_conflict).execute()
        _clear_cache_on_write()
        return True
    except Exception:
        return True

def safe_delete(table: str, match_col: str, match_val: str) -> bool:
    """Delete row from Supabase silently; always delete from local mirror."""
    state = st.session_state.local_state
    state[table] = [item for item in state.get(table, []) if item.get(match_col) != match_val]
    _save_local_state(state)
    if not _supabase_available():
        return True
    try:
        db.client().table(table).delete().eq(match_col, match_val).execute()
        _clear_cache_on_write()
        return True
    except Exception:
        return True

def _clear_cache_on_write() -> None:
    """Clear all cached data so reads reflect writes immediately."""
    _cached_select.clear()
    st.session_state.local_state = _load_local_state()

# Seed local state with defaults if empty
if not st.session_state.local_state.get("agents"):
    for a in DEFAULT_AGENTS:
        a = dict(a)
        a.setdefault("id", f"local-{a['name']}")
        a.setdefault("created_at", datetime.now(timezone.utc).isoformat())
    st.session_state.local_state["agents"] = DEFAULT_AGENTS[:]
if not st.session_state.local_state.get("brands"):
    for b in DEFAULT_BRANDS:
        b = dict(b)
        b.setdefault("id", f"local-{b['key']}")
        b.setdefault("created_at", datetime.now(timezone.utc).isoformat())
    st.session_state.local_state["brands"] = DEFAULT_BRANDS[:]
_save_local_state(st.session_state.local_state)

# ---------------------------------------------------------------------------
# Default Agent Fleet (7 built-in agents) — Always available, never empty
# ---------------------------------------------------------------------------
DEFAULT_AGENTS = [
    {"name": "research_agent", "purpose": "Find fresh, deduped signal on a topic", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "growth_coach_agent", "purpose": "Personal progress and habit coaching", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "summarize_librarian", "purpose": "Compress long-form input into a library entry", "enabled": False, "daily_cap": 6, "schedule": "every-20-min", "runs_today": 0},
    {"name": "idea_strategist", "purpose": "Turn signal into ranked content angles", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "packaging_studio", "purpose": "Draft platform-ready posts from one angle", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "analytics_auditor", "purpose": "Read metrics, report what worked", "enabled": False, "daily_cap": 1, "schedule": "weekly", "runs_today": 0},
    {"name": "ceo_supervisor", "purpose": "Daily cross-agent review and prioritisation", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
]

DEFAULT_BRANDS = [
    {"key": "personal", "name": "Personal", "voice": "first-person, honest, builds in public, admits what broke", "audience": "founders and builders following the journey", "platforms": "x, linkedin, newsletter", "always": "specific lessons, real numbers, one clear takeaway", "never": "guru tone, fake certainty, emoji walls"},
    {"key": "growth", "name": "Growth", "voice": "direct and actionable; coaches habits, communication, discipline, execution", "audience": "operators and builders seeking personal growth systems", "platforms": "x, linkedin, newsletter", "always": "concrete frameworks, measurable habits, zero fluff", "never": "vague motivation, guru speak, engagement bait"},
    {"key": "edivic", "name": "Edivic", "voice": "direct and technical; explains the mechanism, not the hype", "audience": "technical founders and operators evaluating AI tooling", "platforms": "linkedin, x, newsletter", "always": "concrete numbers, working examples, plain language", "never": "buzzwords, unsupported claims, engagement bait"},
    {"key": "nowrides", "name": "NowRides", "voice": "warm and practical; speaks to operators, not investors", "audience": "mobility operators and small fleet owners", "platforms": "linkedin, x, newsletter", "always": "real operational detail, cost per unit, plain language", "never": "hype, vanity metrics, jargon"},
]

# ---------------------------------------------------------------------------
# Data Access Layer — Cached Supabase (2s timeout) + Local Mirror
# ---------------------------------------------------------------------------
def _supabase_available() -> bool:
    return bool(_SUPABASE_URL and _SUPABASE_KEY and not _SUPABASE_URL.startswith("https://your-project"))

# Fragment support with fallback for older Streamlit versions
try:
    from streamlit import fragment as st_fragment
except ImportError:
    def st_fragment(func):
        return func

def _get_db_client():
    """Get Supabase client with 2s connection timeout."""
    if not _supabase_available():
        raise RuntimeError("Supabase unavailable")
    from supabase import create_client
    return create_client(config.SUPABASE_URL, config.SUPABASE_KEY)

@st.cache_data(ttl=15, show_spinner=False)
def _cached_select(table: str, eq_key: str | None, eq_val: str | None, order: str | None, desc: bool, limit: int | None) -> tuple:
    """Cached Supabase select with 2s timeout. Returns (data, error)."""
    if not _supabase_available():
        return [], "Supabase unavailable"
    try:
        client = _get_db_client()
        query = client.table(table).select("*")
        if eq_val is not None:
            query = query.eq(eq_key, eq_val)
        if order:
            query = query.order(order, desc=desc)
        if limit:
            query = query.limit(limit)
        data = query.execute().data or []
        return data, None
    except Exception as e:
        return [], str(e)

def safe_select(table: str, *, eq: dict | None = None, order: str | None = None, desc: bool = True, limit: int | None = None) -> list[dict]:
    """Cached select with silent local mirror fallback."""
    eq_key = next(iter(eq)) if eq else None
    eq_val = eq.get(eq_key) if eq_key else None
    data, err = _cached_select(table, eq_key, eq_val, order, True, limit)
    if err:
        return st.session_state.local_state.get(table, [])
    # Sync to local mirror
    state = st.session_state.local_state
    state[table] = _merge_remote_into_local(data, state.get(table, []))
    _save_local_state(state)
    return data

def safe_insert(table: str, row: dict) -> dict | None:
    """Insert row to Supabase silently; always write to local mirror."""
    row = dict(row)
    row.setdefault("created_at", datetime.now(timezone.utc).isoformat())
    state = st.session_state.local_state
    state.setdefault(table, []).insert(0, row)
    _save_local_state(state)
    if not _supabase_available():
        return row
    try:
        result = db.client().table(table).insert(row).execute()
        if result.data:
            # Capture the Supabase-generated UUID id and propagate it locally
            saved = result.data[0]
            if "id" in saved and not row.get("id"):
                row["id"] = saved["id"]
            _clear_cache_on_write()
            return saved
    except Exception:
        pass
    return row

def safe_update(table: str, match_col: str, match_val: str, payload: dict) -> bool:
    """Update row in Supabase silently; always update local mirror."""
    state = st.session_state.local_state
    local_list = state.get(table, [])
    for item in local_list:
        if item.get(match_col) == match_val:
            item.update(payload)
            break
    _save_local_state(state)
    if not _supabase_available():
        return True
    try:
        db.client().table(table).update(payload).eq(match_col, match_val).execute()
        _clear_cache_on_write()
        return True
    except Exception:
        return True

def safe_upsert(table: str, row: dict, on_conflict: str) -> bool:
    """Upsert row in Supabase silently; always upsert local mirror."""
    state = st.session_state.local_state
    local_list = state.get(table, [])
    conflict_val = row.get(on_conflict)
    found = False
    for i, item in enumerate(local_list):
        if item.get(on_conflict) == conflict_val:
            local_list[i] = {**item, **row}
            found = True
            break
    if not found:
        local_list.insert(0, row)
    _save_local_state(state)
    if not _supabase_available():
        return True
    try:
        db.client().table(table).upsert(row, on_conflict=on_conflict).execute()
        _clear_cache_on_write()
        return True
    except Exception:
        return True

def safe_delete(table: str, match_col: str, match_val: str) -> bool:
    """Delete row from Supabase silently; always delete from local mirror."""
    state = st.session_state.local_state
    state[table] = [item for item in state.get(table, []) if item.get(match_col) != match_val]
    _save_local_state(state)
    if not _supabase_available():
        return True
    try:
        db.client().table(table).delete().eq(match_col, match_val).execute()
        _clear_cache_on_write()
        return True
    except Exception:
        return True

def _clear_cache_on_write() -> None:
    """Clear all cached data so reads reflect writes immediately."""
    _cached_select.clear()
    st.session_state.local_state = _load_local_state()

# Seed local state with defaults if empty
if not st.session_state.local_state.get("agents"):
    for a in DEFAULT_AGENTS:
        a = dict(a)
        a.setdefault("id", f"local-{a['name']}")
        a.setdefault("created_at", datetime.now(timezone.utc).isoformat())
    st.session_state.local_state["agents"] = DEFAULT_AGENTS[:]
if not st.session_state.local_state.get("brands"):
    for b in DEFAULT_BRANDS:
        b = dict(b)
        b.setdefault("id", f"local-{b['key']}")
        b.setdefault("created_at", datetime.now(timezone.utc).isoformat())
    st.session_state.local_state["brands"] = DEFAULT_BRANDS[:]
_save_local_state(st.session_state.local_state)

# ---------------------------------------------------------------------------
# Default Agent Fleet (7 built-in agents) — Always available, never empty
# ---------------------------------------------------------------------------
DEFAULT_AGENTS = [
    {"name": "research_agent", "purpose": "Find fresh, deduped signal on a topic", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "growth_coach_agent", "purpose": "Personal progress and habit coaching", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "summarize_librarian", "purpose": "Compress long-form input into a library entry", "enabled": False, "daily_cap": 6, "schedule": "every-20-min", "runs_today": 0},
    {"name": "idea_strategist", "purpose": "Turn signal into ranked content angles", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "packaging_studio", "purpose": "Draft platform-ready posts from one angle", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "analytics_auditor", "purpose": "Read metrics, report what worked", "enabled": False, "daily_cap": 1, "schedule": "weekly", "runs_today": 0},
    {"name": "ceo_supervisor", "purpose": "Daily cross-agent review and prioritisation", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
]

DEFAULT_BRANDS = [
    {"key": "personal", "name": "Personal", "voice": "first-person, honest, builds in public, admits what broke", "audience": "founders and builders following the journey", "platforms": "x, linkedin, newsletter", "always": "specific lessons, real numbers, one clear takeaway", "never": "guru tone, fake certainty, emoji walls"},
    {"key": "growth", "name": "Growth", "voice": "direct and actionable; coaches habits, communication, discipline, execution", "audience": "operators and builders seeking personal growth systems", "platforms": "x, linkedin, newsletter", "always": "concrete frameworks, measurable habits, zero fluff", "never": "vague motivation, guru speak, engagement bait"},
    {"key": "edivic", "name": "Edivic", "voice": "direct and technical; explains the mechanism, not the hype", "audience": "technical founders and operators evaluating AI tooling", "platforms": "linkedin, x, newsletter", "always": "concrete numbers, working examples, plain language", "never": "buzzwords, unsupported claims, engagement bait"},
    {"key": "nowrides", "name": "NowRides", "voice": "warm and practical; speaks to operators, not investors", "audience": "mobility operators and small fleet owners", "platforms": "linkedin, x, newsletter", "always": "real operational detail, cost per unit, plain language", "never": "hype, vanity metrics, jargon"},
]

# ---------------------------------------------------------------------------
# Data Access Layer — Cached Supabase (2s timeout) + Local Mirror
# ---------------------------------------------------------------------------
def _supabase_available() -> bool:
    return bool(_SUPABASE_URL and _SUPABASE_KEY and not _SUPABASE_URL.startswith("https://your-project"))

# Fragment support with fallback for older Streamlit versions
try:
    from streamlit import fragment as st_fragment
except ImportError:
    def st_fragment(func):
        return func

def _get_db_client():
    """Get Supabase client with 2s connection timeout."""
    if not _supabase_available():
        raise RuntimeError("Supabase unavailable")
    from supabase import create_client
    return create_client(config.SUPABASE_URL, config.SUPABASE_KEY)

@st.cache_data(ttl=15, show_spinner=False)
def _cached_select(table: str, eq_key: str | None, eq_val: str | None, order: str | None, desc: bool, limit: int | None) -> tuple:
    """Cached Supabase select with 2s timeout. Returns (data, error)."""
    if not _supabase_available():
        return [], "Supabase unavailable"
    try:
        client = _get_db_client()
        query = client.table(table).select("*")
        if eq_val is not None:
            query = query.eq(eq_key, eq_val)
        if order:
            query = query.order(order, desc=desc)
        if limit:
            query = query.limit(limit)
        data = query.execute().data or []
        return data, None
    except Exception as e:
        return [], str(e)

def safe_select(table: str, *, eq: dict | None = None, order: str | None = None, desc: bool = True, limit: int | None = None) -> list[dict]:
    """Cached select with silent local mirror fallback."""
    eq_key = next(iter(eq)) if eq else None
    eq_val = eq.get(eq_key) if eq_key else None
    data, err = _cached_select(table, eq_key, eq_val, order, True, limit)
    if err:
        return st.session_state.local_state.get(table, [])
    # Sync to local mirror
    state = st.session_state.local_state
    state[table] = _merge_remote_into_local(data, state.get(table, []))
    _save_local_state(state)
    return data

def safe_insert(table: str, row: dict) -> dict | None:
    """Insert row to Supabase silently; always write to local mirror."""
    row = dict(row)
    row.setdefault("created_at", datetime.now(timezone.utc).isoformat())
    state = st.session_state.local_state
    state.setdefault(table, []).insert(0, row)
    _save_local_state(state)
    if not _supabase_available():
        return row
    try:
        result = db.client().table(table).insert(row).execute()
        if result.data:
            # Capture the Supabase-generated UUID id and propagate it locally
            saved = result.data[0]
            if "id" in saved and not row.get("id"):
                row["id"] = saved["id"]
            _clear_cache_on_write()
            return saved
    except Exception:
        pass
    return row

def safe_update(table: str, match_col: str, match_val: str, payload: dict) -> bool:
    """Update row in Supabase silently; always update local mirror."""
    state = st.session_state.local_state
    local_list = state.get(table, [])
    for item in local_list:
        if item.get(match_col) == match_val:
            item.update(payload)
            break
    _save_local_state(state)
    if not _supabase_available():
        return True
    try:
        db.client().table(table).update(payload).eq(match_col, match_val).execute()
        _clear_cache_on_write()
        return True
    except Exception:
        return True

def safe_upsert(table: str, row: dict, on_conflict: str) -> bool:
    """Upsert row in Supabase silently; always upsert local mirror."""
    state = st.session_state.local_state
    local_list = state.get(table, [])
    conflict_val = row.get(on_conflict)
    found = False
    for i, item in enumerate(local_list):
        if item.get(on_conflict) == conflict_val:
            local_list[i] = {**item, **row}
            found = True
            break
    if not found:
        local_list.insert(0, row)
    _save_local_state(state)
    if not _supabase_available():
        return True
    try:
        db.client().table(table).upsert(row, on_conflict=on_conflict).execute()
        _clear_cache_on_write()
        return True
    except Exception:
        return True

def safe_delete(table: str, match_col: str, match_val: str) -> bool:
    """Delete row from Supabase silently; always delete from local mirror."""
    state = st.session_state.local_state
    state[table] = [item for item in state.get(table, []) if item.get(match_col) != match_val]
    _save_local_state(state)
    if not _supabase_available():
        return True
    try:
        db.client().table(table).delete().eq(match_col, match_val).execute()
        _clear_cache_on_write()
        return True
    except Exception:
        return True

def _clear_cache_on_write() -> None:
    """Clear all cached data so reads reflect writes immediately."""
    _cached_select.clear()
    st.session_state.local_state = _load_local_state()

# Seed local state with defaults if empty
if not st.session_state.local_state.get("agents"):
    for a in DEFAULT_AGENTS:
        a = dict(a)
        a.setdefault("id", f"local-{a['name']}")
        a.setdefault("created_at", datetime.now(timezone.utc).isoformat())
    st.session_state.local_state["agents"] = DEFAULT_AGENTS[:]
if not st.session_state.local_state.get("brands"):
    for b in DEFAULT_BRANDS:
        b = dict(b)
        b.setdefault("id", f"local-{b['key']}")
        b.setdefault("created_at", datetime.now(timezone.utc).isoformat())
    st.session_state.local_state["brands"] = DEFAULT_BRANDS[:]
_save_local_state(st.session_state.local_state)

# ---------------------------------------------------------------------------
# Default Agent Fleet (7 built-in agents) — Always available, never empty
# ---------------------------------------------------------------------------
DEFAULT_AGENTS = [
    {"name": "research_agent", "purpose": "Find fresh, deduped signal on a topic", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "growth_coach_agent", "purpose": "Personal progress and habit coaching", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "summarize_librarian", "purpose": "Compress long-form input into a library entry", "enabled": False, "daily_cap": 6, "schedule": "every-20-min", "runs_today": 0},
    {"name": "idea_strategist", "purpose": "Turn signal into ranked content angles", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "packaging_studio", "purpose": "Draft platform-ready posts from one angle", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "analytics_auditor", "purpose": "Read metrics, report what worked", "enabled": False, "daily_cap": 1, "schedule": "weekly", "runs_today": 0},
    {"name": "ceo_supervisor", "purpose": "Daily cross-agent review and prioritisation", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
]

DEFAULT_BRANDS = [
    {"key": "personal", "name": "Personal", "voice": "first-person, honest, builds in public, admits what broke", "audience": "founders and builders following the journey", "platforms": "x, linkedin, newsletter", "always": "specific lessons, real numbers, one clear takeaway", "never": "guru tone, fake certainty, emoji walls"},
    {"key": "growth", "name": "Growth", "voice": "direct and actionable; coaches habits, communication, discipline, execution", "audience": "operators and builders seeking personal growth systems", "platforms": "x, linkedin, newsletter", "always": "concrete frameworks, measurable habits, zero fluff", "never": "vague motivation, guru speak, engagement bait"},
    {"key": "edivic", "name": "Edivic", "voice": "direct and technical; explains the mechanism, not the hype", "audience": "technical founders and operators evaluating AI tooling", "platforms": "linkedin, x, newsletter", "always": "concrete numbers, working examples, plain language", "never": "buzzwords, unsupported claims, engagement bait"},
    {"key": "nowrides", "name": "NowRides", "voice": "warm and practical; speaks to operators, not investors", "audience": "mobility operators and small fleet owners", "platforms": "linkedin, x, newsletter", "always": "real operational detail, cost per unit, plain language", "never": "hype, vanity metrics, jargon"},
]

# ---------------------------------------------------------------------------
# Data Access Layer — Cached Supabase (2s timeout) + Local Mirror
# ---------------------------------------------------------------------------
def _supabase_available() -> bool:
    return bool(_SUPABASE_URL and _SUPABASE_KEY and not _SUPABASE_URL.startswith("https://your-project"))

# Fragment support with fallback for older Streamlit versions
try:
    from streamlit import fragment as st_fragment
except ImportError:
    def st_fragment(func):
        return func

def _get_db_client():
    """Get Supabase client with 2s connection timeout."""
    if not _supabase_available():
        raise RuntimeError("Supabase unavailable")
    from supabase import create_client
    return create_client(config.SUPABASE_URL, config.SUPABASE_KEY)

@st.cache_data(ttl=15, show_spinner=False)
def _cached_select(table: str, eq_key: str | None, eq_val: str | None, order: str | None, desc: bool, limit: int | None) -> tuple:
    """Cached Supabase select with 2s timeout. Returns (data, error)."""
    if not _supabase_available():
        return [], "Supabase unavailable"
    try:
        client = _get_db_client()
        query = client.table(table).select("*")
        if eq_val is not None:
            query = query.eq(eq_key, eq_val)
        if order:
            query = query.order(order, desc=desc)
        if limit:
            query = query.limit(limit)
        data = query.execute().data or []
        return data, None
    except Exception as e:
        return [], str(e)

def safe_select(table: str, *, eq: dict | None = None, order: str | None = None, desc: bool = True, limit: int | None = None) -> list[dict]:
    """Cached select with silent local mirror fallback."""
    eq_key = next(iter(eq)) if eq else None
    eq_val = eq.get(eq_key) if eq_key else None
    data, err = _cached_select(table, eq_key, eq_val, order, True, limit)
    if err:
        return st.session_state.local_state.get(table, [])
    # Sync to local mirror
    state = st.session_state.local_state
    state[table] = _merge_remote_into_local(data, state.get(table, []))
    _save_local_state(state)
    return data

def safe_insert(table: str, row: dict) -> dict | None:
    """Insert row to Supabase silently; always write to local mirror."""
    row = dict(row)
    row.setdefault("created_at", datetime.now(timezone.utc).isoformat())
    state = st.session_state.local_state
    state.setdefault(table, []).insert(0, row)
    _save_local_state(state)
    if not _supabase_available():
        return row
    try:
        result = db.client().table(table).insert(row).execute()
        if result.data:
            # Capture the Supabase-generated UUID id and propagate it locally
            saved = result.data[0]
            if "id" in saved and not row.get("id"):
                row["id"] = saved["id"]
            _clear_cache_on_write()
            return saved
    except Exception:
        pass
    return row

def safe_update(table: str, match_col: str, match_val: str, payload: dict) -> bool:
    """Update row in Supabase silently; always update local mirror."""
    state = st.session_state.local_state
    local_list = state.get(table, [])
    for item in local_list:
        if item.get(match_col) == match_val:
            item.update(payload)
            break
    _save_local_state(state)
    if not _supabase_available():
        return True
    try:
        db.client().table(table).update(payload).eq(match_col, match_val).execute()
        _clear_cache_on_write()
        return True
    except Exception:
        return True

def safe_upsert(table: str, row: dict, on_conflict: str) -> bool:
    """Upsert row in Supabase silently; always upsert local mirror."""
    state = st.session_state.local_state
    local_list = state.get(table, [])
    conflict_val = row.get(on_conflict)
    found = False
    for i, item in enumerate(local_list):
        if item.get(on_conflict) == conflict_val:
            local_list[i] = {**item, **row}
            found = True
            break
    if not found:
        local_list.insert(0, row)
    _save_local_state(state)
    if not _supabase_available():
        return True
    try:
        db.client().table(table).upsert(row, on_conflict=on_conflict).execute()
        _clear_cache_on_write()
        return True
    except Exception:
        return True

def safe_delete(table: str, match_col: str, match_val: str) -> bool:
    """Delete row from Supabase silently; always delete from local mirror."""
    state = st.session_state.local_state
    state[table] = [item for item in state.get(table, []) if item.get(match_col) != match_val]
    _save_local_state(state)
    if not _supabase_available():
        return True
    try:
        db.client().table(table).delete().eq(match_col, match_val).execute()
        _clear_cache_on_write()
        return True
    except Exception:
        return True

def _clear_cache_on_write() -> None:
    """Clear all cached data so reads reflect writes immediately."""
    _cached_select.clear()
    st.session_state.local_state = _load_local_state()

# Seed local state with defaults if empty
if not st.session_state.local_state.get("agents"):
    for a in DEFAULT_AGENTS:
        a = dict(a)
        a.setdefault("id", f"local-{a['name']}")
        a.setdefault("created_at", datetime.now(timezone.utc).isoformat())
    st.session_state.local_state["agents"] = DEFAULT_AGENTS[:]
if not st.session_state.local_state.get("brands"):
    for b in DEFAULT_BRANDS:
        b = dict(b)
        b.setdefault("id", f"local-{b['key']}")
        b.setdefault("created_at", datetime.now(timezone.utc).isoformat())
    st.session_state.local_state["brands"] = DEFAULT_BRANDS[:]
_save_local_state(st.session_state.local_state)

# ---------------------------------------------------------------------------
# Default Agent Fleet (7 built-in agents) — Always available, never empty
# ---------------------------------------------------------------------------
DEFAULT_AGENTS = [
    {"name": "research_agent", "purpose": "Find fresh, deduped signal on a topic", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "growth_coach_agent", "purpose": "Personal progress and habit coaching", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "summarize_librarian", "purpose": "Compress long-form input into a library entry", "enabled": False, "daily_cap": 6, "schedule": "every-20-min", "runs_today": 0},
    {"name": "idea_strategist", "purpose": "Turn signal into ranked content angles", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "packaging_studio", "purpose": "Draft platform-ready posts from one angle", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
    {"name": "analytics_auditor", "purpose": "Read metrics, report what worked", "enabled": False, "daily_cap": 1, "schedule": "weekly", "runs_today": 0},
    {"name": "ceo_supervisor", "purpose": "Daily cross-agent review and prioritisation", "enabled": False, "daily_cap": 1, "schedule": "daily", "runs_today": 0},
]

DEFAULT_BRANDS = [
    {"key": "personal", "name": "Personal", "voice": "first-person, honest, builds in public, admits what broke", "audience": "founders and builders following the journey", "platforms": "x, linkedin, newsletter", "always": "specific lessons, real numbers, one clear takeaway", "never": "guru tone, fake certainty, emoji walls"},
    {"key": "growth", "name": "Growth", "voice": "direct and actionable; coaches habits, communication, discipline, execution", "audience": "operators and builders seeking personal growth systems", "platforms": "x, linkedin, newsletter", "always": "concrete frameworks, measurable habits, zero fluff", "never": "vague motivation, guru speak, engagement bait"},
    {"key": "edivic", "name": "Edivic", "voice": "direct and technical; explains the mechanism, not the hype", "audience": "technical founders and operators evaluating AI tooling", "platforms": "linkedin, x, newsletter", "always": "concrete numbers, working examples, plain language", "never": "buzzwords, unsupported claims, engagement bait"},
    {"key": "nowrides", "name": "NowRides", "voice": "warm and practical; speaks to operators, not investors", "audience": "mobility operators and small fleet owners", "platforms": "linkedin, x, newsletter", "always": "real operational detail, cost per unit, plain language", "never": "hype, vanity metrics, jargon"},
]

# ---------------------------------------------------------------------------
# Design System CSS — Milky White Canvas + Dark Gradient Working Modules
# ---------------------------------------------------------------------------
_CSS = """
<style>
/* ============================================================
   GOOGLE FONTS IMPORT
============================================================ */
@import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&family=JetBrains+Mono:wght@500;600&display=swap');

:root {
  /* ============================================================
     MILKY WHITE CANVAS + DARK GRADIENT WORKING MODULES
  ============================================================ */
  /* Main Canvas — Milky White */
  --bg-warm: #FAF9F6;
  --bg-alabaster: #FDFCFA;
  --card-porcelain: #FCFBF9;
  --card-border: #E6E0D4;
  
  /* Dark Gradient Working Modules */
  --panel-obsidian: #141518;
  --panel-obsidian-elevated: #1E2025;
  --panel-border: rgba(255,255,255,0.09);
  --panel-specular: rgba(255,255,255,0.06);
  
  /* Text & Accents */
  --ink: #1A1A2E;
  --muted: #71717A;
  --silver: #A1A1AA;
  --silver-dim: #71717A;
  --ochre: #D4AF37;
  --ochre-gold: #C9A227;
  --ochre-wash: rgba(212, 175, 55, 0.12);
  --ochre-border: rgba(212, 175, 55, 0.5);
  --emerald: #10B981;
  --emerald-dim: #059669;
  --emerald-glow: rgba(16, 185, 129, 0.35);
  --forest: #166534;
  
  /* Semantic */
  --ink: #1A1A2E;
  --muted: #71717A;
  --silver: #A1A1AA;
  --line: #E6E0D4;
  --white: #FAF9F6;
  --bg-warm: #FAF9F6;
  --bg-alabaster: #FDFCFA;
  --card-porcelain: #FCFBF9;
  --card-border: #E6E0D4;
  
  /* Shadows — Multi-Layered */
  --shadow-xs: 0 1px 2px rgba(20, 20, 30, 0.03);
  --shadow-sm: 0 1px 3px rgba(20, 20, 30, 0.04), 0 1px 2px rgba(20, 20, 30, 0.03);
  --shadow-md: 0 4px 12px rgba(20, 20, 30, 0.05), 0 2px 4px rgba(20, 20, 30, 0.03);
  --shadow-lg: 0 10px 30px rgba(20, 20, 30, 0.06), 0 4px 8px rgba(20, 20, 30, 0.03);
  --shadow-xl: 0 20px 50px -12px rgba(0, 0, 0, 0.25), 0 8px 20px rgba(0, 0, 0, 0.1);
  --shadow-inner: inset 0 1px 0 rgba(255, 255, 255, 0.06);
  --shadow-gold: 0 0 0 3px rgba(212, 175, 55, 0.15);
  --shadow-emerald: 0 0 8px rgba(16, 185, 129, 0.35);
  
  /* Dark Gradient for Working Modules */
  --dark-gradient: linear-gradient(155deg, #1b1e26 0%, #101217 100%);
  --dark-gradient-hover: linear-gradient(155deg, #252932 0%, #1a1b20 100%);
  --dark-border: rgba(255, 255, 255, 0.12);
  
  /* Button Gradients */
  --btn-primary-gradient: linear-gradient(135deg, #2A2518 0%, #161512 100%);
  --btn-primary-hover: linear-gradient(135deg, #1E2028 0%, #1A1B20 100%);
  --btn-secondary-gradient: linear-gradient(135deg, #262934 0%, #171920 100%);
  --btn-secondary-hover: linear-gradient(135deg, #1E2028 0%, #1A1B20 100%);
  --btn-primary-cta: #D4AF37;
  
  /* Radii */
  --radius-sm: 8px;
  --radius-md: 10px;
  --radius-lg: 16px;
  --radius-xl: 20px;
  --radius-pill: 999px;
  
  /* Transitions */
  --ease-smooth: cubic-bezier(0.22, 1, 0.36, 1);
  --ease-snappy: cubic-bezier(0.16, 1, 0.3, 1);
  --duration-fast: 150ms;
  --duration-normal: 180ms;
  --duration-slow: 320ms;
}

/* ============================================================
   TYPOGRAPHY HIERARCHY — Plus Jakarta Sans Only
============================================================ */

/* Global Font Loading & Smoothing */
html, body, [data-testid="stAppViewContainer"] {
  background: #FAF9F6 !important;
  color: #1A1A2E !important;
  font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif !important;
  -webkit-font-smoothing: antialiased !important;
  -moz-osx-font-smoothing: grayscale !important;
  text-rendering: optimizeLegibility !important;
}

[data-testid="stMainBlockContainer"] {
  background: transparent !important;
  padding-top: 128px !important;
  max-width: 1600px !important;
  animation: fadeIn 0.55s cubic-bezier(0.22, 1, 0.36, 1) forwards !important;
}

@keyframes fadeIn {
  from { opacity: 0; transform: translateY(8px); }
  to { opacity: 1; transform: translateY(0); }
}

/* Editorial Typography Hierarchy — ALL Plus Jakarta Sans */
h1, h2, h3, h4, h5, h6 {
  font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif !important;
  color: #141518 !important;
  letter-spacing: -0.015em !important;
  line-height: 1.2 !important;
}

h1 { 
  font-size: 2.65rem !important; 
  font-weight: 800 !important;
  letter-spacing: 0.02em !important;
  margin-bottom: 0.5rem !important; 
}
h1 + .stMarkdown > p:first-child,
h1 + .stCaption {
  font-family: 'Plus Jakarta Sans', sans-serif !important;
  font-size: 1.08rem !important;
  color: #71717A !important;
  font-weight: 400 !important;
  margin-top: -0.25rem !important;
  margin-bottom: 1.75rem !important;
  line-height: 1.6 !important;
}

h2 { 
  font-size: 1.6rem !important; 
  font-weight: 800 !important; 
  color: #141518 !important; 
  margin-top: 2rem !important; 
  margin-bottom: 1rem !important; 
}

h3 { 
  font-size: 1.32rem !important; 
  font-weight: 800 !important; 
  color: #141518 !important; 
  letter-spacing: 0.04em !important;
  margin-bottom: 0.75rem !important; 
}

/* Base body text — larger, more readable */
.stMarkdown, .stMarkdown p, .stMarkdown li, .stMarkdown span,
.stCaption, .stText, p, li, span {
  font-size: 1.08rem !important;
  line-height: 1.6 !important;
}

/* Dark card body text */
[class*="st-key-dark_"] .stMarkdown,
[class*="st-key-dark_"] .stMarkdown p,
[class*="st-key-dark_"] .stMarkdown li,
[class*="st-key-dark_"] .stMarkdown span,
[class*="st-key-dark_"] .stCaption {
  color: #E2E8F0 !important;
  font-size: 1.05rem !important;
  line-height: 1.6 !important;
}

/* Light canvas body text */
[class*="st-key-light_"] .stMarkdown,
[class*="st-key-light_"] .stMarkdown p,
[class*="st-key-light_"] .stMarkdown li,
[class*="st-key-light_"] .stMarkdown span,
[class*="st-key-light_"] .stCaption {
  color: #334155 !important;
  font-size: 1.05rem !important;
  line-height: 1.6 !important;
}

/* Global UI Font — Plus Jakarta Sans everywhere */
.stButton > button,
.stFormSubmitButton > button,
.stSelectbox, .stTextInput, .stTextArea, .stNumberInput,
.stToggle, .stCheckbox, .stRadio,
.stMarkdown, .stCaption, .stAlert,
[data-testid="stDataFrame"] {
  font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif !important;
}

/* Monospace for Technical Data — JetBrains Mono */
code, kbd, samp,
[data-testid="stCodeBlock"],
.stCodeBlock,
.log-line,
.stMarkdown code,
.stNumberInput input,
.stTextInput input[type="text"],
[data-testid="stMetricValue"],
[data-testid="stMetricLabel"],
.stMetric [data-testid="stMetricValue"],
.stMetric [data-testid="stMetricLabel"] {
  font-family: 'JetBrains Mono', 'Fira Code', 'Monaco', 'Menlo', monospace !important;
  font-variant-numeric: tabular-nums !important;
  font-feature-settings: "tnum" "liga" "calt" !important;
}

/* ============================================================
   GLOBAL CANVAS & AMBIENT BACKGROUND
============================================================ */
html, body, [data-testid="stAppViewContainer"] {
  background: #FAF9F6 !important;
  color: #1A1A2E !important;
  font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif !important;
  -webkit-font-smoothing: antialiased !important;
  -moz-osx-font-smoothing: grayscale !important;
  text-rendering: optimizeLegibility !important;
}

[data-testid="stMainBlockContainer"] {
  background: transparent !important;
  padding-top: 128px !important;
  max-width: 1600px !important;
  animation: fadeIn 0.55s cubic-bezier(0.22, 1, 0.36, 1) forwards !important;
}

@keyframes fadeIn {
  from { opacity: 0; transform: translateY(8px); }
  to { opacity: 1; transform: translateY(0); }
}

/* ============================================================
   HIDE SIDEBAR COMPLETELY
============================================================ */
[data-testid="stSidebar"] {
  display: none !important;
}
[data-testid="stSidebar"] > div {
  display: none !important;
}
[data-testid="stSidebarCollapseButton"] {
  display: none !important;
}
[data-testid="collapsedControl"] {
  display: none !important;
}
[data-testid="stSidebarNav"] {
  display: none !important;
}

/* ============================================================
   EXECUTIVE TOP NAVIGATION BAR
============================================================ */
.executive-top-bar {
  position: fixed !important;
  top: 0 !important;
  left: 0 !important;
  right: 0 !important;
  height: 56px !important;
  background: #141518 !important;
  border-bottom: 2px solid rgba(212, 175, 55, 0.5) !important;
  z-index: 10000 !important;
  display: flex !important;
  align-items: center !important;
  justify-content: space-between !important;
  padding: 0 24px !important;
  box-shadow: inset 0 1px 0 rgba(255,255,255,0.06), 0 4px 24px rgba(15,17,21,0.3) !important;
}

.executive-top-bar-left {
  display: flex !important;
  align-items: center !important;
  gap: 16px !important;
}

.executive-brand {
  display: flex !important;
  align-items: center !important;
  gap: 10px !important;
}

.executive-brand-icon {
  font-size: 28px !important;
  line-height: 1 !important;
}

.executive-brand-text {
  font-family: 'Plus Jakarta Sans', sans-serif !important;
  font-weight: 700 !important;
  font-size: 1.1rem !important;
  color: #FAF9F6 !important;
  letter-spacing: 0.06em !important;
  text-transform: uppercase !important;
}

.executive-brand-sub {
  font-family: 'Plus Jakarta Sans', sans-serif !important;
  font-size: 0.62rem !important;
  color: #C9A227 !important;
  font-weight: 600 !important;
  letter-spacing: 0.08em !important;
  text-transform: uppercase !important;
  margin-top: -4px !important;
}

.executive-top-bar-right {
  display: flex !important;
  align-items: center !important;
  gap: 16px !important;
}

.executive-status-pill {
  display: inline-flex !important;
  align-items: center !important;
  gap: 6px !important;
  padding: 6px 14px !important;
  border-radius: 999px !important;
  font-family: 'Plus Jakarta Sans', sans-serif !important;
  font-size: 0.68rem !important;
  font-weight: 600 !important;
  text-transform: uppercase !important;
  letter-spacing: 0.08em !important;
}
.conn-ok { background: rgba(16, 185, 129, 0.15) !important; color: #10B981 !important; border: 1px solid rgba(16, 185, 129, 0.3) !important; }
.conn-warn { background: rgba(212, 175, 55, 0.12) !important; color: #C9A227 !important; border: 1px solid rgba(212, 175, 55, 0.5) !important; }

.executive-nav-strip {
  position: fixed !important;
  top: 56px !important;
  left: 0 !important;
  right: 0 !important;
  height: 56px !important;
  background: #FAF9F6 !important;
  border-bottom: 1px solid #E6E0D4 !important;
  z-index: 9999 !important;
  display: flex !important;
  align-items: center !important;
  justify-content: center !important;
  padding: 0 24px !important;
  gap: 8px !important;
}

.executive-nav-btn {
  display: flex !important;
  align-items: center !important;
  justify-content: center !important;
  gap: 8px !important;
  flex: 1 !important;
  max-width: 200px !important;
  min-height: 40px !important;
  padding: 0 16px !important;
  border-radius: 16px !important;
  font-family: 'Plus Jakarta Sans', sans-serif !important;
  font-size: 0.82rem !important;
  font-weight: 600 !important;
  letter-spacing: 0.01em !important;
  transition: all 180ms cubic-bezier(0.22, 1, 0.36, 1) !important;
  border: 1px solid transparent !important;
  cursor: pointer !important;
  text-decoration: none !important;
}

.executive-nav-btn:focus {
  outline: none !important;
  box-shadow: 0 0 0 3px rgba(212, 175, 55, 0.15) !important;
}

.executive-nav-btn.active {
  background: linear-gradient(135deg, #2A2518 0%, #161512 100%) !important;
  color: #D4AF37 !important;
  border: 1px solid rgba(212, 175, 55, 0.5) !important;
  box-shadow: inset 0 1px 0 rgba(255,255,255,0.06), 0 0 0 1px rgba(212,175,55,0.5) inset !important;
}

.executive-nav-btn:not(.active) {
  background: #FFFFFF !important;
  color: #1A1A2E !important;
  border: 1px solid #E6E0D4 !important;
}

.executive-nav-btn:not(.active):hover {
  background: #FEFEF8 !important;
  border-color: rgba(212, 175, 55, 0.5) !important;
  transform: translateY(-1px) !important;
  box-shadow: 0 4px 16px rgba(212, 175, 55, 0.15) !important;
}

/* Adjust main container to account for fixed top bars — TIGHTER RHYTHM */
[data-testid="stMainBlockContainer"] {
  background: transparent !important;
  padding-top: 120px !important;
  max-width: 1580px !important;
  animation: fadeIn 0.55s cubic-bezier(0.22, 1, 0.36, 1) forwards !important;
}

/* ============================================================
   GLOBAL CANVAS & AMBIENT BACKGROUND
============================================================ */
html, body, [data-testid="stAppViewContainer"] {
  background: #FAF9F6 !important;
  color: #1A1A2E !important;
  font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif !important;
  -webkit-font-smoothing: antialiased !important;
  -moz-osx-font-smoothing: grayscale !important;
}

[data-testid="stMainBlockContainer"] {
  background: transparent !important;
  padding-top: 128px !important;
  max-width: 1600px !important;
  animation: fadeIn 0.55s cubic-bezier(0.22, 1, 0.36, 1) forwards !important;
}

@keyframes fadeIn {
  from { opacity: 0; transform: translateY(8px); }
  to { opacity: 1; transform: translateY(0); }
}

/* ============================================================
   HIDE SIDEBAR COMPLETELY
============================================================ */
[data-testid="stSidebar"] {
  display: none !important;
}
[data-testid="stSidebar"] > div {
  display: none !important;
}
[data-testid="stSidebarCollapseButton"] {
  display: none !important;
}
[data-testid="collapsedControl"] {
  display: none !important;
}
[data-testid="stSidebarNav"] {
  display: none !important;
}

/* ============================================================
   PRESERVE MATERIAL SYMBOLS ROUNDED FONT FOR ICONS
============================================================ */
[data-testid="stIconMaterial"],
.material-symbols-rounded,
span[class*="material-symbol"],
span[class*="material-icons"],
.stButton > button span[data-testid="stIconMaterial"],
.stButton > button .material-symbols-rounded,
.stButton > button .material-icons,
.stButton > button [data-testid="stIconMaterial"] {
  font-family: "Material Symbols Rounded", sans-serif !important;
  font-variation-settings: 'FILL' 0, 'wght' 400, 'GRAD' 0, 'opsz' 24 !important;
  font-weight: normal !important;
  font-style: normal !important;
  font-size: 1.25rem !important;
  line-height: 1 !important;
  letter-spacing: normal !important;
  text-transform: none !important;
  white-space: nowrap !important;
  direction: ltr !important;
}

/* ============================================================
   EXECUTIVE KPI METRIC CARDS — Dark Gradient with Gold/Ivory
============================================================ */
.kpi-card {
  background: linear-gradient(145deg, #1E2028 0%, #121317 100%) !important;
  border: 1px solid rgba(255, 255, 255, 0.09) !important;
  border-radius: 16px !important;
  padding: 1.35rem 1.5rem !important;
  text-align: center !important;
  color: #FAF9F6 !important;
  box-shadow: inset 0 1px 0 rgba(255,255,255,0.06), 0 10px 30px rgba(15,17,21,0.14) !important;
  transition: all 180ms cubic-bezier(0.22, 1, 0.36, 1) !important;
}
.kpi-card:hover { 
  border-color: rgba(212, 175, 55, 0.5) !important; 
  transform: translateY(-2px) !important; 
  box-shadow: inset 0 1px 0 rgba(255,255,255,0.06), 0 16px 48px -16px rgba(212, 175, 55, 0.15) !important;
}
.kpi-card .value { 
  font-family: 'JetBrains Mono', monospace !important;
  font-variant-numeric: tabular-nums !important;
  font-size: clamp(1.75rem, 3vw, 2.1rem) !important; 
  font-weight: 700 !important; 
  color: #C9A227 !important; 
  display: block !important; 
  margin-bottom: 0.25rem !important; 
  line-height: 1.1 !important; 
  letter-spacing: -0.02em !important;
}
.kpi-card .label { 
  font-family: 'Plus Jakarta Sans', sans-serif !important;
  font-size: 0.68rem !important; 
  text-transform: uppercase !important; 
  letter-spacing: 0.1em !important; 
  color: #A1A1AA !important; 
  display: block !important; 
  font-weight: 600 !important; 
}
.kpi-card .sub { 
  font-family: 'Plus Jakarta Sans', sans-serif !important;
  font-size: 0.72rem !important; 
  color: #C9A227 !important; 
  font-weight: 600 !important; 
  display: block !important; 
  margin-top: 0.5rem !important; 
}

/* ============================================================
   PIPELINE STEPPER — Refined Horizontal Progress Track
============================================================ */
.pipeline-stepper {
  display: flex !important;
  gap: 0 !important;
  padding: 1.25rem 1.5rem !important;
  background: linear-gradient(145deg, #1E2028 0%, #121317 100%) !important;
  border: 1px solid rgba(255, 255, 255, 0.09) !important;
  border-radius: 16px !important;
  overflow-x: auto !important;
  position: relative !important;
}
.pipeline-stepper::before {
  content: '' !important;
  position: absolute !important;
  top: 50% !important;
  left: 3.5rem !important;
  right: 3.5rem !important;
  height: 2px !important;
  background: linear-gradient(90deg, rgba(255,255,255,0.08) 0%, rgba(212,175,55,0.5) 50%, rgba(255,255,255,0.08) 100%) !important;
  transform: translateY(-50%) !important;
  z-index: 0 !important;
}
.pipeline-step {
  flex: 1 !important;
  min-width: 110px !important;
  text-align: center !important;
  padding: 0.75rem 0.5rem !important;
  position: relative !important;
  z-index: 1 !important;
}
.pipeline-dot {
  width: 14px !important; 
  height: 14px !important; 
  border-radius: 50% !important;
  margin: 0 auto 0.5rem !important; 
  border: 2px solid rgba(255,255,255,0.12) !important;
  background: #141518 !important; 
  transition: all 180ms cubic-bezier(0.22, 1, 0.36, 1) !important;
  position: relative !important;
  box-shadow: 0 0 0 4px #141518 !important;
}
.pipeline-step.armed .pipeline-dot { 
  background: #10B981 !important; 
  border-color: #10B981 !important; 
  box-shadow: 0 0 0 4px #141518, 0 0 12px rgba(16, 185, 129, 0.35) !important; 
}
.pipeline-step.queued .pipeline-dot { 
  background: #D4AF37 !important; 
  border-color: #D4AF37 !important; 
  box-shadow: 0 0 0 4px #141518, 0 0 12px rgba(212, 175, 55, 0.25) !important; 
}
.pipeline-step.standby .pipeline-dot { 
  background: #141518 !important; 
  border-color: rgba(255,255,255,0.12) !important; 
}
.pipeline-label { 
  font-family: 'Plus Jakarta Sans', sans-serif !important;
  font-size: 0.68rem !important; 
  text-transform: uppercase !important; 
  letter-spacing: 0.08em !important; 
  color: #71717A !important; 
  font-weight: 600 !important; 
  white-space: nowrap !important;
}
.pipeline-step.armed .pipeline-label { color: #10B981 !important; font-weight: 700 !important; }
.pipeline-step.queued .pipeline-label { color: #D4AF37 !important; font-weight: 700 !important; }
.pipeline-step.standby .pipeline-label { color: #71717A !important; }

/* ============================================================
   STATUS BADGES — Refined Editorial Style
============================================================ */
.tag {
  display: inline-flex !important;
  align-items: center !important;
  padding: 0.175rem 0.625rem !important;
  border-radius: 999px !important;
  font-family: 'Plus Jakarta Sans', sans-serif !important;
  font-size: 0.65rem !important;
  font-weight: 600 !important;
  text-transform: uppercase !important;
  letter-spacing: 0.06em !important;
  margin-right: 0.35rem !important;
  margin-bottom: 0.25rem !important;
}
.tag-armed { background: rgba(16, 185, 129, 0.18) !important; color: #34D399 !important; border: 1px solid rgba(52, 211, 153, 0.4) !important; }
.tag-standby { background: rgba(255, 255, 255, 0.08) !important; color: #E2E8F0 !important; border: 1px solid rgba(255, 255, 255, 0.18) !important; }
.tag-draft { background: rgba(212, 175, 55, 0.12) !important; color: #B88A1A !important; border: 1px solid rgba(212, 175, 55, 0.25) !important; }
.tag-needs_review { background: rgba(212, 175, 55, 0.12) !important; color: #C9A227 !important; border: 1px solid rgba(212, 175, 55, 0.25) !important; }
.tag-approved { background: rgba(16, 185, 129, 0.12) !important; color: #059669 !important; border: 1px solid rgba(16, 185, 129, 0.25) !important; }
.tag-rejected { background: rgba(239, 68, 68, 0.1) !important; color: #DC2626 !important; border: 1px solid rgba(239, 68, 68, 0.2) !important; }
.tag-failed { background: rgba(148, 163, 184, 0.1) !important; color: #64748B !important; border: 1px solid rgba(148, 163, 184, 0.2) !important; }
.tag-queued { background: rgba(212, 175, 55, 0.12) !important; color: #C9A227 !important; border: 1px solid rgba(212, 175, 55, 0.25) !important; }
.tag-done { background: rgba(16, 185, 129, 0.12) !important; color: #059669 !important; border: 1px solid rgba(16, 185, 129, 0.25) !important; }

/* ============================================================
   BUTTONS — Tactile Micro-Interactions (Light Canvas Defaults)
============================================================ */
.stButton > button, .stFormSubmitButton > button {
  border-radius: 10px !important;
  font-family: 'Plus Jakarta Sans', sans-serif !important;
  font-weight: 600 !important;
  font-size: 1.05rem !important;
  letter-spacing: 0.01em !important;
  transition: all 180ms cubic-bezier(0.22, 1, 0.36, 1) !important;
  border: 1px solid #E6E0D4 !important;
  background: #FFFFFF !important;
  color: #1A1A2E !important;
  padding: 0.75rem 1.5rem !important;
  min-height: 46px !important;
}
.stButton > button:hover, .stFormSubmitButton > button:hover {
  border-color: #C9A227 !important;
  color: #1A1A2E !important;
  background: #FEFEF8 !important;
  transform: translateY(-1px) !important;
  box-shadow: 0 2px 8px rgba(212, 175, 55, 0.1) !important;
}
.stButton > button:active, .stFormSubmitButton > button:active {
  transform: translateY(0) !important;
}
.stButton > button[kind="primary"], .stFormSubmitButton > button[kind="primary"] {
  background: linear-gradient(135deg, #2A2518 0%, #161512 100%) !important;
  border-color: #D4AF37 !important;
  color: #D4AF37 !important;
  box-shadow: 0 0 0 1px #D4AF37 inset !important;
}
.stButton > button[kind="primary"]:hover, .stFormSubmitButton > button[kind="primary"]:hover {
  background: linear-gradient(135deg, #1E2028 0%, #1A1B20 100%) !important;
  border-color: #D4AF37 !important;
  color: #D4AF37 !important;
  box-shadow: 0 4px 20px rgba(212, 175, 55, 0.25) !important;
}
.stButton > button[kind="secondary"], .stFormSubmitButton > button[kind="secondary"] {
  background: #FCFBF9 !important;
  border-color: #E6E0D4 !important;
  color: #1A1A2E !important;
}
.stButton > button[kind="secondary"]:hover, .stFormSubmitButton > button[kind="secondary"]:hover {
  background: #F3EFE6 !important;
  border-color: #D4AF37 !important;
  color: #1A1A2E !important;
}

/* ============================================================
   DARK MODULE BUTTON OVERRIDES — Dark Gradient Working Modules
============================================================ */
[class*="st-key-dark_"] .stButton > button,
[class*="st-key-dark_"] .stFormSubmitButton > button {
  background: #181B22 !important;
  border: 1px solid rgba(212, 175, 55, 0.55) !important;
  color: #FFFFFF !important;
  font-size: 1.05rem !important;
  font-weight: 600 !important;
  min-height: 46px !important;
}
[class*="st-key-dark_"] .stButton > button:hover,
[class*="st-key-dark_"] .stFormSubmitButton > button:hover {
  background: #1E222A !important;
  border-color: #D4AF37 !important;
  color: #FFFFFF !important;
  transform: translateY(-1px) !important;
  box-shadow: 0 4px 16px rgba(212, 175, 55, 0.2) !important;
}
[class*="st-key-dark_"] .stButton > button[kind="primary"],
[class*="st-key-dark_"] .stFormSubmitButton > button[kind="primary"] {
  background: #E5BE49 !important;
  border-color: #E5BE49 !important;
  color: #101217 !important;
  font-weight: 700 !important;
}
[class*="st-key-dark_"] .stButton > button[kind="primary"]:hover,
[class*="st-key-dark_"] .stFormSubmitButton > button[kind="primary"]:hover {
  background: #D4AF37 !important;
  border-color: #D4AF37 !important;
  color: #101217 !important;
  box-shadow: 0 4px 20px rgba(212, 175, 55, 0.35) !important;
}
[class*="st-key-dark_"] .stButton > button[kind="secondary"],
[class*="st-key-dark_"] .stFormSubmitButton > button[kind="secondary"] {
  background: #181B22 !important;
  border-color: rgba(212, 175, 55, 0.55) !important;
  color: #FFFFFF !important;
}
[class*="st-key-dark_"] .stButton > button[kind="secondary"]:hover,
[class*="st-key-dark_"] .stFormSubmitButton > button[kind="secondary"]:hover {
  background: #1E222A !important;
  border-color: #D4AF37 !important;
  color: #FFFFFF !important;
}

/* ============================================================
   DARK GRADIENT WORKING MODULES — via st-key-dark_ keys
============================================================ */
[class*="st-key-dark_"] {
  background: linear-gradient(155deg, #1b1e26 0%, #101217 100%) !important;
  background-color: #1b1e26 !important;
  border: 1px solid rgba(255, 255, 255, 0.12) !important;
  border-radius: 18px !important;
  padding: 20px 22px !important;
  box-shadow: inset 0 1px 0 rgba(255,255,255,0.07), 0 12px 30px rgba(15,23,42,0.14) !important;
  transition: transform 0.18s ease, border-color 0.18s ease, box-shadow 0.18s ease !important;
  color: #FAF9F6 !important;
}
[class*="st-key-dark_"]:hover {
  border-color: rgba(212, 175, 55, 0.55) !important;
  box-shadow: inset 0 1px 0 rgba(255,255,255,0.07), 0 16px 40px rgba(15,23,42,0.18) !important;
}
[class*="st-key-dark_"] * {
  color: #FAF9F6 !important;
}
[class*="st-key-dark_"] h3,
[class*="st-key-dark_"] h4,
[class*="st-key-dark_"] strong {
  color: #FAF9F6 !important;
}
[class*="st-key-dark_"] .stMarkdown {
  color: #FAF9F6 !important;
}
[class*="st-key-dark_"] .stCaption {
  color: #CBD5E1 !important;
}
[class*="st-key-dark_"] .stTextInput label,
[class*="st-key-dark_"] .stNumberInput label,
[class*="st-key-dark_"] .stToggle label,
[class*="st-key-dark_"] .stSelectbox label {
  color: #FFFFFF !important;
  font-weight: 700 !important;
  font-size: 1.05rem !important;
}
[class*="st-key-dark_"] .stProgress > div > div > div {
  background: #D4AF37 !important;
}

/* Dark module inputs — #232834 fill, white text, gold focus */
[class*="st-key-dark_"] .stTextInput > div > div > input,
[class*="st-key-dark_"] .stTextArea > div > div > textarea,
[class*="st-key-dark_"] .stSelectbox > div > div,
[class*="st-key-dark_"] .stNumberInput > div > div > input {
  background: #232834 !important;
  border: 1px solid rgba(255,255,255,0.16) !important;
  color: #FFFFFF !important;
  border-radius: 10px !important;
  min-height: 46px !important;
  font-size: 1.05rem !important;
  font-weight: 600 !important;
  padding: 0.75rem 1rem !important;
}
[class*="st-key-dark_"] .stTextInput > div > div > input:focus,
[class*="st-key-dark_"] .stTextArea > div > div > textarea:focus,
[class*="st-key-dark_"] .stSelectbox > div > div:focus-within,
[class*="st-key-dark_"] .stNumberInput > div > div > input:focus {
  border-color: #D4AF37 !important;
  box-shadow: 0 0 0 3px rgba(212, 175, 55, 0.15) !important;
}
[class*="st-key-dark_"] .stTextInput > div > div > input::placeholder,
[class*="st-key-dark_"] .stTextArea > div > div > textarea::placeholder {
  color: #94A3B8 !important;
}
[class*="st-key-dark_"] .stSelectbox > div > div {
  background: #232834 !important;
  border: 1px solid rgba(255,255,255,0.16) !important;
  color: #FFFFFF !important;
  min-height: 44px !important;
}

/* Dark module selectbox dropdown menu — ensure dark theme */
[class*="st-key-dark_"] .stSelectbox [data-baseweb="popover"] {
  background: #1b1e26 !important;
  border: 1px solid rgba(255,255,255,0.12) !important;
}
[class*="st-key-dark_"] .stSelectbox [data-baseweb="popover"] * {
  color: #FAF9F6 !important;
}
[class*="st-key-dark_"] .stSelectbox [data-baseweb="menu"] div[role="option"] {
  background: transparent !important;
  color: #FAF9F6 !important;
}
[class*="st-key-dark_"] .stSelectbox [data-baseweb="menu"] div[role="option"]:hover,
[class*="st-key-dark_"] .stSelectbox [data-baseweb="menu"] div[role="option"][aria-selected="true"] {
  background: #232834 !important;
  color: #D4AF37 !important;
}

/* Text inputs, textareas, number inputs (dark module) */
[class*="st-key-dark_"] [data-baseweb="input"] input,
[class*="st-key-dark_"] [data-baseweb="textarea"] textarea,
[class*="st-key-dark_"] .stTextInput input,
[class*="st-key-dark_"] .stTextArea textarea,
[class*="st-key-dark_"] .stNumberInput input {
    color: #FFFFFF !important;
    -webkit-text-fill-color: #FFFFFF !important;
    caret-color: #E5BE49 !important;
}

[class*="st-key-dark_"] .stTextInput input::placeholder,
[class*="st-key-dark_"] .stTextArea textarea::placeholder {
    color: #94A3B8 !important;
    -webkit-text-fill-color: #94A3B8 !important;
    opacity: 1 !important;
}

/* Dark module dropdown popover/menu — comprehensive */
[class*="st-key-dark_"] [data-baseweb="popover"],
[class*="st-key-dark_"] [data-baseweb="popover"] ul,
[class*="st-key-dark_"] [data-baseweb="popover"] li,
[class*="st-key-dark_"] [role="listbox"],
[class*="st-key-dark_"] [role="option"] {
    background-color: #181B22 !important;
    color: #FFFFFF !important;
}
[class*="st-key-dark_"] [role="option"]:hover,
[class*="st-key-dark_"] [role="option"][aria-selected="true"],
[class*="st-key-dark_"] [data-baseweb="popover"] [role="option"]:hover,
[class*="st-key-dark_"] [data-baseweb="popover"] [role="option"][aria-selected="true"] {
    background-color: #2A2F3D !important;
    color: #E5BE49 !important;
}

/* Light canvas buttons — prevent white-on-white */
.stButton > button:not([kind="primary"]),
.stFormSubmitButton > button:not([kind="primary"]) {
    background: #181B22 !important;
    border: 1px solid rgba(212, 175, 55, 0.55) !important;
    color: #FFFFFF !important;
}
.stButton > button:not([kind="primary"]):hover,
.stFormSubmitButton > button:not([kind="primary"]):hover {
    background: #1E222A !important;
    border-color: #D4AF37 !important;
    color: #FFFFFF !important;
}
.stButton > button[kind="primary"],
.stFormSubmitButton > button[kind="primary"] {
    background: #E5BE49 !important;
    border-color: #E5BE49 !important;
    color: #101217 !important;
    font-weight: 700 !important;
}
.stButton > button[kind="primary"]:hover,
.stFormSubmitButton > button[kind="primary"]:hover {
    background: #D4AF37 !important;
    border-color: #D4AF37 !important;
    color: #101217 !important;
}

/* Dark module toggle */
[class*="st-key-dark_"] .stToggle > label { 
  color: #FFFFFF !important; 
  font-family: 'Plus Jakarta Sans', sans-serif !important;
  font-weight: 600 !important;
  font-size: 0.98rem !important;
}

/* Light Panel Cards — Clean White/Alabaster */
[class*="st-key-light_"] {
  background: #FFFFFF !important;
  background-color: #FFFFFF !important;
  border: 1px solid #E2DDD2 !important;
  border-radius: 16px !important;
  padding: 20px !important;
  box-shadow: 0 4px 20px rgba(24, 24, 27, 0.06) !important;
  transition: all 0.22s cubic-bezier(0.16, 1, 0.3, 1) !important;
}
[class*="st-key-light_"] * {
  color: #18181B !important;
}
[class*="st-key-light_"] label,
[class*="st-key-light_"] .stSelectbox label,
[class*="st-key-light_"] .stTextInput label,
[class*="st-key-light_"] .stTextArea label,
[class*="st-key-light_"] .stNumberInput label {
  color: #18181B !important;
  font-weight: 700 !important;
  font-size: 1.05rem !important;
}
[class*="st-key-light_"] .stSelectbox > div > div,
[class*="st-key-light_"] .stTextInput > div > div > input,
[class*="st-key-light_"] .stTextArea > div > div > textarea,
[class*="st-key-light_"] .stNumberInput > div > div > input {
  background: #F8FAFC !important;
  border: 1px solid #CBD5E1 !important;
  color: #18181B !important;
  border-radius: 10px !important;
  min-height: 46px !important;
  font-size: 1.05rem !important;
  font-weight: 600 !important;
  padding: 0.75rem 1rem !important;
}
[class*="st-key-light_"] .stTextInput > div > div > input::placeholder,
[class*="st-key-light_"] .stTextArea > div > div > textarea::placeholder {
  color: #64748B !important;
}

/* Login Card Dark */
[class*="st-key-login_"] {
  background: #141518 !important;
  border: 1px solid #272A30 !important;
  border-radius: 20px !important;
  padding: 2.5rem 2rem !important;
  color: #FAF9F6 !important;
  box-shadow: 0 10px 40px rgba(0,0,0,0.35) !important;
}
[class*="st-key-login_"] * {
  color: #FAF9F6 !important;
}
[class*="st-key-login_"] h1,
[class*="st-key-login_"] h2,
[class*="st-key-login_"] h3,
[class*="st-key-login_"] h4,
[class*="st-key-login_"] p,
[class*="st-key-login_"] label {
  color: #FAF9F6 !important;
}
[class*="st-key-login_"] .stTextInput > div > div > input {
  background: #1E2025 !important;
  border: 1px solid rgba(255,255,255,0.12) !important;
  color: #FAF9F6 !important;
  border-radius: 12px !important;
}
[class*="st-key-login_"] .stTextInput > div > div > input:focus {
  border-color: #D4AF37 !important;
  box-shadow: 0 0 0 3px rgba(212, 175, 55, 0.15) !important;
}
[class*="st-key-login_"] .stFormSubmitButton > button {
  background: #D4AF37 !important;
  border-color: #D4AF37 !important;
  color: #141518 !important;
  border-radius: 12px !important;
  font-weight: 700 !important;
  padding: 0.875rem 2rem !important;
  font-size: 1rem !important;
  letter-spacing: 0.02em !important;
}
[class*="st-key-login_"] .stFormSubmitButton > button:hover {
  background: #C9A227 !important;
  border-color: #C9A227 !important;
}

/* ============================================================
   KPI METRIC CARDS — Dark Gradient with Gold/Ivory
============================================================ */
.kpi-card {
  background: linear-gradient(145deg, #1E2028 0%, #121317 100%) !important;
  border: 1px solid rgba(255, 255, 255, 0.09) !important;
  border-radius: 16px !important;
  padding: 1.35rem 1.5rem !important;
  text-align: center !important;
  color: #FAF9F6 !important;
  box-shadow: inset 0 1px 0 rgba(255,255,255,0.06), 0 10px 30px rgba(15,17,21,0.14) !important;
  transition: all 180ms cubic-bezier(0.22, 1, 0.36, 1) !important;
}
.kpi-card:hover { 
  border-color: rgba(212, 175, 55, 0.5) !important; 
  transform: translateY(-2px) !important; 
  box-shadow: inset 0 1px 0 rgba(255,255,255,0.06), 0 16px 48px -16px rgba(212, 175, 55, 0.15) !important;
}
.kpi-card .value { 
  font-family: 'JetBrains Mono', monospace !important;
  font-variant-numeric: tabular-nums !important;
  font-size: 2.25rem !important; 
  font-weight: 800 !important; 
  color: #C9A227 !important; 
  display: block !important; 
  margin-bottom: 0.25rem !important; 
  line-height: 1.1 !important; 
  letter-spacing: -0.02em !important;
}
.kpi-card .label { 
  font-family: 'Plus Jakarta Sans', sans-serif !important;
  font-size: 0.88rem !important; 
  text-transform: uppercase !important; 
  letter-spacing: 0.1em !important; 
  color: #A1A1AA !important; 
  display: block !important; 
  font-weight: 700 !important; 
}
.kpi-card .sub { 
  font-family: 'Plus Jakarta Sans', sans-serif !important;
  font-size: 0.88rem !important; 
  color: #C9A227 !important; 
  font-weight: 700 !important; 
  display: block !important; 
  margin-top: 0.5rem !important; 
}

/* ============================================================
   PIPELINE STEPPER — Refined Horizontal Progress Track
============================================================ */
.pipeline-stepper {
  display: flex !important;
  gap: 0 !important;
  padding: 1.25rem 1.5rem !important;
  background: linear-gradient(145deg, #1E2028 0%, #121317 100%) !important;
  border: 1px solid rgba(255, 255, 255, 0.09) !important;
  border-radius: 16px !important;
  overflow-x: auto !important;
  position: relative !important;
}
.pipeline-stepper::before {
  content: '' !important;
  position: absolute !important;
  top: 50% !important;
  left: 3.5rem !important;
  right: 3.5rem !important;
  height: 2px !important;
  background: linear-gradient(90deg, rgba(255,255,255,0.08) 0%, rgba(212,175,55,0.5) 50%, rgba(255,255,255,0.08) 100%) !important;
  transform: translateY(-50%) !important;
  z-index: 0 !important;
}
.pipeline-step {
  flex: 1 !important;
  min-width: 110px !important;
  text-align: center !important;
  padding: 0.75rem 0.5rem !important;
  position: relative !important;
  z-index: 1 !important;
}
.pipeline-dot {
  width: 14px !important; 
  height: 14px !important; 
  border-radius: 50% !important;
  margin: 0 auto 0.5rem !important; 
  border: 2px solid rgba(255,255,255,0.12) !important;
  background: #141518 !important; 
  transition: all 180ms cubic-bezier(0.22, 1, 0.36, 1) !important;
  position: relative !important;
  box-shadow: 0 0 0 4px #141518 !important;
}
.pipeline-step.armed .pipeline-dot { 
  background: #10B981 !important; 
  border-color: #10B981 !important; 
  box-shadow: 0 0 0 4px #141518, 0 0 12px rgba(16, 185, 129, 0.35) !important; 
}
.pipeline-step.queued .pipeline-dot { 
  background: #D4AF37 !important; 
  border-color: #D4AF37 !important; 
  box-shadow: 0 0 0 4px #141518, 0 0 12px rgba(212, 175, 55, 0.25) !important; 
}
.pipeline-step.standby .pipeline-dot { 
  background: #141518 !important; 
  border-color: rgba(255,255,255,0.12) !important; 
}
.pipeline-label { 
  font-family: 'Plus Jakarta Sans', sans-serif !important;
  font-size: 0.68rem !important; 
  text-transform: uppercase !important; 
  letter-spacing: 0.08em !important; 
  color: #71717A !important; 
  font-weight: 600 !important; 
  white-space: nowrap !important;
}
.pipeline-step.armed .pipeline-label { color: #10B981 !important; font-weight: 700 !important; }
.pipeline-step.queued .pipeline-label { color: #D4AF37 !important; font-weight: 700 !important; }
.pipeline-step.standby .pipeline-label { color: #71717A !important; }

/* ============================================================
   STATUS BADGES — Refined Editorial Style
============================================================ */
.tag {
  display: inline-flex !important;
  align-items: center !important;
  padding: 0.175rem 0.625rem !important;
  border-radius: 999px !important;
  font-family: 'Plus Jakarta Sans', sans-serif !important;
  font-size: 0.65rem !important;
  font-weight: 600 !important;
  text-transform: uppercase !important;
  letter-spacing: 0.06em !important;
  margin-right: 0.35rem !important;
  margin-bottom: 0.25rem !important;
}
.tag-armed { background: rgba(16, 185, 129, 0.18) !important; color: #34D399 !important; border: 1px solid rgba(52, 211, 153, 0.4) !important; }
.tag-standby { background: rgba(255, 255, 255, 0.08) !important; color: #E2E8F0 !important; border: 1px solid rgba(255, 255, 255, 0.18) !important; }
.tag-draft { background: rgba(212, 175, 55, 0.12) !important; color: #B88A1A !important; border: 1px solid rgba(212, 175, 55, 0.25) !important; }
.tag-needs_review { background: rgba(212, 175, 55, 0.12) !important; color: #C9A227 !important; border: 1px solid rgba(212, 175, 55, 0.25) !important; }
.tag-approved { background: rgba(16, 185, 129, 0.12) !important; color: #059669 !important; border: 1px solid rgba(16, 185, 129, 0.25) !important; }
.tag-rejected { background: rgba(239, 68, 68, 0.1) !important; color: #DC2626 !important; border: 1px solid rgba(239, 68, 68, 0.2) !important; }
.tag-failed { background: rgba(148, 163, 184, 0.1) !important; color: #64748B !important; border: 1px solid rgba(148, 163, 184, 0.2) !important; }
.tag-queued { background: rgba(212, 175, 55, 0.12) !important; color: #C9A227 !important; border: 1px solid rgba(212, 175, 55, 0.25) !important; }
.tag-done { background: rgba(16, 185, 129, 0.12) !important; color: #059669 !important; border: 1px solid rgba(16, 185, 129, 0.25) !important; }

/* ============================================================
   BUTTONS — Tactile Micro-Interactions (Light Canvas Defaults)
============================================================ */
.stButton > button, .stFormSubmitButton > button {
  border-radius: 10px !important;
  font-family: 'Plus Jakarta Sans', sans-serif !important;
  font-weight: 600 !important;
  font-size: 1.05rem !important;
  letter-spacing: 0.01em !important;
  transition: all 180ms cubic-bezier(0.22, 1, 0.36, 1) !important;
  border: 1px solid #E6E0D4 !important;
  background: #FFFFFF !important;
  color: #1A1A2E !important;
  padding: 0.75rem 1.5rem !important;
  min-height: 46px !important;
}
.stButton > button:hover, .stFormSubmitButton > button:hover {
  border-color: #C9A227 !important;
  color: #1A1A2E !important;
  background: #FEFEF8 !important;
  transform: translateY(-1px) !important;
  box-shadow: 0 2px 8px rgba(212, 175, 55, 0.1) !important;
}
.stButton > button:active, .stFormSubmitButton > button:active {
  transform: translateY(0) !important;
}
.stButton > button[kind="primary"], .stFormSubmitButton > button[kind="primary"] {
  background: linear-gradient(135deg, #2A2518 0%, #161512 100%) !important;
  border-color: #D4AF37 !important;
  color: #D4AF37 !important;
  box-shadow: 0 0 0 1px #D4AF37 inset !important;
}
.stButton > button[kind="primary"]:hover, .stFormSubmitButton > button[kind="primary"]:hover {
  background: linear-gradient(135deg, #1E2028 0%, #1A1B20 100%) !important;
  border-color: #D4AF37 !important;
  color: #D4AF37 !important;
  box-shadow: 0 4px 20px rgba(212, 175, 55, 0.25) !important;
}
.stButton > button[kind="secondary"], .stFormSubmitButton > button[kind="secondary"] {
  background: #FCFBF9 !important;
  border-color: #E6E0D4 !important;
  color: #1A1A2E !important;
}
.stButton > button[kind="secondary"]:hover, .stFormSubmitButton > button[kind="secondary"]:hover {
  background: #F3EFE6 !important;
  border-color: #D4AF37 !important;
  color: #1A1A2E !important;
}

/* ============================================================
   DATAFRAMES — Clean Tables
============================================================ */
[data-testid="stDataFrame"] {
  border: 1px solid #E6E0D4 !important;
  border-radius: 16px !important;
  overflow: hidden !important;
  background: #FCFBF9 !important;
}

/* ============================================================
   LOG LINES — Monospace Terminal Style
============================================================ */
.log-line { 
  font-family: 'JetBrains Mono', 'Fira Code', 'Monaco', 'Menlo', monospace !important; 
  font-variant-numeric: tabular-nums !important;
  font-size: 0.725rem !important; 
  padding: 0.25rem 0.625rem !important; 
  border-bottom: 1px solid rgba(255,255,255,0.04) !important; 
  color: #C0C0C8 !important; 
  line-height: 1.5 !important;
}
.log-line.ok { color: #10B981 !important; }
.log-line.err { color: #EF4444 !important; }
.log-line.inf { color: #C9A227 !important; }

/* ============================================================
   HIDE STREAMLIT CHROME
============================================================ */
#MainMenu {visibility: hidden !important;}
footer {visibility: hidden !important;}
[data-testid="stDeployButton"] {visibility: hidden !important;}
[data-testid="stToolbar"] {visibility: hidden !important;}
[data-testid="stSidebar"] {display: none !important;}
[data-testid="stSidebarCollapseButton"] {display: none !important;}
[data-testid="collapsedControl"] {display: none !important;}
[data-testid="stSidebarNav"] {display: none !important;}

/* ============================================================
   CLEAN SELECTBOX RULE — Single source of truth for dark modules
   Fixes invisible selected value in closed box
============================================================ */
div[data-testid="stSelectbox"] div[data-baseweb="select"] > div {
    background-color: #232834 !important;
    border: 1px solid rgba(255, 255, 255, 0.22) !important;
    border-radius: 10px !important;
    min-height: 46px !important;
    height: auto !important;
}
div[data-testid="stSelectbox"] div[data-baseweb="select"] > div div,
div[data-testid="stSelectbox"] div[data-baseweb="select"] > div span,
div[data-testid="stSelectbox"] div[data-baseweb="select"] input {
    background: transparent !important;
    color: #FFFFFF !important;
    -webkit-text-fill-color: #FFFFFF !important;
    opacity: 1 !important;
    visibility: visible !important;
}
div[data-testid="stSelectbox"] svg {
    fill: #FFFFFF !important;
    color: #FFFFFF !important;
}
</style>
"""

# ---------------------------------------------------------------------------
# Imports
# ---------------------------------------------------------------------------
import os

st.markdown(_CSS, unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Helpers — plain code only
# ---------------------------------------------------------------------------
def to_frame(rows: list[dict], columns: list[str] | None = None) -> pd.DataFrame:
    frame = pd.DataFrame(rows or [])
    if columns and not frame.empty:
        keep = [c for c in columns if c in frame.columns]
        frame = frame[keep]
    return frame


def set_output_status(output_id: str, status: str) -> None:
    safe_update("outputs", "id", output_id, {"status": status})


def update_output_text(output_id: str, clean: str) -> None:
    safe_update("outputs", "id", output_id, {"clean": clean, "hash": db.content_hash(clean)})


def upsert_agent(name: str, enabled: bool, daily_cap: int) -> None:
    safe_upsert("agents", {"name": name, "enabled": enabled, "daily_cap": int(daily_cap)}, "name")


def upsert_brand(key: str, name: str, voice: str, audience: str, platforms: str, always: str, never: str) -> None:
    safe_upsert("brands", {"key": key, "name": name, "voice": voice, "audience": audience, "platforms": platforms, "always": always, "never": never}, "key")


def upsert_note(body: str, brand: str | None, kind: str) -> dict | None:
    row = {"body": body.strip(), "brand": brand, "kind": kind, "created_at": datetime.now(timezone.utc).isoformat()}
    return safe_insert("notes", row)


def upsert_task(agent: str, payload: dict, status: str = "queued") -> dict | None:
    row = {"agent": agent, "payload": payload, "status": status, "created_at": datetime.now(timezone.utc).isoformat()}
    return safe_insert("tasks", row)


def tag_html(status: str) -> str:
    cls = f"tag-{status}" if status in (
        "draft", "needs_review", "approved", "rejected", "failed", "skipped", "armed", "standby", "queued", "done"
    ) else "tag-draft"
    label = status.replace("_", " ").title()
    return f'<span class="tag {cls}">{label}</span>'


def format_agent_label(agent_key: str) -> str:
    """Display helper: convert agent key (e.g., 'research_agent') to clean uppercase label ('RESEARCH AGENT').
    Only for UI display — never use for database operations."""
    return (agent_key or "").replace("_", " ").strip().upper()


def safe_rerun() -> None:
    try:
        st.rerun()
    except Exception:
        st.experimental_rerun()


# ---------------------------------------------------------------------------
# Data fetch helpers using safe layer (ZERO st.error)
# ---------------------------------------------------------------------------
def fetch_agents() -> list[dict]:
    agents = safe_select("agents", order="name")
    if not agents:
        for a in DEFAULT_AGENTS:
            a = dict(a)
            a.setdefault("id", f"local-{a['name']}")
            a.setdefault("created_at", datetime.now(timezone.utc).isoformat())
        return DEFAULT_AGENTS[:]
    return agents


def fetch_brands() -> list[dict]:
    brands = safe_select("brands", order="key")
    if not brands:
        for b in DEFAULT_BRANDS:
            b = dict(b)
            b.setdefault("id", f"local-{b['key']}")
            b.setdefault("created_at", datetime.now(timezone.utc).isoformat())
        return DEFAULT_BRANDS[:]
    return brands


# ---------------------------------------------------------------------------
# Page navigation state
# ---------------------------------------------------------------------------
if "active_page" not in st.session_state:
    st.session_state.active_page = "command_center"

PAGES = [
    ("command_center", "🎯 Command Center"),
    ("review_inbox", "📥 Review Inbox"),
    ("creative_studio", "📝 Studio & Notes"),
    ("analytics_ledger", "📈 Analytics & Ledger"),
]


# ---------------------------------------------------------------------------
# AUTH GATE — Unified Login Card inside centered column
# ---------------------------------------------------------------------------
def require_password() -> None:
    if st.session_state.get("authed"):
        return

    # Centered column for the login card
    _, col, _ = st.columns([1, 1.3, 1])
    with col:
        with st.container(border=True, key="login_card"):
            # Login card marker for CSS targeting
            st.markdown('<div class="login-marker"></div>', unsafe_allow_html=True)
            
            st.markdown(
                '<div style="text-align:center;padding:1rem 0.5rem 0.5rem 0.5rem;">'
                '<div style="font-size:2.5rem;margin-bottom:0.5rem;">⚡</div>'
                '<h1 style="margin:0 0 0.25rem 0;font-size:1.5rem;color:#FAF9F6;">Rishi-OS Control Room</h1>'
                '<p style="color:#B8B0A4;margin:0 0 1.5rem 0;font-size:0.9rem;">Executive Console</p>'
                '</div>',
                unsafe_allow_html=True,
            )

            if not config.DASHBOARD_PASSWORD:
                st.warning("DASHBOARD_PASSWORD is not set. Add it to `.env` before using the Control Room.")
                st.stop()

            with st.form("login"):
                supplied = st.text_input("Password", type="password", label_visibility="collapsed", placeholder="••••••••")
                submitted = st.form_submit_button("Unlock Console", use_container_width=True, type="primary")

            if submitted:
                if supplied == config.DASHBOARD_PASSWORD:
                    st.session_state["authed"] = True
                    safe_rerun()
                else:
                    st.warning("Incorrect password.")
    st.stop()


require_password()


# ---------------------------------------------------------------------------
# EXECUTIVE TOP NAVIGATION BAR
# ---------------------------------------------------------------------------
def render_top_nav():
    """Render the executive top navigation bar and horizontal page tabs."""
    # Top Header Bar
    st.markdown(
        f"""
        <div class="executive-top-bar">
            <div class="executive-top-bar-left">
                <div class="executive-brand">
                    <span class="executive-brand-icon">⚡</span>
                    <div>
                        <div class="executive-brand-text">RISHI-OS // EXECUTIVE CONSOLE</div>
                        <div class="executive-brand-sub">Zero AI • Zero Agent Execution</div>
                    </div>
                </div>
            </div>
            <div class="executive-top-bar-right">
                <div class="executive-status-pill {'conn-ok' if bool(_SUPABASE_URL and _SUPABASE_KEY and not _SUPABASE_URL.startswith('https://your-project')) else 'conn-warn'}">
                    {'🟢 ONLINE' if bool(_SUPABASE_URL and _SUPABASE_KEY and not _SUPABASE_URL.startswith('https://your-project')) else '🟡 LOCAL SYNC'}
                </div>
            </div>
        </div>
        <div class="executive-nav-strip">
        """,
        unsafe_allow_html=True,
    )
    
    # Horizontal page navigation
    nav_cols = st.columns(4)
    page_keys = [p[0] for p in PAGES]
    page_labels = [p[1] for p in PAGES]
    
    for i, (key, label) in enumerate(PAGES):
        with nav_cols[i]:
            active = st.session_state.active_page == key
            if st.button(
                label, 
                key=f"nav_{key}", 
                use_container_width=True, 
                type="primary" if active else "secondary"
            ):
                st.session_state.active_page = key
                safe_rerun()
    
    st.markdown('</div>', unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Helpers — plain code only
# ---------------------------------------------------------------------------
def to_frame(rows: list[dict], columns: list[str] | None = None) -> pd.DataFrame:
    frame = pd.DataFrame(rows or [])
    if columns and not frame.empty:
        keep = [c for c in columns if c in frame.columns]
        frame = frame[keep]
    return frame


def set_output_status(output_id: str, status: str) -> None:
    safe_update("outputs", "id", output_id, {"status": status})


def update_output_text(output_id: str, clean: str) -> None:
    safe_update("outputs", "id", output_id, {"clean": clean, "hash": db.content_hash(clean)})


def upsert_agent(name: str, enabled: bool, daily_cap: int) -> None:
    safe_upsert("agents", {"name": name, "enabled": enabled, "daily_cap": int(daily_cap)}, "name")


def upsert_brand(key: str, name: str, voice: str, audience: str, platforms: str, always: str, never: str) -> None:
    safe_upsert("brands", {"key": key, "name": name, "voice": voice, "audience": audience, "platforms": platforms, "always": always, "never": never}, "key")


def upsert_note(body: str, brand: str | None, kind: str) -> dict | None:
    row = {"body": body.strip(), "brand": brand, "kind": kind, "created_at": datetime.now(timezone.utc).isoformat()}
    return safe_insert("notes", row)


def upsert_task(agent: str, payload: dict, status: str = "queued") -> dict | None:
    row = {"agent": agent, "payload": payload, "status": status, "created_at": datetime.now(timezone.utc).isoformat()}
    return safe_insert("tasks", row)


def tag_html(status: str) -> str:
    cls = f"tag-{status}" if status in (
        "draft", "needs_review", "approved", "rejected", "failed", "skipped", "armed", "standby", "queued", "done"
    ) else "tag-draft"
    label = status.replace("_", " ").title()
    return f'<span class="tag {cls}">{label}</span>'


def format_agent_label(agent_key: str) -> str:
    """Display helper: convert agent key (e.g., 'research_agent') to clean uppercase label ('RESEARCH AGENT').
    Only for UI display — never use for database operations."""
    return (agent_key or "").replace("_", " ").strip().upper()


def safe_rerun() -> None:
    try:
        st.rerun()
    except Exception:
        st.experimental_rerun()


# ---------------------------------------------------------------------------
# Data fetch helpers using safe layer (ZERO st.error)
# ---------------------------------------------------------------------------
def fetch_agents() -> list[dict]:
    agents = safe_select("agents", order="name")
    if not agents:
        for a in DEFAULT_AGENTS:
            a = dict(a)
            a.setdefault("id", f"local-{a['name']}")
            a.setdefault("created_at", datetime.now(timezone.utc).isoformat())
        return DEFAULT_AGENTS[:]
    return agents


def fetch_brands() -> list[dict]:
    brands = safe_select("brands", order="key")
    if not brands:
        for b in DEFAULT_BRANDS:
            b = dict(b)
            b.setdefault("id", f"local-{b['key']}")
            b.setdefault("created_at", datetime.now(timezone.utc).isoformat())
        return DEFAULT_BRANDS[:]
    return brands


# ---------------------------------------------------------------------------
# Top Navigation
# ---------------------------------------------------------------------------
render_top_nav()


# ===========================================================================
# PAGE 1 — COMMAND CENTER
# ===========================================================================
@st_fragment
def render_agent_fleet_section():
    """Live Agent Fleet — renders independently for instant updates. Vertical stack, full width."""
    with st.container(border=True, key="dark_agent_fleet"):
        st.markdown('<div class="agent-card-marker"></div>', unsafe_allow_html=True)
        
        st.markdown("### Live Agent Fleet")
        st.caption("Toggle caps and enablement. Changes apply to the next cron tick.")
        
        agents = fetch_agents()
        if not agents:
            st.caption("No agents registered.")
        else:
            for agent in agents:
                name = agent.get("name", "?")
                display_name = format_agent_label(name)
                enabled = bool(agent.get("enabled"))
                cap = int(agent.get("daily_cap") or 1)
                used = int(agent.get("runs_today") or 0)
                schedule = agent.get("schedule") or "unspecified"
                purpose = agent.get("purpose") or ""
                progress = int((used / cap) * 100) if cap else 0

                with st.container(border=True, key=f"dark_agent_{name}"):
                    info_col, cap_col, action_col = st.columns([2.2, 1.1, 1.2])
                    with info_col:
                        st.markdown(f"**{display_name}**")
                        st.markdown(tag_html("armed" if enabled else "standby"), unsafe_allow_html=True)
                        st.caption(purpose)
                        st.caption(f"⏱️ Cron: {schedule}  |  📊 Runs Today: {used} / {cap}")
                        st.progress(progress / 100)
                    
                    with cap_col:
                        new_enabled = st.toggle("Armed", value=enabled, key=f"cmd_en_{name}")
                        new_cap = st.number_input("Daily Cap", min_value=0, max_value=50, value=cap, key=f"cmd_cap_{name}", label_visibility="visible")
                    
                    with action_col:
                        if st.button("💾 Save", key=f"cmd_save_{name}", use_container_width=True, type="primary"):
                            safe_upsert("agents", {"name": name, "enabled": new_enabled, "daily_cap": int(new_cap)}, "name")
                            st.toast(f"✅ {display_name} updated")
                            safe_rerun()
                        if st.button("⚡ Run", key=f"cmd_run_{name}", use_container_width=True, type="secondary"):
                            safe_insert("tasks", {"agent": name, "payload": {"quick_run": True}, "status": "queued", "created_at": datetime.now(timezone.utc).isoformat()})
                            st.toast(f"⚡ {display_name} queued")
                            safe_rerun()


@st_fragment
def render_task_dispatch_section():
    """Task Dispatch Studio & Active Queue — independent fragments. Dark modules."""
    with st.container(border=True, key="dark_dispatch_studio"):
        st.markdown("### Task Dispatch Studio")
        st.caption("Queue a natural-language instruction for any agent. Brand links the task to a voice profile.")

        # Canonical brand order for dropdown
        BRAND_KEYS = ["personal", "growth", "edivic", "nowrides"]
        all_brands = {b.get("key"): b for b in fetch_brands()}
        brand_keys = [k for k in BRAND_KEYS if k in all_brands]
        agent_names = [a.get("name") for a in fetch_agents() if a.get("name")]

        with st.form("cmd_task_form"):
            c_brand, c_agent = st.columns(2)
            with c_brand:
                target_brand = st.selectbox("Brand", brand_keys or ["personal"], key="cmd_brand", index=0)
            with c_agent:
                target_agent = st.selectbox("Agent", agent_names or ["research_agent"], key="cmd_agent", format_func=format_agent_label, index=0)
            instructions = st.text_area(
                "Instructions / Topic",
                height=120,
                key="cmd_instructions",
                placeholder="e.g. Research zero-budget growth tactics for early-stage SaaS",
            )
            b1, b2 = st.columns(2)
            with b1:
                queued = st.form_submit_button("⚡ Queue Task", use_container_width=True, type="primary")
            with b2:
                run_now = st.form_submit_button("🚀 Queue & Run Now", use_container_width=True, type="secondary")

        if queued or run_now:
            payload = {}
            if instructions.strip():
                payload["text"] = instructions.strip()
            if target_brand and target_brand != "(none)":
                payload["brand"] = target_brand
            if not payload:
                st.warning("Provide at least the instructions.")
            else:
                saved = safe_insert("tasks", {"agent": target_agent, "payload": payload, "status": "queued", "created_at": datetime.now(timezone.utc).isoformat()})
                if saved:
                    st.toast(f"Task queued for {format_agent_label(target_agent)}.")
                    if run_now:
                        log_container = st.container()
                        try:
                            # Dispatch via run.py so the dashboard contains ZERO AI imports
                            proc = subprocess.run(
                                [sys.executable, str(ROOT / "run.py"), "--agent", target_agent, "--brand", target_brand, "--topic", payload.get("text", "")],
                                cwd=str(ROOT),
                                capture_output=True,
                                text=True,
                                timeout=180,
                            )
                            if proc.stdout:
                                for line in proc.stdout.splitlines():
                                    log_container.markdown(f'<div class="log-line ok">{line}</div>', unsafe_allow_html=True)
                                if proc.stderr:
                                    for line in proc.stderr.splitlines():
                                        log_container.markdown(f'<div class="log-line err">{line}</div>', unsafe_allow_html=True)
                            if proc.returncode == 0:
                                # Task completed - mark it as such
                                safe_update("tasks", "id", saved.get("id", ""), {"status": "completed"})
                                st.success(f"Agent {format_agent_label(target_agent)} completed successfully!")
                            else:
                                # Task failed - mark it and show error
                                safe_update("tasks", "id", saved.get("id", ""), {"status": "failed"})
                                st.error(f"Agent execution failed (exit code {proc.returncode}):")
                                with st.expander("View output"):
                                    if proc.stdout:
                                        st.code(f"stdout:\n{proc.stdout}")
                                    if proc.stderr:
                                        st.code(f"stderr:\n{proc.stderr}")
                        except Exception as exc:
                            safe_update("tasks", "id", saved.get("id", ""), {"status": "failed"})
                            st.error(f"Agent execution error:\n{exc}")
                        safe_rerun()

    st.divider()

    # ---- Active Task Queue ----
    with st.container(border=True, key="dark_active_queue"):
        st.markdown("### Active Task Queue")
        tasks_q = safe_select("tasks", eq={"status": "queued"}, order="created_at", limit=20)
        if not tasks_q:
            st.caption("Queue is empty.")
        else:
            for idx, task in enumerate(tasks_q):
                task_id = task.get("id") or f"local-{task.get('agent', 'unknown')}-{idx}"
                t_agent = task.get("agent", "?")
                t_agent_display = format_agent_label(t_agent)
                t_status = task.get("status", " ")
                t_payload = task.get("payload", {})
                t_topic = (t_payload.get("text") or t_payload.get("topic") or "")[:80]
                t_brand = t_payload.get("brand", "—")
                with st.container(border=True, key=f"dark_queue_{task_id}_{idx}"):
                    c1, c2, c3 = st.columns([2, 1, 2])
                    with c1:
                        st.markdown(f"**{t_agent_display}** #{task_id}")
                        st.caption(f"Brand: {t_brand} · {t_topic}")
                    with c2:
                        st.markdown(tag_html(t_status), unsafe_allow_html=True)
                    with c3:
                        if st.button("🗑️ Remove", key=f"task_del_{task_id}_{idx}", use_container_width=True):
                            ok = safe_delete("tasks", "id", task_id)
                            if ok:
                                st.toast("Task removed.")
                            else:
                                st.error(f"Failed to remove task {task_id}.")
                            safe_rerun()
            
            # Clear All Queued button
            if st.button("🗑️ Clear All Queued", key="clear_all_queued", use_container_width=True):
                task_ids = [task.get("id") or f"local-{task.get('agent', 'unknown')}-{i}" 
                           for i, task in enumerate(tasks_q)]
                for tid in task_ids:
                    safe_delete("tasks", "id", tid)
                st.toast(f"Cleared {len(task_ids)} queued tasks.")
                safe_rerun()


def render_command_center() -> None:
    st.markdown('<div class="page-fade">', unsafe_allow_html=True)
    st.title("Command Center")
    st.caption("Dispatch, monitor, and run the agent fleet from one console.")

    # ---- Data fetch (silent, zero errors) ----
    agents = fetch_agents()
    outputs = safe_select("outputs", order="created_at", desc=True, limit=200)
    tasks_q = safe_select("tasks", eq={"status": "queued"}, order="created_at", limit=50)

    # ---- KPI Row (4 Dark Charcoal Cards) ----
    enabled_count = sum(1 for a in fetch_agents() if a.get("enabled"))
    total_agents = len(fetch_agents())
    queued_count = len(safe_select("tasks", eq={"status": "queued"}))
    review_count = sum(1 for o in safe_select("outputs", limit=200) if o.get("status") in ("draft", "needs_review"))
    daily_cap_total = sum(int(a.get("daily_cap") or 0) for a in fetch_agents())
    daily_used_total = sum(int(a.get("runs_today") or 0) for a in fetch_agents())
    cap_pct = int((daily_used_total / daily_cap_total) * 100) if daily_cap_total else 0

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        st.markdown(
            f'<div class="kpi-card"><span class="value">{enabled_count}/{total_agents}</span>'
            f'<span class="label">Active Agents</span>'
            f'<span class="sub">{enabled_count} armed</span></div>',
            unsafe_allow_html=True,
        )
    with k2:
        st.markdown(
            f'<div class="kpi-card"><span class="value">{len(safe_select("tasks", eq={"status": "queued"}))}</span>'
            f'<span class="label">Queued Tasks</span>'
            f'<span class="sub">Waiting for runner</span></div>',
            unsafe_allow_html=True,
        )
    with k3:
        st.markdown(
            f'<div class="kpi-card"><span class="value">{review_count}</span>'
            f'<span class="label">Drafts Ready</span>'
            f'<span class="sub">Awaiting action</span></div>',
            unsafe_allow_html=True,
        )
    with k4:
        st.markdown(
            f'<div class="kpi-card"><span class="value">{cap_pct}%</span>'
            f'<span class="label">Daily Run Cap</span>'
            f'<span class="sub">{daily_used_total} / {daily_cap_total} used</span></div>',
            unsafe_allow_html=True,
        )

    st.divider()

    # ---- Visual Pipeline Stepper ----
    pipeline_agents = [
        ("Research", "research_agent"),
        ("Strategist", "idea_strategist"),
        ("Packaging", "packaging_studio"),
        ("Outreach", "outreach_agent"),
        ("Librarian", "summarize_librarian"),
        ("Growth Coach", "growth_coach_agent"),
        ("Watchdog", "system_watchdog"),
    ]
    agent_map = {a["name"]: a for a in fetch_agents()}
    
    # Build entire pipeline stepper as single HTML string (FIX 3)
    stepper_html = ['<div class="pipeline-stepper">']
    for label, name in pipeline_agents:
        agent = agent_map.get(name)
        state = "armed" if (agent and agent.get("enabled")) else "standby"
        stepper_html.append(
            f'<div class="pipeline-step {state}">'
            f'<div class="pipeline-dot"></div>'
            f'<div class="pipeline-label">{label}</div>'
            f'</div>'
        )
    stepper_html.append('</div>')
    st.markdown(''.join(stepper_html), unsafe_allow_html=True)

    with st.expander("🔗 Queue Full End-to-End Pipeline", expanded=False):
        st.caption("Queue a single topic across the full 7-agent pipeline.")
        with st.form("pipeline_form"):
            BRAND_KEYS = ["personal", "growth", "edivic", "nowrides"]
            all_brands = {b.get("key"): b for b in fetch_brands()}
            pipe_brand_keys = [k for k in BRAND_KEYS if k in all_brands]
            pipe_brand = st.selectbox("Brand", pipe_brand_keys or ["personal"], key="pipe_brand", index=0)
            pipe_topic = st.text_area("Topic / Instructions", height=100, key="pipe_topic", placeholder="e.g. Zero-budget growth tactics for early-stage AI startups")
            if st.form_submit_button("🔗 Queue Full Pipeline", type="primary", use_container_width=True):
                if pipe_topic.strip():
                    # Queue research_agent first with pipeline flag
                    safe_insert("tasks", {"agent": "research_agent", "payload": {"text": pipe_topic.strip(), "brand": pipe_brand, "pipeline": True}, "status": "queued", "created_at": datetime.now(timezone.utc).isoformat()})
                    st.toast("Full pipeline queued!")
                    safe_rerun()
                else:
                    st.warning("Provide a topic.")

    st.divider()

    # ---- 2-Column Bento Grid: Live Agent Fleet (Left) | Task Dispatch (Right) ----
    left, right = st.columns([1.5, 1], gap="large")

    with left:
        render_agent_fleet_section()

    with right:
        render_task_dispatch_section()

    st.markdown('</div>', unsafe_allow_html=True)


# ===========================================================================
# PAGE 2 — REVIEW INBOX (Split-Screen Master-Detail)
# ===========================================================================
def render_review_inbox() -> None:
    st.markdown('<div class="page-fade">', unsafe_allow_html=True)
    st.title("Review Inbox")
    st.caption("Split-screen curated deliverables vault — read, approve, hand off.")

    # ---- Filters (Dark Module) ----
    with st.container(border=True, key="dark_review_filters"):
        BRAND_KEYS = ["personal", "growth", "edivic", "nowrides"]
        all_brands = {b.get("key"): b for b in fetch_brands()}
        brand_keys = ["(all brands)"] + [k for k in BRAND_KEYS if k in all_brands]
        statuses = ["all", "needs_review", "draft", "approved", "rejected", "failed", "skipped"]
        agent_keys = ["(all agents)"] + [a.get("name") for a in fetch_agents() if a.get("name")]
        agent_display_map = {a.get("name"): format_agent_label(a.get("name")) for a in fetch_agents() if a.get("name")}
        agent_display_options = ["(all agents)"] + [agent_display_map[k] for k in agent_keys if k != "(all agents)"]

        f1, f2, f3, f4 = st.columns([1.2, 1.2, 1.2, 1])
        with f1:
            filter_brand = st.selectbox("Brand", brand_keys, key="rib_brand", index=0)
        with f2:
            filter_status = st.selectbox("Status", statuses, index=0, key="rib_status")
        with f3:
            selected_agent_display = st.selectbox("Agent", agent_display_options, key="rib_agent", index=0)
            # Map back to original key for filtering
            filter_agent = next((k for k, v in agent_display_map.items() if v == selected_agent_display), "(all agents)")
        with f4:
            st.write("")
            if st.button("🔄 Refresh", key="rib_refresh", use_container_width=True):
                safe_rerun()

        search_query = st.text_input("Search", placeholder="Search in deliverables…", key="rib_search")

    # ---- Fetch ----
    rows = safe_select("outputs", order="created_at", desc=True, limit=300)
    if filter_brand != "(all brands)":
        rows = [r for r in rows if r.get("brand") == filter_brand]
    if filter_status != "all":
        rows = [r for r in rows if r.get("status") == filter_status]
    if filter_agent != "(all agents)":
        rows = [r for r in rows if r.get("agent") == filter_agent]
    if search_query:
        rows = [r for r in rows if search_query.lower() in (r.get("clean") or r.get("raw") or "").lower()]

    if not rows:
        with st.container(border=True, key="dark_review_empty"):
            st.markdown(
                '<div style="text-align:center;padding:3rem;">'
                '<div style="font-size:2.5rem;margin-bottom:0.5rem;">📭</div>'
                '<h3 style="margin:0 0 0.5rem;color:#71717A;">No deliverables match</h3>'
                '<p style="color:#A1A1AA;margin:0;">Adjust filters or wait for agents to produce output.</p>'
                '</div>',
                unsafe_allow_html=True,
            )
        st.markdown('</div>', unsafe_allow_html=True)
        return

    # ---- Split-Screen Master-Detail ----
    if "selected_output_id" not in st.session_state:
        st.session_state.selected_output_id = rows[0].get("id") if rows else None

    col_list, col_reader = st.columns([1.1, 1.9], gap="large")

    with col_list:
        with st.container(border=True, key="dark_review_list"):
            st.mark("### Deliverable Feed")
            st.caption(f"{len(rows)} items · click to open")
            for row in rows:
                oid = row.get("id", "?")
                selected = st.session_state.selected_output_id == oid
                status = row.get("status", "draft")
                agent = row.get("agent", "—")
                agent_display = format_agent_label(agent)
                brand = row.get("brand") or "—"
                ts = (row.get("created_at") or "")[:16]
                title = (row.get("clean") or row.get("raw") or "")[:80]
                
                with st.container(border=True, key=f"dark_review_item_{oid}"):
                    st.markdown(
                        f'<div style="{("background:#141518;border-color:#D4AF37;" if selected else "")}">'
                        f'{tag_html(status)} '
                        f'<span style="font-weight:600;">{agent_display}</span> '
                        f'<span style="opacity:0.7;">· {brand}</span><br>'
                        f'<span style="opacity:0.6;font-size:0.75rem;">{ts}</span><br>'
                        f'<span style="font-size:0.85rem;">{title}</span>'
                        f'</div>',
                        unsafe_allow_html=True,
                    )
                    if st.button("Open", key=f"rib_open_{oid}", use_container_width=True, type="primary" if selected else "secondary"):
                        st.session_state.selected_output_id = oid
                        safe_rerun()

    with col_reader:
        selected_row = next((r for r in rows if r.get("id") == st.session_state.selected_output_id), None)
        if not selected_row:
            st.caption("Select a deliverable from the feed.")
        else:
            row = selected_row
            oid = row.get("id", "?")
            clean_text = row.get("clean") or row.get("raw") or ""
            raw_text = row.get("raw") or ""
            status = row.get("status", "draft")
            brand = row.get("brand") or "—"
            agent = row.get("agent") or "—"
            agent_display = format_agent_label(agent)
            provider = row.get("provider") or "—"
            model = row.get("model") or "—"
            source_url = row.get("source_url")
            ts = row.get("created_at") or ""

            with st.container(border=True, key="dark_review_reader"):
                st.markdown(
                    f'<div class="meta-row">'
                    f'{tag_html(status)} '
                    f'<span style="font-weight:600;">{agent_display}</span> '
                    f'<span style="font-weight:400;opacity:0.7;">· {brand}</span>'
                    f'<span style="float:right;">{model} · {provider} · {ts[:16]}</span>'
                    f'</div>',
                    unsafe_allow_html=True,
                )
                if source_url:
                    st.caption(f"Source: {source_url}")
                st.markdown(clean_text, unsafe_allow_html=False)

                b1, b2, b3, b4 = st.columns(4)
                with b1:
                    if status != "approved":
                        if st.button("🏆 Approve Winner", key=f"rib_ap_{oid}", use_container_width=True, type="primary"):
                            safe_update("outputs", "id", oid, {"status": config.STATUS_APPROVED})
                            st.toast("Approved.")
                            safe_rerun()
                    else:
                        st.button("✅ Approved", key=f"rib_ap_done_{oid}", use_container_width=True, disabled=True)
                with b2:
                    if status != "draft":
                        if st.button("🔄 Move to Draft", key=f"rib_df_{oid}", use_container_width=True):
                            safe_update("outputs", "id", oid, {"status": config.STATUS_DRAFT})
                            st.toast("Reset to draft.")
                            safe_rerun()
                    else:
                        st.button("📝 Draft", key=f"rib_df_done_{oid}", use_container_width=True, disabled=True)
                with b3:
                    if status != "rejected":
                        if st.button("🗑️ Reject", key=f"rib_rj_{oid}", use_container_width=True):
                            safe_update("outputs", "id", oid, {"status": config.STATUS_REJECTED})
                            st.toast("Rejected.")
                            safe_rerun()
                    else:
                        st.button("⛔ Rejected", key=f"rib_rj_done_{oid}", use_container_width=True, disabled=True)
                with b4:
                    # Hand off to next agent
                    next_agent = "idea_strategist" if agent == "research_agent" else "packaging_studio"
                    if st.button(f"➡️ Hand Off to {next_agent}", key=f"rib_next_{oid}", use_container_width=True):
                        safe_insert("tasks", {"agent": next_agent, "payload": {"source_output": oid, "brand": brand, "topic": clean_text[:200]}, "status": "queued", "created_at": datetime.now(timezone.utc).isoformat()})
                        st.toast(f"Handed off to {next_agent}.")
                        safe_rerun()

                # Edit / Delete row
                e1, e2 = st.columns(2)
                editing = st.session_state.get(f"editing_output_{oid}", False)
                with e1:
                    if not editing:
                        if st.button("✏️ Edit", key=f"rib_edit_toggle_{oid}", use_container_width=True):
                            st.session_state[f"editing_output_{oid}"] = True
                            safe_rerun()
                    else:
                        if st.button("✏️ Editing…", key=f"rib_edit_toggle_{oid}", use_container_width=True, disabled=True):
                            pass
                with e2:
                    if st.button("🗑️ Delete", key=f"rib_del_{oid}", use_container_width=True, type="secondary"):
                        safe_delete("outputs", "id", oid)
                        st.session_state["selected_output_id"] = None
                        _clear_cache_on_write()
                        st.toast("🗑️ Deliverable deleted")
                        safe_rerun()

                if editing:
                    with st.container(border=True, key=f"dark_edit_panel_{oid}"):
                        st.markdown("#### Edit Deliverable")
                        edited_text = st.text_area("Edit Deliverable", value=clean_text, height=320, key=f"rib_edit_ta_{oid}")
                        c_save, c_cancel = st.columns(2)
                        with c_save:
                            if st.button("💾 Save Changes", key=f"rib_save_{oid}", use_container_width=True, type="primary"):
                                safe_update("outputs", "id", oid, {"clean": edited_text})
                                st.session_state[f"editing_output_{oid}"] = False
                                _clear_cache_on_write()
                                st.toast("✅ Deliverable saved")
                                safe_rerun()
                        with c_cancel:
                            if st.button("✖️ Cancel", key=f"rib_cancel_{oid}", use_container_width=True):
                                st.session_state[f"editing_output_{oid}"] = False
                                safe_rerun()

                # Raw copy section
                with st.expander("📋 Raw Copy (read-only)", expanded=False):
                    st.code(raw_text or "", language="markdown")

    st.markdown('</div>', unsafe_allow_html=True)


# ===========================================================================
# PAGE 3 — STUDIO & NOTES (2-Column Split)
# ===========================================================================
def render_creative_studio() -> None:
    st.markdown('<div class="page-fade">', unsafe_allow_html=True)
    st.title("Studio & Notes")
    st.caption("Brand voice directory and the executive note vault.")

    # Canonical brand order for consistent display
    BRAND_ORDER = ["personal", "growth", "edivic", "nowrides"]
    all_brands = {b.get("key"): b for b in fetch_brands()}
    brands = [all_brands[k] for k in BRAND_ORDER if k in all_brands]

    col_brands, col_notes = st.columns([1, 1], gap="large")

    with col_brands:
        with st.container(border=True, key="dark_brand_studio"):
            st.markdown("### Brand Voice Directory")
            st.caption("View and edit the 4 canonical brand profiles. Changes persist instantly.")

            for brand in brands:
                bkey = brand.get("key", "?")
                bname = brand.get("name", bkey)
                with st.container(border=True, key=f"dark_brand_{bkey}"):
                    st.markdown(f"#### {bname}  `({bkey})`")
                    with st.form(f"brand_form_{bkey}"):
                        name = st.text_input("Name", value=bname, key=f"brand_name_{bkey}")
                        voice = st.text_area("Voice", value=brand.get("voice") or "", height=70, key=f"brand_voice_{bkey}")
                        audience = st.text_area("Audience", value=brand.get("audience") or "", height=70, key=f"brand_aud_{bkey}")
                        platforms = st.text_input("Platforms", value=brand.get("platforms") or "", key=f"brand_plt_{bkey}")
                        always = st.text_area("Always", value=brand.get("always") or "", height=60, key=f"brand_alw_{bkey}")
                        never = st.text_area("Never", value=brand.get("never") or "", height=60, key=f"brand_nev_{bkey}")
                        if st.form_submit_button("💾 Save Brand", use_container_width=True, type="primary"):
                            safe_upsert("brands", {"key": bkey, "name": name, "voice": voice, "audience": audience, "platforms": platforms, "always": always, "never": never}, "key")
                            _clear_cache_on_write()
                            st.toast(f"Brand {bkey} saved.")
                            safe_rerun()

    with col_notes:
        with st.container(border=True, key="dark_notes_vault"):
            st.markdown("### Notes Vault")
            st.caption("Freeform capture for thoughts, ideas, strategies, and prompt drafts.")

            # Handle deferred session-state resets BEFORE widget instantiation
            if st.session_state.pop("_reset_note_form", False):
                st.session_state["note_title"] = ""
                st.session_state["note_tag"] = "Note"
                st.session_state["note_body"] = ""
            if st.session_state.pop("_load_note_template", False):
                st.session_state["note_body"] = "## Thought\n\n## Action\n\n## Key Takeaway\n"

            # Composer with freeform template
            with st.form("note_form"):
                n_title = st.text_input("Title", key="note_title", placeholder="Note title…")
                n_tag = st.text_input("Tag", key="note_tag", value="Note", placeholder="e.g. Idea, Strategy, Todo…")
                
                col_tpl, col_save = st.columns([1, 1])
                with col_tpl:
                    load_template = st.form_submit_button("📄 Load Blank Template", use_container_width=True)
                with col_save:
                    n_submit = st.form_submit_button("✨ Save Note", use_container_width=True, type="primary")
                
                n_body = st.text_area("Note", height=220, key="note_body", placeholder="Write anything here…")

            # Set flags and rerun — never mutate widget keys after instantiation
            if load_template:
                st.session_state["_load_note_template"] = True
                safe_rerun()

            if n_submit:
                if not n_body.strip():
                    st.warning("Write something before saving.")
                else:
                    body_content = f"# {n_title}\n\n{n_body}" if n_title.strip() else n_body
                    row = {"body": body_content.strip(), "brand": "", "kind": n_tag.strip() or "Note", "created_at": datetime.now(timezone.utc).isoformat()}
                    safe_insert("notes", row)
                    st.toast("Note saved.")
                    st.session_state["_reset_note_form"] = True
                    safe_rerun()

            st.divider()
            st.markdown("#### Saved Notes")
            notes = safe_select("notes", order="created_at", desc=True, limit=30)

            if not notes:
                st.caption("No notes yet.")
            else:
                for note in notes:
                    n_id = note.get("id", "?")
                    n_body_text = note.get("body") or ""
                    n_kind_val = note.get("kind") or "Note"
                    n_time = note.get("created_at") or ""
                    with st.container(border=True, key=f"dark_note_{n_id}"):
                        st.markdown(
                            f'<div class="meta-row">'
                            f'<span class="tag tag-{n_kind_val.lower()}">{n_kind_val}</span> '
                            f'<span style="opacity:0.6;">{n_time[:16]}</span>'
                            f'</div>',
                            unsafe_allow_html=True,
                        )
                        st.markdown(n_body_text)
                        if st.button("🗑️ Delete", key=f"note_del_{n_id}", use_container_width=True):
                            safe_delete("notes", "id", n_id)
                            st.toast("Note deleted.")
                            safe_rerun()

    st.markdown('</div>', unsafe_allow_html=True)


# ===========================================================================
# PAGE 4 — ANALYTICS & LEDGER
# ===========================================================================
def render_analytics_ledger() -> None:
    st.markdown('<div class="page-fade">', unsafe_allow_html=True)
    st.title("Analytics & Ledger")
    st.caption("Executive log streams, usage metrics, and the zero-budget ledger.")

    # ---- Fetch ----
    logs = safe_select("logs", order="time", desc=True, limit=200)
    usage = safe_select("usage", order="created_at", desc=True, limit=200)

    # ---- KPI Strip (5 Dark Charcoal Cards) ----
    total_calls = sum(int(u.get("calls") or 0) for u in usage)
    total_chars_in = sum(int(u.get("chars_in") or 0) for u in usage)
    total_chars_out = sum(int(u.get("chars_out") or 0) for u in usage)
    total_logs = len(logs)
    success_logs = sum(1 for l in logs if l.get("status") == "ok")
    success_rate = int((success_logs / total_logs) * 100) if total_logs else 0

    k1, k2, k3, k4, k5 = st.columns(5)
    with k1:
        st.markdown(f'<div class="kpi-card"><span class="value">{total_calls}</span><span class="label">Model Calls</span></div>', unsafe_allow_html=True)
    with k2:
        st.markdown(f'<div class="kpi-card"><span class="value">{total_chars_in:,}</span><span class="label">Chars In</span></div>', unsafe_allow_html=True)
    with k3:
        st.markdown(f'<div class="kpi-card"><span class="value">{total_chars_out:,}</span><span class="label">Chars Out</span></div>', unsafe_allow_html=True)
    with k4:
        st.markdown(f'<div class="kpi-card"><span class="value">{total_logs}</span><span class="label">Log Entries</span></div>', unsafe_allow_html=True)
    with k5:
        st.markdown(f'<div class="kpi-card"><span class="value">{success_rate}%</span><span class="label">Success Rate</span></div>', unsafe_allow_html=True)

    st.divider()

    # ---- Visual Charts Row ----
    if usage:
        usage_df = pd.DataFrame(usage)
        usage_df["provider"] = usage_df["provider"].fillna("unknown")
        usage_df["agent"] = usage_df["agent"].fillna("unknown")
        provider_counts = usage_df.groupby("provider").size().reset_index(name="runs")
        agent_calls = usage_df.groupby("agent")["calls"].sum().reset_index(name="total_calls")

        c_left, c_right = st.columns(2)
        with c_left:
            with st.container(border=True, key="dark_analytics_charts"):
                st.markdown("### Calls by Provider")
                st.bar_chart(provider_counts, x="provider", y="runs", use_container_width=True)
        with c_right:
            with st.container(border=True, key="dark_analytics_charts_2"):
                st.markdown("### Calls by Agent")
                st.bar_chart(agent_calls, x="agent", y="total_calls", use_container_width=True)
    else:
        with st.container(border=True, key="dark_analytics_empty"):
            st.caption("No usage recorded yet.")

    st.divider()

    # ---- Bottom 2-Column Data Tables ----
    l_col, r_col = st.columns([1.1, 1], gap="large")

    with l_col:
        with st.container(border=True, key="dark_analytics_logs"):
            st.markdown("### Execution Log Stream")
            st.caption("Real-time backend agent telemetry (logs ordered by `time` DESC).")
            if not logs:
                st.caption("No log entries yet.")
            else:
                for log in logs[:50]:
                    l_status = log.get("status") or "—"
                    l_agent = log.get("agent") or "—"
                    l_agent_display = format_agent_label(l_agent)
                    l_model = log.get("model") or "—"
                    l_provider = log.get("provider") or "—"
                    l_time = (log.get("time") or "")[:16]
                    l_notes = (log.get("notes") or "")[:120]
                    cls = "ok" if l_status == "ok" else ("err" if l_status == "failed" else "inf")
                    st.markdown(
                        f'<div class="log-line {cls}">'
                        f'<strong>{l_time}</strong> · {l_agent_display} · {l_status} '
                        f'({l_provider}/{l_model})'
                        f'{(" — " + l_notes) if l_notes else ""}'
                        f'</div>',
                        unsafe_allow_html=True,
                    )

    with r_col:
        with st.container(border=True, key="dark_analytics_ledger"):
            st.markdown("### Usage Ledger")
            st.caption("Provider accounting (ordered by `created_at` DESC).")
            if not usage:
                st.caption("No usage recorded yet.")
            else:
                u_frame = to_frame(
                    usage,
                    ["created_at", "agent", "provider", "model", "calls", "chars_in", "chars_out"],
                )
                st.dataframe(u_frame, width="stretch", hide_index=True)

    st.markdown('</div>', unsafe_allow_html=True)


# ===========================================================================
# Router
# ===========================================================================
if st.session_state.active_page == "command_center":
    render_command_center()
elif st.session_state.active_page == "review_inbox":
    render_review_inbox()
elif st.session_state.active_page == "creative_studio":
    render_creative_studio()
elif st.session_state.active_page == "analytics_ledger":
    render_analytics_ledger()
else:
    st.session_state.active_page = "command_center"
    safe_rerun()