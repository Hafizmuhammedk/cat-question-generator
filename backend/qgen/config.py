"""Settings, read from environment variables (and `.env` at the repo root).

API keys are never stored on the Settings object. The LangChain integrations
read GOOGLE_API_KEY / OPENAI_API_KEY from the environment themselves, so the
keys can't end up in a repr, a log line or a cache file.
"""

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = REPO_ROOT / "backend" / "var"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
# Free-tier Gemini quotas are small; 8/min stays under them with room to spare.
DEFAULT_REQUESTS_PER_MINUTE = 4.0  # Gemini free tier allows 5 per model

Provider = Literal["gemini", "openai"]


class ConfigError(RuntimeError):
    """A setting is missing or invalid. The message says how to fix it."""


@dataclass(frozen=True)
class Settings:
    provider: Provider
    model: str
    openai_base_url: str | None
    requests_per_minute: float
    data_dir: Path
    langfuse_enabled: bool

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "llm_cache"

    @property
    def chroma_dir(self) -> Path:
        return self.data_dir / "chroma"

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    if env is None:
        load_dotenv(REPO_ROOT / ".env", override=False)
        env = os.environ

    provider = env.get("LLM_PROVIDER", "gemini").strip().lower()
    if provider == "gemini":
        model = env.get("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL
    elif provider == "openai":
        model = env.get("OPENAI_MODEL", "")
        if not model:
            raise ConfigError(
                "LLM_PROVIDER=openai needs OPENAI_MODEL (and OPENAI_BASE_URL for "
                "OpenAI-compatible services such as OpenRouter or Groq)."
            )
    else:
        raise ConfigError(f"LLM_PROVIDER must be 'gemini' or 'openai', got {provider!r}.")

    return Settings(
        provider=provider,
        model=model,
        openai_base_url=env.get("OPENAI_BASE_URL") or None,
        requests_per_minute=_positive_float(env, "LLM_REQUESTS_PER_MINUTE"),
        data_dir=Path(env.get("QGEN_DATA_DIR") or DEFAULT_DATA_DIR),
        langfuse_enabled=bool(env.get("LANGFUSE_PUBLIC_KEY") and env.get("LANGFUSE_SECRET_KEY")),
    )


def _positive_float(env: Mapping[str, str], name: str) -> float:
    raw = env.get(name, str(DEFAULT_REQUESTS_PER_MINUTE))
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number, got {raw!r}.") from exc
    if not math.isfinite(value) or value <= 0:
        raise ConfigError(f"{name} must be greater than 0, got {value}.")
    return value
