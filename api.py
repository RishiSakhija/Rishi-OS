"""Rishi-OS v2 FastAPI control room backend — framework-free, Supabase-backed."""

import hashlib
import hmac
import time
from typing import Optional

from fastapi import FastAPI, HTTPException, Request, Depends
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from core.config import settings
from core import db, llm

app = FastAPI(title="Rishi-OS Control Room")

# ── Auth ────────────────────────────────────────────────────────────────────
DASHBOARD_PASSWORD = settings.dashboard_password
AUTH_ENABLED = bool(DASHBOARD_PASSWORD)
SESSION_TOKEN = hmac.new(
    DASHBOARD_PASSWORD.encode() if DASHBOARD_PASSWORD else b"rishi-os-session",
    b"rishi-os-session",
    "sha256",
).hexdigest() if DASHBOARD_PASSWORD else ""

# Dependency: check auth on protected routes
PROTECTED_PATHS = ["/api/"]

def _get_auth_token(request: Request) -> Optional[str]:
    return request.headers.get("X-Auth-Token")

def _is_authenticated(token: Optional[str]) -> bool:
    if not AUTH_ENABLED:
        return True
    return hmac.compare_digest(token or "", SESSION_TOKEN) if token else False

def _auth_dependency(request: Request):
    token = _get_auth_token(request)
    if not _is_authenticated(token):
        raise HTTPException(status_code=401, detail="Unauthorized")
    return token

# ── Static frontend serving ─────────────────────────────────────────────────
app.mount("/static", StaticFiles(directory="web"), name="static")

templates = Jinja2Templates(directory="web")

@app.get("/")
async def root(request: Request, token: Optional[str] = Depends(_auth_dependency)):
    return templates.TemplateResponse("index.html", {"request": request, "authenticated": True})

# ── API Auth Endpoints ──────────────────────────────────────────────────────

@app.get("/api/auth/status")
async def auth_status(token: Optional[str] = Depends(_auth_dependency)):
    return {"auth_required": AUTH_ENABLED, "authenticated": True}

@app.post("/api/auth/login")
async def login(payload: dict, request: Request):
    password = payload.get("password", "")
    if password == DASHBOARD_PASSWORD:
        # Generate a session token
        token = hmac.new(
            DASHBOARD_PASSWORD.encode(),
            b"rishi-os-session",
            "sha256",
        ).hexdigest()
        return {"token": token}
    raise HTTPException(status_code=401, detail="Invalid password")

# ── Core REST API Endpoints ─────────────────────────────────────────────────

@app.get("/api/health")
async def api_health(token: Optional[str] = Depends(_auth_dependency)):  # noqa: B008
    h = db.health_check()
    return {"health": h, "providers": db.configured_providers() if hasattr(db, "configured_providers") else []}

@app.get("/api/bootstrap")
async def api_bootstrap(token: Optional[str] = Depends(_auth_dependency)):  # noqa: B008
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
        "implemented_agents": ["research_agent"],
        "tasks": tasks,
        "outputs": outputs,
        "logs": logs,
    }

@app.post("/api/tasks")
async def api_create_task(request: Request, token: Optional[str] = Depends(_auth_dependency)):  # noqa: B008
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
async def api_delete_task(task_id: str, token: Optional[str] = Depends(_auth_dependency)):  # noqa: B008
    try:
        success = db.delete_task(task_id)
        return {"deleted": success}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.post("/api/tasks/{task_id}/run")
async def api_run_task(task_id: str, token: Optional[str] = Depends(_auth_dependency)):  # noqa: B008
    from agents.research_agent import ResearchAgent
    try:
        task = db.list_tasks(status="queued", limit=1)
        # Find the task with matching ID
        task_obj = None
        for t in tasks:
            if t.get("id") == task_id:
                task_obj = t
                break
        if not task_obj:
            raise HTTPException(status_code=400, detail="Task not found or not queued")
        
        payload = task_obj.get("payload", {}) if isinstance(task_obj.get("payload"), dict) else {}
        topic = payload.get("topic", "") if isinstance(payload, dict) else ""
        brand = payload.get("brand", "") if isinstance(payload, dict) else ""
        
        agent_obj = ResearchAgent()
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

@app.post("/api/run")
async def api_run_immediate(request: Request, token: Optional[str] = Depends(_auth_dependency)):  # noqa: B008
    body = await request.json()
    brand = body.get("brand", "")
    agent_name = body.get("agent", "")
    topic = body.get("topic", "")
    
    try:
        from agents.research_agent import ResearchAgent
        agent_obj = ResearchAgent()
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
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.post("/api/outputs/{output_id}/status")
async def api_update_output_status(output_id: str, request: Request, token: Optional[str] = Depends(_auth_dependency)):  # noqa: B008
    body = await request.json()
    status = body.get("status", "pending")
    if status not in ("approved", "rejected", "pending"):
        raise HTTPException(status_code=400, detail="Invalid status")
    try:
        db.update_output_status(output_id, status)
        return {"output_id": output_id, "status": status}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.delete("/api/outputs/{output_id}")
async def api_delete_output(output_id: str, token: Optional[str] = Depends(_auth_dependency)):  # noqa: B008
    try:
        success = db.delete_output(output_id)
        return {"output_id": output_id, "deleted": success}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

# ── CLI Launcher ────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    import argparse
    
    parser = argparse.ArgumentParser(prog="run.py", description="Rishi-OS v2 CLI orchestrator")
    parser.add_argument("command", choices=["serve"])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=8000)
    args = parser.parse_args()
    uvicorn.run("api:app", host=args.host, port=args.port)