# Rishi-OS

Modular 7-agent AI OS using FastAPI + plain HTML/CSS/JS, Supabase, multi-LLM fallback routing, GitHub Actions — no Streamlit.

## Architecture

```text
rishi-os/
├── .env              # secrets (gitignored)
├── .env.example      # placeholder template
├── .gitignore        # git exclusions
├── core/             # shared utilities & config
│   ├── __init__.py
│   └── config.py
├── agents/           # individual agent implementations
│   └── __init__.py
├── web/              # static frontend assets
│   └── .gitkeep
├── tests/            # test suite
│   └── .gitkeep
└── .github/workflows/ # CI/CD pipelines
    └── .gitkeep
```

## Current Build Status

**Phase 3 Complete — Fix Live LLM Models + BaseAgent + research_agent + run.py CLI**