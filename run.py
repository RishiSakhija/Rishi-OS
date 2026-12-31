"""Rishi-OS v2 CLI orchestrator — stdlib argparse subcommands."""

import argparse
import sys
from typing import Optional

import uvicorn

from core import db, llm


# ── Helpers ─────────────────────────────────────────────────────────────────

def _cmd_status() -> None:
    """Supabase health, configured LLM providers, agent count, queued tasks, pending outputs."""
    # DB health
    h = db.health_check()
    print(f"Supabase: ok={h['ok']}, agents_count={h['agents_count']}, error={h['error']}")

    # Configured LLM providers
    from core.config import settings
    p = settings.configured_providers()
    print(f"LLM providers: {p}")

    # Agent count
    try:
        agents = db.list_agents()
        print(f"Agents in DB: {len(agents)}")
        for a in agents:
            print(f"  - {a.get('name')}: runs_today={a.get('runs_today', 0)}, daily_cap={a.get('daily_cap')}")
    except Exception as e:
        print(f"Agents: error {e}")

    # Queued tasks
    try:
        tasks = db.list_tasks(status="queued", limit=50)
        print(f"Queued tasks: {len(tasks)}")
        for t in tasks:
            print(f"  - {t.get('id')[:8]}... agent={t.get('agent')} payload={t.get('payload')}")
    except Exception as e:
        print(f"Queued tasks: error {e}")

    # Pending outputs
    try:
        outputs = db.list_outputs(status="pending", limit=50)
        print(f"Pending outputs: {len(outputs)}")
        for o in outputs:
            preview = (o.get("clean") or o.get("raw", "")[:80].replace("\n", " "))
            print(f"  - {o.get('id')[:8]}... agent={o.get('agent')} brand={o.get('brand')} snippet='{preview}'")
    except Exception as e:
        print(f"Pending outputs: error {e}")


def _cmd_queue(brand: str, agent: str, topic: str) -> None:
    """Insert into tasks (agent, payload={"brand":..., "topic":...}, status="queued")."""
    try:
        db.create_task(brand=brand, agent=agent, topic=topic)
        print(f"Queued: brand={brand} agent={agent} topic='{topic}'")
    except Exception as e:
        print(f"Error queuing: {e}")


def _cmd_run(agent: str, brand: str, topic: str) -> None:
    """Run an agent immediately and print output ID, provider, model, latency, preview."""
    from agents.registry import get_agent

    try:
        agent_obj = get_agent(agent)()
        brands = db.list_brands()
        brand_dict = {}
        for b in brands:
            if b.get("key") == brand:
                brand_dict = b
                break
        if not brand_dict:
            for b in brands:
                if brand.lower() in b.get("name", "").lower():
                    brand_dict = b
                    break

        result = agent_obj.run(
            brand_key=brand,
            topic=topic,
            task_id=None,
            extra=None,
        )

        # Print summary using the new result format from BaseAgent.run()
        output_id = result.get("output_id", "new")
        provider = result.get("provider", "unknown")
        model = result.get("model", "unknown")
        latency_ms = result.get("latency_ms", 0)
        duplicate = result.get("duplicate", False)
        status = result.get("status", "pending")
        clean = result.get("clean", "") or ""
        preview = clean[:120].replace("\n", " ") if clean else ""

        print(f"Output ID: {output_id}")
        print(f"Provider: {provider}")
        print(f"Model: {model}")
        print(f"Latency: {latency_ms}ms")
        print(f"Preview: {preview}")
        print(f"Duplicate: {duplicate}")

        if not duplicate:
            raw = result.get("raw", "") or ""
            print(f"Raw preview: {raw[:100].replace("\n", " ")}")
    except Exception as e:
        print(f"Error running agent: {e}")


def _cmd_run_queue(limit: int) -> None:
    """Run queued tasks from tasks (limit at a time)."""
    try:
        tasks = db.list_tasks(status="queued", limit=limit)
        for t in tasks:
            topic = t.get("payload", {}) if isinstance(t.get("payload"), dict) else {}
            topic_str = topic.get("topic", "") if isinstance(topic, dict) else str(topic)
            brand = topic.get("brand", "") if isinstance(topic, dict) else ""
            agent_name = t.get("agent", "")
            print(f"Running queued: agent={agent_name} brand={brand} topic='{topic_str}'")
            _cmd_run(agent_name, brand, topic_str)
            # Mark task as completed after running
            try:
                db.update_task_status(t.get("id"), "completed")
            except Exception:
                pass
    except Exception as e:
        print(f"Error running queue: {e}")


def _cmd_review() -> None:
    """List recent pending outputs with ID, agent, brand, status, and snippet."""
    try:
        outputs = db.list_outputs(status="pending", limit=20)
        print(f"Pending outputs: {len(outputs)}")
        for o in outputs:
            oid = o.get("id", "")[:8]
            agent = o.get("agent", "")
            brand = o.get("brand", "")
            status = o.get("status", "pending")
            snippet = (o.get("clean") or o.get("raw", "")[:60].replace("\n", " "))
            print(f"  {oid}... agent={agent} brand={brand} status={status} snippet='{snippet}'")
    except Exception as e:
        print(f"Error reviewing: {e}")


def _cmd_approve(output_id: str) -> None:
    """Updates outputs.status to 'approved'."""
    try:
        db.update_output_status(output_id, "approved")
        print(f"Approved output {output_id}")
    except Exception as e:
        print(f"Error approving: {e}")


def _cmd_reject(output_id: str) -> None:
    """Updates outputs.status to 'rejected'."""
    try:
        db.update_output_status(output_id, "rejected")
        print(f"Rejected output {output_id}")
    except Exception as e:
        print(f"Error rejecting: {e}")


def _cmd_delete_task(task_id: str) -> None:
    """Deletes a task from tasks."""
    try:
        result = db.delete_task(task_id)
        print(f"Deleted task {task_id}: {result}")
    except Exception as e:
        print(f"Error deleting task: {e}")


def _cmd_serve(args) -> None:
    """Start the FastAPI server."""
    uvicorn.run("api:app", host=args.host, port=args.port)


# ── Argparse setup ──────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(prog="run.py", description="Rishi-OS v2 CLI orchestrator")
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # status
    subparsers.add_parser("status", help="Show system status")

    # queue
    p_queue = subparsers.add_parser("queue", help="Queue a task")
    p_queue.add_argument("--brand", required=True, help="Brand key")
    p_queue.add_argument("--agent", required=True, help="Agent name")
    p_queue.add_argument("--topic", required=True, help="Topic string")

    # run
    p_run = subparsers.add_parser("run", help="Run an agent immediately")
    p_run.add_argument("--agent", required=True, help="Agent name")
    p_run.add_argument("--brand", required=True, help="Brand key")
    p_run.add_argument("--topic", required=True, help="Topic string")

    # run-queue
    p_run_queue = subparsers.add_parser("run-queue", help="Run queued tasks")
    p_run_queue.add_argument("--limit", type=int, default=1, help="Max tasks to run")

    # review
    subparsers.add_parser("review", help="List recent pending outputs")

    # approve
    p_approve = subparsers.add_parser("approve", help="Approve an output")
    p_approve.add_argument("output_id", help="Output ID")

    # reject
    p_reject = subparsers.add_parser("reject", help="Reject an output")
    p_reject.add_argument("output_id", help="Output ID")

    # delete-task
    p_delete = subparsers.add_parser("delete-task", help="Delete a task")
    p_delete.add_argument("task_id", help="Task ID")

    # serve
    p_serve = subparsers.add_parser("serve", help="Start FastAPI server")
    p_serve.add_argument("--host", default="127.0.0.1", help="Host address")
    p_serve.add_argument("--port", type=int, default=8000, help="Port number")

    args = parser.parse_args()

    if args.command == "status":
        _cmd_status()
    elif args.command == "queue":
        _cmd_queue(args.brand, args.agent, args.topic)
    elif args.command == "run":
        _cmd_run(args.agent, args.brand, args.topic)
    elif args.command == "run-queue":
        _cmd_run_queue(args.limit)
    elif args.command == "review":
        _cmd_review()
    elif args.command == "approve":
        _cmd_approve(args.output_id)
    elif args.command == "reject":
        _cmd_reject(args.output_id)
    elif args.command == "delete-task":
        _cmd_delete_task(args.task_id)
    elif args.command == "serve":
        _cmd_serve(args)
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()