"""Provider-independent LLM abstraction supporting OpenAI-compatible, Gemini, Anthropic, Ollama, and Offline modes."""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from typing import Any, Optional

import httpx

from paperforge.config import LLMConfig
from paperforge.intelligence.prompts import ANTI_FABRICATION_SYSTEM_PROMPT
from paperforge.utils.exceptions import LLMProviderError
from paperforge.utils.logger import get_logger

logger = get_logger(__name__)


def _extract_json_payload(text: str) -> dict[str, Any]:
    """Extract a JSON object from raw or markdown-fenced LLM output."""
    cleaned = text.strip()
    fence_m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fence_m:
        cleaned = fence_m.group(1)
    else:
        brace_m = re.search(r"(\{.*\})", cleaned, re.DOTALL)
        if brace_m:
            cleaned = brace_m.group(1)
    return json.loads(cleaned)


class LLMProvider(ABC):
    """Abstract base class for configurable LLM backends."""

    def __init__(self, config: LLMConfig) -> None:
        self.config = config

    @property
    def name(self) -> str:
        return self.config.provider

    @abstractmethod
    def is_available(self) -> bool:
        """Return True if this provider is configured and ready to serve requests."""

    @abstractmethod
    def complete_text(self, prompt: str, system_prompt: str = ANTI_FABRICATION_SYSTEM_PROMPT) -> str:
        """Generate a text completion."""

    def complete_json(
        self,
        prompt: str,
        system_prompt: str = ANTI_FABRICATION_SYSTEM_PROMPT,
    ) -> dict[str, Any]:
        """Generate and parse a JSON object completion."""
        raw = self.complete_text(prompt, system_prompt=system_prompt)
        try:
            return _extract_json_payload(raw)
        except Exception as exc:
            raise LLMProviderError(f"Failed to parse JSON from {self.name} response: {exc}") from exc


class OfflineDeterministicProvider(LLMProvider):
    """No-LLM offline provider; signals callers to use deterministic local NLP pipelines."""

    def is_available(self) -> bool:
        return False

    def complete_text(self, prompt: str, system_prompt: str = ANTI_FABRICATION_SYSTEM_PROMPT) -> str:
        raise LLMProviderError("Offline provider cannot execute remote LLM completions.")


class OpenAICompatibleProvider(LLMProvider):
    """Provider for OpenAI and OpenAI-compatible HTTP APIs (vLLM, LM Studio, Azure, OpenRouter)."""

    def is_available(self) -> bool:
        return bool(self.config.resolved_api_key())

    def complete_text(self, prompt: str, system_prompt: str = ANTI_FABRICATION_SYSTEM_PROMPT) -> str:
        api_key = self.config.resolved_api_key()
        if not api_key:
            raise LLMProviderError("OpenAI API key is missing. Set OPENAI_API_KEY or configure llm.api_key.")
        base_url = (self.config.resolved_base_url() or "https://api.openai.com/v1").rstrip("/")
        url = f"{base_url}/chat/completions"
        payload = {
            "model": self.config.resolved_model(),
            "temperature": self.config.temperature,
            "max_tokens": self.config.max_tokens,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
        }
        try:
            with httpx.Client(timeout=self.config.timeout_seconds) as client:
                resp = client.post(
                    url,
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json=payload,
                )
                resp.raise_for_status()
                data = resp.json()
                return data["choices"][0]["message"]["content"].strip()
        except Exception as exc:
            raise LLMProviderError(f"OpenAI-compatible request failed: {exc}") from exc


class GeminiProvider(LLMProvider):
    """Provider for Google Gemini REST API."""

    def is_available(self) -> bool:
        return bool(self.config.resolved_api_key())

    def complete_text(self, prompt: str, system_prompt: str = ANTI_FABRICATION_SYSTEM_PROMPT) -> str:
        api_key = self.config.resolved_api_key()
        if not api_key:
            raise LLMProviderError("Gemini API key is missing. Set GEMINI_API_KEY or configure llm.api_key.")
        base_url = (self.config.resolved_base_url() or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
        model = self.config.resolved_model()
        url = f"{base_url}/models/{model}:generateContent?key={api_key}"
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": self.config.temperature,
                "maxOutputTokens": self.config.max_tokens,
            },
        }
        try:
            with httpx.Client(timeout=self.config.timeout_seconds) as client:
                resp = client.post(url, json=payload)
                resp.raise_for_status()
                data = resp.json()
                return data["candidates"][0]["content"]["parts"][0]["text"].strip()
        except Exception as exc:
            raise LLMProviderError(f"Gemini request failed: {exc}") from exc


class AnthropicProvider(LLMProvider):
    """Provider for Anthropic Messages API."""

    def is_available(self) -> bool:
        return bool(self.config.resolved_api_key())

    def complete_text(self, prompt: str, system_prompt: str = ANTI_FABRICATION_SYSTEM_PROMPT) -> str:
        api_key = self.config.resolved_api_key()
        if not api_key:
            raise LLMProviderError("Anthropic API key is missing. Set ANTHROPIC_API_KEY or configure llm.api_key.")
        base_url = (self.config.resolved_base_url() or "https://api.anthropic.com/v1").rstrip("/")
        url = f"{base_url}/messages"
        payload = {
            "model": self.config.resolved_model(),
            "max_tokens": self.config.max_tokens,
            "temperature": self.config.temperature,
            "system": system_prompt,
            "messages": [{"role": "user", "content": prompt}],
        }
        try:
            with httpx.Client(timeout=self.config.timeout_seconds) as client:
                resp = client.post(
                    url,
                    headers={
                        "x-api-key": api_key,
                        "anthropic-version": "2023-06-01",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
                resp.raise_for_status()
                data = resp.json()
                return data["content"][0]["text"].strip()
        except Exception as exc:
            raise LLMProviderError(f"Anthropic request failed: {exc}") from exc


class OllamaProvider(LLMProvider):
    """Provider for locally hosted models via Ollama."""

    def is_available(self) -> bool:
        base_url = (self.config.resolved_base_url() or "http://localhost:11434").rstrip("/")
        try:
            with httpx.Client(timeout=2.5) as client:
                resp = client.get(f"{base_url}/api/tags")
                return resp.status_code == 200
        except Exception:
            return False

    def complete_text(self, prompt: str, system_prompt: str = ANTI_FABRICATION_SYSTEM_PROMPT) -> str:
        base_url = (self.config.resolved_base_url() or "http://localhost:11434").rstrip("/")
        url = f"{base_url}/api/chat"
        payload = {
            "model": self.config.resolved_model(),
            "stream": False,
            "options": {"temperature": self.config.temperature},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
        }
        try:
            with httpx.Client(timeout=self.config.timeout_seconds) as client:
                resp = client.post(url, json=payload)
                resp.raise_for_status()
                data = resp.json()
                return data["message"]["content"].strip()
        except Exception as exc:
            raise LLMProviderError(f"Ollama request failed: {exc}") from exc


class HuggingFaceLocalProvider(LLMProvider):
    """Local offline Hugging Face Transformers pipeline provider (no remote API calls)."""

    def is_available(self) -> bool:
        return bool(self.config.model)

    def complete_text(self, prompt: str, system_prompt: str = ANTI_FABRICATION_SYSTEM_PROMPT) -> str:
        try:
            from transformers import pipeline  # type: ignore

            pipe = pipeline("text-generation", model=self.config.resolved_model(), local_files_only=True)
            full = f"{system_prompt}\n\n{prompt}"
            out = pipe(full, max_new_tokens=min(self.config.max_tokens, 512), do_sample=False)
            return str(out[0]["generated_text"])[len(full):].strip()
        except Exception as exc:
            raise LLMProviderError(f"HuggingFace local inference failed: {exc}") from exc


class LlamaCppProvider(LLMProvider):
    """Local GGUF inference via llama-cpp-python or llama.cpp server."""

    def is_available(self) -> bool:
        return bool(self.config.model or self.config.base_url)

    def complete_text(self, prompt: str, system_prompt: str = ANTI_FABRICATION_SYSTEM_PROMPT) -> str:
        if self.config.base_url:
            # llama.cpp OpenAI-compatible server endpoint
            url = self.config.base_url.rstrip("/") + "/v1/chat/completions"
            payload = {
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": prompt},
                ],
                "temperature": self.config.temperature,
                "max_tokens": self.config.max_tokens,
            }
            with httpx.Client(timeout=self.config.timeout_seconds) as client:
                resp = client.post(url, json=payload)
                resp.raise_for_status()
                return resp.json()["choices"][0]["message"]["content"].strip()
        try:
            from llama_cpp import Llama  # type: ignore

            llm = Llama(model_path=self.config.model, n_ctx=4096)
            res = llm.create_chat_completion(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": prompt},
                ],
                max_tokens=min(self.config.max_tokens, 1024),
                temperature=self.config.temperature,
            )
            return str(res["choices"][0]["message"]["content"]).strip()
        except Exception as exc:
            raise LLMProviderError(f"llama.cpp local inference failed: {exc}") from exc


def create_llm_provider(config: Optional[LLMConfig] = None) -> LLMProvider:
    """Instantiate the configured LLM provider, safely defaulting to offline mode."""
    cfg = config or LLMConfig()
    if getattr(cfg, "local_only", False) and cfg.provider in ("openai", "gemini", "anthropic"):
        logger.info("Privacy local_only mode enabled; blocking cloud LLM '%s' and using offline mode.", cfg.provider)
        return OfflineDeterministicProvider(cfg)
    mapping: dict[str, type[LLMProvider]] = {
        "none": OfflineDeterministicProvider,
        "openai": OpenAICompatibleProvider,
        "gemini": GeminiProvider,
        "anthropic": AnthropicProvider,
        "ollama": OllamaProvider,
        "huggingface": HuggingFaceLocalProvider,
        "llamacpp": LlamaCppProvider,
    }
    cls = mapping.get(cfg.provider, OfflineDeterministicProvider)
    return cls(cfg)
