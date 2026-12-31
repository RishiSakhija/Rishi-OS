"""Rishi-OS v2 framework-free multi-provider LLM router using httpx directly."""

import os
import time
from dataclasses import dataclass
from typing import Optional

import httpx

from core.config import Settings, settings


@dataclass
class LLMResponse:
    content: str
    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int


# ── Provider request helpers ────────────────────────────────────────────────

def _groq_complete(messages: list[dict], **kwargs) -> httpx.Response:
    api_key = settings.groq_api_key
    if not api_key:
        raise RuntimeError("groq: missing GROQ_API_KEY")
    model = kwargs.get("model") or os.getenv("GROQ_MODEL") or "openai/gpt-oss-20b"
    max_tokens = kwargs.get("max_tokens", 2048)
    resp = httpx.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={
            "model": model,
            "messages": messages,
            "temperature": kwargs.get("temperature", 0.4),
            "max_tokens": max_tokens,
            "reasoning_effort": "low",
            "max_completion_tokens": max(max_tokens, 512),
        },
        timeout=30.0,
    )
    return resp


def _gemini_complete(messages: list[dict], **kwargs) -> httpx.Response:
    api_key = settings.gemini_api_key
    if not api_key:
        raise RuntimeError("gemini: missing GEMINI_API_KEY")
    model = kwargs.get("model") or os.getenv("GEMINI_MODEL") or "gemini-4-hydrogen"
    user_msg = messages[-1]["content"] if messages else ""
    resp = httpx.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}",
        json={"contents": [{"role": "user", "parts": [{"text": user_msg}]}]},
        timeout=30.0,
    )
    return resp


def _nvidia_complete(messages: list[dict], **kwargs) -> httpx.Response:
    api_key = settings.nvidia_api_key
    if not api_key:
        raise RuntimeError("nvidia: missing NVIDIA_API_KEY")
    model = kwargs.get("model") or os.getenv("NVIDIA_MODEL") or "meta/llama-3.1-70b-instruct"
    resp = httpx.post(
        "https://integrate.api.nvidia.com/v1/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={
            "model": model,
            "messages": messages,
            "temperature": kwargs.get("temperature", 0.4),
            "max_tokens": kwargs.get("max_tokens", 2048),
        },
        timeout=30.0,
    )
    return resp


def _deepseek_complete(messages: list[dict], **kwargs) -> httpx.Response:
    api_key = settings.deepseek_api_key
    if not api_key:
        raise RuntimeError("deepseek: missing DEEPSEEK_API_KEY")
    model = kwargs.get("model") or os.getenv("DEEPSEEK_MODEL") or "deepseek-chat"
    resp = httpx.post(
        "https://api.deepseek.com/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={
            "model": model,
            "messages": messages,
            "temperature": kwargs.get("temperature", 0.4),
            "max_tokens": kwargs.get("max_tokens", 2048),
        },
        timeout=30.0,
    )
    return resp


def _ollama_complete(messages: list[dict], **kwargs) -> httpx.Response:
    base_url = settings.ollama_base_url or os.getenv("OLLAMA_BASE_URL") or "http://localhost:11434"
    model = kwargs.get("model") or os.getenv("OLLAMA_MODEL") or "llama3.2"
    resp = httpx.post(
        f"{base_url}/api/chat",
        json={"model": model, "messages": messages, "options": {"temperature": kwargs.get("temperature", 0.4), "num_predict": kwargs.get("max_tokens", 2048)}},
        timeout=30.0,
    )
    return resp


# ── Fallback chain ──────────────────────────────────────────────────────────

PROVIDERS = [
    ("groq", _groq_complete),
    ("gemini", _gemini_complete),
    ("nvidia", _nvidia_complete),
    ("deepseek", _deepseek_complete),
    ("ollama", _ollama_complete),
]


def _call_provider(name: str, func, messages: list[dict], **kwargs) -> tuple:
    try:
        resp = func(messages=messages, **kwargs)
        if resp.is_error:
            return None, f"{name}: HTTP {resp.status_code}"
        return resp, None
    except httpx.Timeout as e:
        return None, f"{name}: timeout ({e})"
    except httpx.ConnectError as e:
        return None, f"{name}: connect error ({e})"
    except Exception as e:
        return None, f"{name}: error ({e})"


# ── Public API ──────────────────────────────────────────────────────────────

def generate(
    prompt: str,
    system: str = "",
    temperature: float = 0.4,
    max_tokens: int = 2048,
    preferred_provider: Optional[str] = None,
) -> LLMResponse:
    """Generate text using the configured provider fallback chain.

    Tries providers in order (groq → gemini → nvidia → deepseek → ollama),
    skipping any that have no config. On first success, returns an LLMResponse.
    If all fail, raises RuntimeError listing each provider's failure reason.
    """
    t0 = time.perf_counter()
    user_msg = prompt if prompt else ""
    messages: list[dict] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": user_msg})

    failures: list[str] = []

    # Determine which providers to attempt
    providers_to_try = []
    if preferred_provider:
        if preferred_provider in [p[0] for p in PROVIDERS]:
            providers_to_try = [p for p in PROVIDERS if p[0] == preferred_provider]
        else:
            raise RuntimeError(f"unknown preferred_provider: {preferred_provider}")
    else:
        for prov_name, _ in PROVIDERS:
            if prov_name == "groq" and not settings.groq_api_key:
                failures.append("groq: missing GROQ_API_KEY")
                continue
            if prov_name == "gemini" and not settings.gemini_api_key:
                failures.append("gemini: missing GEMINI_API_KEY")
                continue
            if prov_name == "nvidia" and not settings.nvidia_api_key:
                failures.append("nvidia: missing NVIDIA_API_KEY")
                continue
            if prov_name == "deepseek" and not settings.deepseek_api_key:
                failures.append("deepseek: missing DEEPSEEK_API_KEY")
                continue
            if prov_name == "ollama" and not settings.ollama_base_url:
                failures.append("ollama: missing OLLAMA_BASE_URL")
                continue
            providers_to_try.append((prov_name, _))

    for prov_name, func in providers_to_try:
        resp, err = _call_provider(prov_name, func, messages, temperature=temperature, max_tokens=max_tokens)
        if resp is not None and not resp.is_error:
            data = resp.json()
            if prov_name == "groq":
                content = data["choices"][0]["message"].get("content", "").strip()
                # BUG FIX: Only accept non-empty message.content.
                # If content is empty, treat this attempt as failed.
                if not content:
                    failures.append(f"groq: empty content (got reasoning only)")
                    continue
                prompt_tokens = data.get("usage", {}).get("prompt_tokens", 0)
                completion_tokens = data.get("usage", {}).get("completion_tokens", 0)
            elif prov_name == "gemini":
                text = data.get("candidates", [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "")
                content = text if text else ""
                prompt_tokens = max(1, len(user_msg) // 4)
                completion_tokens = max(1, len(content) // 4)
            elif prov_name == "nvidia":
                content = data["choices"][0]["message"]["content"]
                prompt_tokens = data.get("usage", {}).get("prompt_tokens", 0)
                completion_tokens = data.get("usage", {}).get("completion_tokens", 0)
            elif prov_name == "deepseek":
                content = data["choices"][0]["message"]["content"]
                prompt_tokens = data.get("usage", {}).get("prompt_tokens", 0)
                completion_tokens = data.get("usage", {}).get("completion_tokens", 0)
            elif prov_name == "ollama":
                content = data.get("message", {}).get("content", "")
                prompt_tokens = 0
                completion_tokens = max(1, len(content) // 4)

            # BUG FIX: Measure real latency on every call
            latency_ms = int((time.perf_counter() - t0) * 1000)

            return LLMResponse(
                content=content,
                provider=prov_name,
                model=data.get("model", ""),
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                latency_ms=latency_ms,
            )

        failures.append(err or f"{prov_name}: unknown error")

    raise RuntimeError("All LLM providers failed: " + "; ".join(failures))