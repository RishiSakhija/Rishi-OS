"""Rishi-OS v2 Supabase data-access layer — thin, cached, retry-aware."""

import hashlib
import time
from typing import Any, Dict, List, Optional

from core.config import settings

# ── Supabase client (cached singleton) ──────────────────────────────────────

_client: Any = None


def get_client():
    """Return a cached Supabase client instance."""
    global _client
    if _client is None:
        from supabase import create_client
        _client = create_client(settings.supabase_url, settings.supabase_key)
    return _client


# ── Retry helper ────────────────────────────────────────────────────────────

def _retry(fn, *, attempts: int = 2, backoff: float = 1.0):
    """Run fn() with up to `attempts` retries, 1s linear backoff."""
    last_err: Optional[Exception] = None
    for i in range(attempts):
        try:
            return fn()
        except Exception as e:  # noqa: bare-except - supabase raises various
            last_err = e
            time.sleep(backoff * (i + 1))
    raise last_err


# ── SHA-256 deduplication helper ────────────────────────────────────────────

def content_hash(text: str) -> str:
    """Return SHA-256 hex digest of text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ── CRUD functions ──────────────────────────────────────────────────────────

def health_check() -> dict:
    """Run a lightweight Supabase query; return ok + agents_count."""
    sb = get_client()
    try:
        r = _retry(lambda: sb.table("agents").select("*", count="exact").limit(1).execute())
        count = r.count if r.count is not None else 0
        return {"ok": True, "agents_count": count, "error": None}
    except Exception as e:
        return {"ok": False, "agents_count": 0, "error": str(e)}


def list_brands() -> list[dict]:
    """Return all brand rows."""
    sb = get_client()
    _r = _retry(lambda: sb.table("brands").select("*").execute())
    return _r.data if _r.data else []


def list_agents() -> list[dict]:
    """Return all agent rows."""
    sb = get_client()
    _r = _retry(lambda: sb.table("agents").select("*").execute())
    return _r.data if _r.data else []


def list_tasks(status: Optional[str] = None, limit: int = 50) -> list[dict]:
    """Return task rows, optionally filtered by status."""
    sb = get_client()
    q = sb.table("tasks").select("*").limit(limit)
    if status:
        q = q.eq("status", status)
    _r = _retry(lambda: q.execute())
    return _r.data if _r.data else []


def create_task(brand: str, agent: str, topic: str) -> dict:
    """Insert a new task payload. Returns the inserted dict."""
    sb = get_client()
    payload = {"brand": brand, "agent": agent, "topic": topic}
    _r = _retry(lambda: sb.table("tasks").insert(payload).execute())
    return _r.data[0] if _r.data else {}


def update_task_status(task_id: str, status: str, error: Optional[str] = None) -> dict:
    """Update a task's status and optional error field."""
    sb = get_client()
    upd: Dict[str, Any] = {"status": status}
    if error is not None:
        upd["error"] = error
    _r = _retry(lambda: sb.table("tasks").update(upd).eq("id", task_id).execute())
    return _r.data[0] if _r.data else {}


def delete_task(task_id: str) -> bool:
    """Delete a task by ID. Returns True on success."""
    sb = get_client()
    try:
        _retry(lambda: sb.table("tasks").delete().eq("id", task_id).execute())
        return True
    except Exception:
        return False


def list_outputs(status: Optional[str] = None, limit: int = 50) -> list[dict]:
    """Return output rows, optionally filtered by status."""
    sb = get_client()
    q = sb.table("outputs").select("*").limit(limit)
    if status:
        q = q.eq("status", status)
    _r = _retry(lambda: q.execute())
    return _r.data if _r.data else []


def save_output(
    agent: str,
    brand: str,
    title: str,
    content: str,
    task_id: Optional[str] = None,
    metadata: Optional[dict] = None,
) -> dict:
    """Insert a new output row."""
    sb = get_client()
    rec: Dict[str, Any] = {
        "agent": agent,
        "brand": brand,
        "raw": content,
        "clean": content,
        "hash": content_hash(content),
        "status": "draft",
    }
    if task_id is not None:
        rec["task_id"] = task_id
    if metadata:
        rec["meta"] = metadata
    _r = _retry(lambda: sb.table("outputs").insert(rec).execute())
    return _r.data[0] if _r.data else {}


def update_output_status(output_id: str, status: str) -> dict:
    """Update an output row's status."""
    sb = get_client()
    _r = _retry(lambda: sb.table("outputs").update({"status": status}).eq("id", output_id).execute())
    return _r.data[0] if _r.data else {}


def delete_output(output_id: str) -> bool:
    """Delete an output row by ID. Returns True on success."""
    sb = get_client()
    try:
        _retry(lambda: sb.table("outputs").delete().eq("id", output_id).execute())
        return True
    except Exception:
        return False


def log_usage(
    agent: str,
    provider: str,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    latency_ms: int,
) -> None:
    """Record usage metrics. Fails softley — never crashes an agent run."""
    sb = get_client()
    rec = {
        "agent": agent,
        "provider": provider,
        "model": model,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "latency_ms": latency_ms,
    }
    try:
        _retry(lambda: sb.table("usage_logs").insert(rec).execute())
    except Exception:
        # usage_logs may not exist yet; silently continue
        pass


def list_usage(limit: int = 50) -> list[dict]:
    """Return usage log rows."""
    sb = get_client()
    _r = _retry(lambda: sb.table("usage_logs").select("*").limit(limit).execute())
    return _r.data if _r.data else []


def log_event(agent: str, level: str, message: str, meta: Optional[dict] = None) -> None:
    """Record a runtime event. Fails softley — never crashes an agent run."""
    sb = get_client()
    rec: Dict[str, Any] = {"agent": agent, "level": level, "message": message}
    if meta:
        rec["meta"] = meta
    try:
        _retry(lambda: sb.table("logs").insert(rec).execute())
    except Exception:
        # logs table always exists; if insert fails, silently continue
        pass


def list_logs(limit: int = 50) -> list[dict]:
    """Return runtime log rows."""
    sb = get_client()
    _r = _retry(lambda: sb.table("logs").select("*").limit(limit).execute())
    return _r.data if _r.data else []