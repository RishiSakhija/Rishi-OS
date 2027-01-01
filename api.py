"""Rishi-OS v2 FastAPI control room backend — framework-free, Supabase-backed."""

import hashlib
import hmac
import time
import os
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from core.config import settings
from core import db, llm

app = FastAPI(title="Rishi-OS Control Room")

# ── Paths ────────────────────────────────────────────────────────────────────
WEB_DIR = Path(__file__).resolve().parent / "web"

# ── Auth ────────────────────────────────────────────────────────────────────
DASHBOARD_PASSWORD = settings.dashboard_password
AUTH_ENABLED = bool(DASHBOARD_PASSWORD)
SESSION_TOKEN = hmac.new(
    DASHBOARD_PASSWORD.encode() if DASHBOARD_PASSWORD else b"rishi-os-session",
    b"rishi-os-session",
    "sha256",
).hexdigest() if DASHBOARD_PASSWORD else ""

# Dependency: check auth on protected routes only
# Public (NO auth required): /, /static/*, /favicon.ico, /health, /api/health,
#                              /api/auth/status, /api/auth/login
# Protected (X-Auth-Token required when dashboard_password is set):
#   /api/bootstrap, /api/tasks*, /api/run, /api/outputs*

def _get_auth_token(request: Request) -> Optional[str]:
    return request.headers.get("X-Auth-Token")

def _is_authenticated(token: Optional[str]) -> bool:
    if not AUTH_ENABLED:
        return True
    return hmac.compare_digest(token or "", SESSION_TOKEN) if token else False

def check_auth(token: Optional[str]) -> bool:
    """Return True if authenticated, False otherwise."""
    if not AUTH_ENABLED:
        return True
    return hmac.compare_digest(token or "", SESSION_TOKEN) if token else False

# ── Static frontend serving ─────────────────────────────────────────────────
app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

# ── Public routes (NO auth required) ───────────────────────────────────────

@app.get("/", include_in_schema=False)
async def root():
    """Serve the control room HTML page without auth check."""
    return FileResponse(WEB_DIR / "index.html")

@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    """Return 204 No Content so logs stay clean."""
    return FileResponse(WEB_DIR / "favicon.ico", status_code=204)

@app.get("/api/auth/status")
async def auth_status(request: Request):
    """Public auth status — no token required."""
    token = request.headers.get("X-Auth-Token")
    authenticated = False
    if AUTH_ENABLED and token:
        authenticated = hmac.compare_digest(token, SESSION_TOKEN)
    return {"auth_required": AUTH_ENABLED, "authenticated": authenticated}

@app.post("/api/auth/login")
async def login(payload: dict):
    """Public login endpoint — no token required."""
    password = payload.get("password", "")
    if password == DASHBOARD_PASSWORD:
        token = hmac.new(
            DASHBOARD_PASSWORD.encode(),
            b"rishi-os-session",
            "sha256",
        ).hexdigest()
        return {"token": token}
    raise HTTPException(status_code=401, detail="Invalid password")

# ── Helper ──────────────────────────────────────────────────────────────────

# ── Core REST API Endpoints ─────────────────────────────────────────────────

@app.get("/health", include_in_schema=False)
async def health():
    """Public health check — no auth required."""
    return {"status": "ok"}

@app.get("/api/health")
async def api_health():
    """Public health check — no auth required."""
    h = db.health_check()
    return {"health": h, "providers": db.configured_providers() if hasattr(db, "configured_providers") else []}

@app.get("/api/bootstrap")
async def api_bootstrap(request: Request):
    """Protected: requires X-Auth-Token when dashboard password is non-empty."""
    token = request.headers.get("X-Auth-Token")
    if AUTH_ENABLED and not check_auth(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    brands = db.list_brands()
    agents = db.list_agents()
    tasks = db.list_tasks(limit=50)
    outputs = db.list_outputs(status="pending", limit=50)
    logs = db.list_logs(limit=50)
    return {
        "health": db.health_check(),
        "providers": db.configured_providers() if hasattr(db, "configured_providers") else [],
        "brands": brands,
        "agents": agents,
        "implemented_agents": ["research_agent", "idea_strategist", "summarize_librarian", "packaging_studio", "growth_coach_agent", "analytics_auditor", "ceo_supervisor"],
        "tasks": tasks,
        "outputs": outputs,
        "logs": logs,
    }

# Dependency: get token from request ────────────────────────────────────────

def get_token_from_request(request: Request) -> Optional[str]:
    """Extract token from X-Auth-Token header."""
    return request.headers.get("X-Auth-Token")

# ── Task endpoints ──────────────────────────────────────────────────────────

@app.post("/api/tasks")
async def api_create_task(request: Request):
    """Protected: requires auth when dashboard password is set."""
    token = get_token_from_request(request)
    if AUTH_ENABLED and not check_auth(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    body = await request.json()
    brand = body.get("brand", "")
    agent_name = body.get("agent", "")
    topic = body.get("topic", "")
    try:
        created = db.create_task(brand=brand, agent=agent_name, topic=topic)
        return created
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.delete("/api/tasks/{task_id}")
async def api_delete_task(request: Request):
    """Protected: requires auth when dashboard password is set."""
    token = get_token_from_request(request)
    if AUTH_ENABLED and not check_auth(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    try:
        task_id = request.path_params.get("task_id", "")
        success = db.delete_task(task_id)
        return {"deleted": success}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.post("/api/tasks/{task_id}/run")
async def api_run_task(request: Request):
    """Protected: requires auth when dashboard password is set."""
    token = get_token_from_request(request)
    if AUTH_ENABLED and not check_auth(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    from agents.registry import get_agent
    try:
        # Find the task
        tasks = db.list_tasks(status="queued", limit=50)
        task_obj = None
        for t in tasks:
            if t.get("id") == request.path_params.get("task_id", ""):
                task_obj = t
                break
        if not task_obj:
            raise HTTPException(status_code=400, detail="Task not found or not queued")
        
        payload = task_obj.get("payload", {}) if isinstance(task_obj.get("payload"), dict) else {}
        topic = payload.get("topic", "") if isinstance(payload, dict) else ""
        brand = payload.get("brand", "") if isinstance(payload, dict) else ""
        
        agent_obj = get_agent(task_obj.get("agent", ""))
        result = agent_obj.run(brand_key=brand, topic=topic)
        
        return {
            "output_id": result.get("output_id", ""),
            "provider": result.get("provider", ""),
            "model": result.get("model", ""),
            "latency_ms": result.get("latency_ms", 0),
            "duplicate": result.get("duplicate", False),
            "status": result.get("status", "pending"),
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

# ── Run endpoint ────────────────────────────────────────────────────────────

@app.post("/api/run")
async def api_run_immediate(request: Request):
    """Protected: requires auth when dashboard password is set."""
    token = get_token_from_request(request)
    if AUTH_ENABLED and not check_auth(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    from agents.registry import get_agent
    try:
        body = await request.json()
        brand = body.get("brand", "")
        agent_name = body.get("agent", "")
        topic = body.get("topic", "")
        
        agent_obj = get_agent(agent_name)
        result = agent_obj.run(brand_key=brand, topic=topic)
        return {
            "output_id": result.get("output_id", ""),
            "provider": result.get("provider", ""),
            "model": result.get("model", ""),
            "latency_ms": result.get("latency_ms", 0),
            "duplicate": result.get("duplicate", False),
            "preview": (result.get("clean", "") or "")[:120].replace("\n", " "),
            "status": result.get("status", "pending"),
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

# ── Output endpoints ────────────────────────────────────────────────────────

@app.post("/api/outputs/{output_id}/status")
async def api_update_output_status(request: Request):
    """Protected: requires auth when dashboard password is set."""
    token = get_token_from_request(request)
    if AUTH_ENABLED and not check_auth(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    body = await request.json()
    status = body.get("status", "pending")
    if status not in ("approved", "rejected", "pending"):
        raise HTTPException(status_code=400, detail="Invalid status")
    try:
        db.update_output_status(output_id=request.path_params.get("output_id", ""), status=status)
        return {"output_id": request.path_params.get("output_id", ""), "status": status}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.delete("/api/outputs/{output_id}")
async def api_delete_output(request: Request):
    """Protected: requires auth when dashboard password is set."""
    token = get_token_from_request(request)
    if AUTH_ENABLED and not check_auth(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    try:
        success = db.delete_output(request.path_params.get("output_id", ""))
        return {"output_id": request.path_params.get("output_id", ""), "deleted": success}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

# ── CLI Launcher ────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    import argparse
    
    parser = argparse.ArgumentParser(prog="run.py", description="Rishi-OS v2 CLI orchestrator")
    parser.add_argument("command", choices=["serve"])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    uvicorn.run("api:app", host=args.host, port=args.port)