"""1. Research Agent -- find fresh, deduped signal on a topic.

Step 2 is pure plain code: pull queued topics from `tasks`, drop anything
already seen, fetch real web results via `core.search`, and only then build the
prompt. The web fetch happens *inside* `build_prompt`, which `_pattern.execute`
calls only after the cap check passes, so a cap-reached run costs zero HTTP.
"""

from __future__ import annotations

from core import brands, caps, config, db, logger, search

from . import _pattern

NAME = "research_agent"
BRAND = "edivic"
STATUS = "draft"
REQUIRED = ("Signal", "Why It Matters", "Next Step")

# Fallback if prompts/research_agent.md is missing.
# Must expose the exact same placeholder tokens as prompts/research_agent.md:
# {{BRAND}}, {{TOPICS}}, {{CONTEXT}}
FALLBACK_TEMPLATE = """{{BRAND}}

QUEUED TOPICS:
{{TOPICS}}

FRESH WEB RESULTS (fetched moments ago, use these as your main evidence):
{{CONTEXT}}

TASK -- research briefing.

Pick the single most promising topic and produce a research briefing using
exactly these markdown headings:

## Signal
What is actually happening, in 3-5 sentences. Concrete and specific.

## Why It Matters
Why this matters to this brand's audience. 2-4 sentences.

## Next Step
One concrete action to take this week.
"""


DEFAULT_TOPICS = (
    "zero-budget growth tactics for early-stage startups",
    "AI agents that replace paid SaaS tooling",
    "founder-led distribution channels that still work in 2026",
)

DEFAULT_QUERY = "zero-budget startup growth tactics"


def _decompose_queries(topic: str) -> list[str]:
    """Split a topic + brand context into 3 non-overlapping search queries.

    Order: (1) Hard Signal, (2) Ground Truth / Pain Points, (3) Competitor / Contrarian.
    Deterministic fallback if the planner can't generate.
    """
    queries: list[str] = []

    # (1) Hard Signal — what's actually happening now
    queries.append(f"{topic} recent developments 2026")

    # (2) Ground Truth / Pain Points — what practitioners report
    queries.append(f"{topic} pain points problems challenges")

    # (3) Competitor / Contrarian — what the alternative view looks like
    queries.append(f"{topic} alternatives competing approaches")

    # Fallback: if somehow empty, return a single unified query
    if not queries:
        queries.append(topic)

    return queries


def _recent_output_urls(brand_key: str, limit: int = 20) -> set[str]:
    """Collect URL sources from recent outputs for this brand, to avoid re-feeding same links."""
    try:
        rows = db.recent_outputs(agent=NAME, limit=limit)
        urls: set[str] = set()
        for row in rows:
            url = (row.get("source_url") or "").strip()
            if url:
                urls.add(url.lower().rstrip("/"))
        return urls
    except Exception:  # noqa: BLE001 - degrade gracefully
        return set()


def _meta_queries(result_count: int, queries: list[str]) -> dict:
    """Build the meta dict saved alongside each output row."""
    return {
        "queries": queries,
        "result_count": result_count,
    }


def _load_topics(limit: int = 5) -> list[str]:
    """Queued topics from the datahouse, de-duplicated, plain code only."""
    topics: list[str] = []
    try:
        rows = (
            db.client()
            .table("tasks")
            .select("*")
            .eq("agent", NAME)
            .eq("status", "queued")
            .order("created_at")
            .limit(limit)
            .execute()
            .data
        )
        for row in rows:
            payload = row.get("payload") or {}
            topic = (payload.get("topic") or "").strip()
            if topic and topic not in topics:
                topics.append(topic)
    except Exception as exc:  # noqa: BLE001 - degrade to the default topic list
        logger.log_run(NAME, "skipped", notes=f"tasks_unavailable: {exc}")

    return topics[:limit] or list(DEFAULT_TOPICS)


def build_prompt(brand: dict) -> str:
    """4-step OSINT loop: decompose → hunt → synthesize.

    Step 1 (decompose): 3 non-overlapping search queries.
    Step 2 (hunt): Run all 3 via core/search.py, dedupe by normalized URL,
      skip duplicates already in recent outputs for this brand.
    Step 3 (synthesize): Render the synced prompt template cleanly with brand,
      topics, and context.

    Returns the rendered prompt string. Steps 4 (save & log) are handled by
    _pattern.execute() steps 4-5.
    """
    # --- Step 1: 3-Query Decomposition ---
    topic = _load_topics()[0] if _load_topics() else DEFAULT_QUERY
    queries = _decompose_queries(topic)

    # --- Step 2: Multi-Angle Hunt & Dedupe ---
    all_results: list[dict] = []
    seen_urls: set[str] = set()

    # Skip duplicates from recent outputs for this brand
    recent_urls = _recent_output_urls(brands.describe(brand).get("key", "") or "edivic")
    seen_urls.update(recent_urls)

    for query in queries:
        results = search.web_search(query, max_results=5, agent=NAME)
        for item in results:
            url = (item.get("url") or "").strip()
            normalized = url.lower().strip().rstrip("/") if url else ""
            if not url or normalized in seen_urls:
                continue
            seen_urls.add(normalized)
            all_results.append(item)

    # Also deduplicate via the db layer (content hash + URL match)
    fresh = search._dedupe(all_results, max_results=15)

    # --- Step 3: OSINT Synthesis ---
    context = search.as_prompt_block(fresh)
    brand_desc = brands.describe(brand)

    prompt = config.render_prompt(
        _template(),
        brand=brand_desc,
        topics="\n".join(f"- {t}" for t in _load_topics()),
        context=context,
    )

    return prompt


def main() -> int:
    return _pattern.execute(
        agent=NAME,
        brand_key=BRAND,
        prompt_builder=build_prompt,
        required_sections=REQUIRED,
        status=STATUS,
        max_tokens=900,
        temperature=0.5,
    )


if __name__ == "__main__":
    raise SystemExit(main())