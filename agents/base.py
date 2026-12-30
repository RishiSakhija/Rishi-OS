"""Rishi-OS v2 base agent class — framework-free, Supabase-backed."""

from dataclasses import dataclass, field
from typing import Optional

from core import db
from core.config import settings


@dataclass
class BaseAgent:
    """Minimal framework-free agent base class."""

    name: str
    purpose: str
    default_temperature: float = 0.4

    # ── Brand context ────────────────────────────────────────────────────────

    def get_brand_context(self, brand_key: str) -> dict:
        """Read brand rows from Supabase; clean fallback if missing.

        Returns dict with keys: key, name, voice, audience, platforms, always, never.
        """
        brands = db.list_brands()
        for b in brands:
            if b.get("key") == brand_key:
                return {
                    "key": b.get("key", brand_key),
                    "name": b.get("name", ""),
                    "voice": b.get("voice", ""),
                    "audience": b.get("audience", ""),
                    "platforms": b.get("platforms", ""),
                    "always": b.get("always", ""),
                    "never": b.get("never", ""),
                }
        # Return empty-but-present fallback
        return {
            "key": brand_key,
            "name": "",
            "voice": "",
            "audience": "",
            "platforms": "",
            "always": "",
            "never": "",
        }

    # ── Standardized execute ────────────────────────────────────────────────

    def execute(self, topic: str, brand: dict, extra: Optional[dict] = None) -> dict:
        """Override in subclass. Return {"raw": str, "clean": str, "source_url": str | None, "meta": dict}."""
        raise NotImplementedError("Subclasses must implement execute()")

    # ── Standardized run ────────────────────────────────────────────────────

    def run(
        self,
        brand_key: str,
        topic: str,
        task_id: Optional[str] = None,
        extra: Optional[dict] = None,
    ) -> dict:
        """Run the agent with daily-cap checking, dedup, DB save, and logging."""

        # 1. Check daily cap (runs_today vs daily_cap) without crashing on nulls
        try:
            agents = db.list_agents()
            cap = None
            runs = 0
            for a in agents:
                if a.get("name") == self.name:
                    daily_cap = a.get("daily_cap")
                    runs_today = a.get("runs_today", 0)
                    if daily_cap is not None:
                        cap = int(daily_cap)
                    runs = runs_today
            if cap is not None and runs >= cap:
                return {
                    "raw": "",
                    "clean": "",
                    "source_url": None,
                    "meta": {"error": f"daily cap exceeded: {runs}/{cap} runs"},
                }
        except Exception:
            # Never crash the agent run on cap-check failures
            pass

        # 2. Mark task_id as running (if provided)
        if task_id:
            try:
                db.update_task_status(task_id, "running")
            except Exception:
                pass

        # 3. Call execute()
        try:
            # Look up brand dict from DB using brand_key
            try:
                brand_db = None
                all_brands = db.list_brands()
                for b in all_brands:
                    if b.get('key') == brand_key:
                        brand_db = b
                        break
                if brand_db is None:
                    for b in all_brands:
                        if brand_key.lower() in b.get('name', '').lower():
                            brand_db = b
                            break
            except Exception:
                brand_db = None
            
            result = self.execute(topic, brand_db if brand_db else {}, extra)
        except Exception as e:
            # 7. Mark task_id as failed on exception with error logging
            if task_id:
                try:
                    db.update_task_status(task_id, "failed", str(e))
                    db.log_event(
                        agent=self.name,
                        level="error",
                        message=f"Agent execute failed: {e}",
                        meta={"topic": topic, "brand_key": brand_key},
                    )
                except Exception:
                    pass
            return {
                "raw": "",
                "clean": "",
                "source_url": None,
                "meta": {"error": str(e)},
            }

        raw = result.get("raw", "")
        clean = result.get("clean", "")
        source_url = result.get("source_url")
        meta = result.get("meta", {})

        # 4. Compute SHA-256 hash and check existing outputs.hash to skip duplicates
        try:
            the_hash = db.content_hash(clean) if clean else ""
            if the_hash:
                existing = db.list_outputs(status="pending", limit=1000)
                for o in existing:
                    if o.get("hash") == the_hash:
                        # Duplicate — skip insert, return what we have
                        return {
                            "raw": raw,
                            "clean": clean,
                            "source_url": source_url,
                            "meta": {**meta, "duplicate": True, "existing_output_id": o.get("id")},
                        }
            # Also check by content match if hash is empty
            if not the_hash and raw:
                existing = db.list_outputs(status="pending", limit=1000)
                for o in existing:
                    if o.get("raw") == raw or o.get("clean") == clean:
                        return {
                            "raw": raw,
                            "clean": clean,
                            "source_url": source_url,
                            "meta": {**meta, "duplicate": True, "existing_output_id": o.get("id")},
                        }
        except Exception:
            pass

        # 5. Save to Supabase outputs using real columns
        try:
            db.save_output(
                agent=self.name,
                brand=brand.get("key", ""),
                title=topic,
                content=clean or raw,
                task_id=task_id,
                metadata=meta,
            )
        except Exception:
            pass

        # 6. Log the run to logs table — fail-soft
        try:
            db.log_event(
                agent=self.name,
                level="info",
                message=f"Agent executed: {self.name} on topic '{topic[:50]}'",
                meta={
                    "topic": topic,
                    "brand_key": brand_key,
                    "raw_len": len(raw),
                    "clean_len": len(clean) if clean else 0,
                    "source_url": str(source_url) if source_url else None,
                },
            )
        except Exception:
            pass

        # 7. Mark task_id as completed
        if task_id:
            try:
                db.update_task_status(task_id, "completed")
            except Exception:
                pass

        return {
            "raw": raw,
            "clean": clean,
            "source_url": source_url,
            "meta": meta,
        }