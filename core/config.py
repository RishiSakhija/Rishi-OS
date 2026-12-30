"""Rishi-OS v2 core configuration - plain Python, no frameworks."""

import os
from dataclasses import dataclass, field
from typing import List, Dict, Any

from dotenv import load_dotenv

load_dotenv()


@dataclass
class Settings:
    """Configuration settings loaded from environment variables."""

    # Supabase
    supabase_url: str = ""
    supabase_key: str = ""

    # LLM Providers
    gemini_api_key: str = ""
    groq_api_key: str = ""
    deepseek_api_key: str = ""
    nvidia_api_key: str = ""
    ollama_base_url: str = ""

    # Optional
    rishi_os_api_token: str = ""
    tavily_api_key: str = ""
    dashboard_password: str = ""

    _configured_providers: List[str] = field(init=False, default=None)
    _supabase_configured: bool = field(init=False, default=False)

    def __post_init__(self) -> None:
        """Compute derived fields after initialization."""
        self._supabase_configured = bool(self.supabase_url and self.supabase_key)
        self._configured_providers = []
        if self.gemini_api_key:
            self._configured_providers.append("gemini")
        if self.groq_api_key:
            self._configured_providers.append("groq")
        if self.deepseek_api_key:
            self._configured_providers.append("deepseek")
        if self.nvidia_api_key:
            self._configured_providers.append("nvidia")
        if self.ollama_base_url:
            self._configured_providers.append("ollama")

    @classmethod
    def from_env(cls) -> "Settings":
        """Create Settings instance from environment variables."""
        return cls(
            supabase_url=os.getenv("SUPABASE_URL", ""),
            supabase_key=os.getenv("SUPABASE_KEY", ""),
            gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
            groq_api_key=os.getenv("GROQ_API_KEY", ""),
            deepseek_api_key=os.getenv("DEEPSEEK_API_KEY", ""),
            nvidia_api_key=os.getenv("NVIDIA_API_KEY", ""),
            ollama_base_url=os.getenv("OLLAMA_BASE_URL", ""),
            rishi_os_api_token=os.getenv("RISHI_OS_API_TOKEN", ""),
            tavily_api_key=os.getenv("TAVILY_API_KEY", ""),
            dashboard_password=os.getenv("DASHBOARD_PASSWORD", ""),
        )

    def configured_providers(self) -> List[str]:
        """Return list of LLM provider names with non-empty config."""
        return self._configured_providers

    def supabase_configured(self) -> bool:
        """Return whether Supabase is fully configured."""
        return self._supabase_configured

    def summary(self) -> Dict[str, Any]:
        """Return safe summary showing booleans and provider names ONLY."""
        return {
            "supabase_configured": self._supabase_configured,
            "configured_providers": self._configured_providers,
        }


settings = Settings.from_env()