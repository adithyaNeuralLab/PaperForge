"""Configuration management for PaperForge AI."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal, Optional

import yaml
from pydantic import BaseModel, Field

from paperforge.utils.exceptions import ConfigurationError


DEFAULT_CONFIG_DIR = Path.home() / ".paperforge"
DEFAULT_CONFIG_PATH = DEFAULT_CONFIG_DIR / "config.yaml"


class LLMConfig(BaseModel):
    """Provider-independent LLM configuration."""

    provider: Literal["none", "openai", "gemini", "anthropic", "ollama", "huggingface", "llamacpp"] = "none"
    model: str = ""
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    local_only: bool = False
    temperature: float = Field(default=0.1, ge=0.0, le=1.5)
    max_tokens: int = Field(default=4096, ge=256, le=32768)
    timeout_seconds: float = Field(default=60.0, gt=0.0)

    def resolved_api_key(self) -> Optional[str]:
        """Resolve API key from explicit config or standard environment variables."""
        if self.api_key:
            return self.api_key
        env_map = {
            "openai": "OPENAI_API_KEY",
            "gemini": "GEMINI_API_KEY",
            "anthropic": "ANTHROPIC_API_KEY",
        }
        env_var = env_map.get(self.provider)
        if env_var:
            return os.environ.get(env_var)
        return None

    def resolved_model(self) -> str:
        """Return configured model or sensible default per provider."""
        if self.model:
            return self.model
        defaults = {
            "none": "offline-heuristic",
            "openai": "gpt-4o-mini",
            "gemini": "gemini-2.0-flash",
            "anthropic": "claude-3-5-sonnet-latest",
            "ollama": "llama3.1",
        }
        return defaults.get(self.provider, "offline-heuristic")

    def resolved_base_url(self) -> Optional[str]:
        """Return configured base URL or provider default."""
        if self.base_url:
            return self.base_url
        defaults = {
            "openai": os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            "gemini": "https://generativelanguage.googleapis.com/v1beta",
            "anthropic": "https://api.anthropic.com/v1",
            "ollama": os.environ.get("OLLAMA_HOST", "http://localhost:11434"),
        }
        return defaults.get(self.provider)


class EmbeddingConfig(BaseModel):
    """Embedding backend configuration for semantic similarity & deduplication."""

    backend: Literal["auto", "tfidf", "sentence-transformers"] = "auto"
    model_name: str = "all-MiniLM-L6-v2"
    similarity_duplicate_threshold: float = Field(default=0.88, ge=0.5, le=1.0)
    similarity_redundant_threshold: float = Field(default=0.72, ge=0.4, le=1.0)


class ProcessingConfig(BaseModel):
    """Chunking, enhancement, and conversion behavior configuration."""

    chunk_char_limit: int = Field(default=6000, ge=1000, le=50000)
    enable_academic_rewriting: bool = True
    enable_deduplication: bool = True
    prefer_pandoc_when_available: bool = False
    compile_pdf_when_available: bool = True
    fallback_pdf_renderer: bool = True


class PaperForgeConfig(BaseModel):
    """Root application configuration."""

    llm: LLMConfig = Field(default_factory=LLMConfig)
    embeddings: EmbeddingConfig = Field(default_factory=EmbeddingConfig)
    processing: ProcessingConfig = Field(default_factory=ProcessingConfig)
    default_template: str = "ieee-conference"
    log_level: str = "INFO"

    @classmethod
    def load(cls, config_path: Optional[str | Path] = None) -> "PaperForgeConfig":
        """Load configuration from YAML file (if present) merged with environment variables."""
        data: dict[str, Any] = {}
        candidate = Path(config_path) if config_path else Path(
            os.environ.get("PAPERFORGE_CONFIG", str(DEFAULT_CONFIG_PATH))
        )
        if candidate.exists():
            try:
                loaded = yaml.safe_load(candidate.read_text(encoding="utf-8")) or {}
                if not isinstance(loaded, dict):
                    raise ConfigurationError(f"Config file {candidate} must contain a YAML mapping.")
                data = loaded
            except yaml.YAMLError as exc:
                raise ConfigurationError(f"Invalid YAML in {candidate}: {exc}") from exc

        cfg = cls.model_validate(data)

        # Environment overrides (never store secrets in YAML if env vars are provided)
        env_provider = os.environ.get("PAPERFORGE_LLM_PROVIDER")
        if env_provider:
            cfg.llm.provider = env_provider  # type: ignore[assignment]
        env_model = os.environ.get("PAPERFORGE_LLM_MODEL")
        if env_model:
            cfg.llm.model = env_model
        env_base_url = os.environ.get("PAPERFORGE_LLM_BASE_URL")
        if env_base_url:
            cfg.llm.base_url = env_base_url
        env_template = os.environ.get("PAPERFORGE_DEFAULT_TEMPLATE")
        if env_template:
            cfg.default_template = env_template
        return cfg

    def save(self, config_path: Optional[str | Path] = None, strip_secrets: bool = True) -> Path:
        """Persist configuration to YAML without accidentally writing raw API keys unless requested."""
        target = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
        target.parent.mkdir(parents=True, exist_ok=True)
        dump = self.model_dump(mode="json")
        if strip_secrets and "llm" in dump:
            dump["llm"]["api_key"] = None
        target.write_text(yaml.safe_dump(dump, sort_keys=False), encoding="utf-8")
        return target
