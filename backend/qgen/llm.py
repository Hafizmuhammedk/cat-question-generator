"""One small interface for every LLM call: prompt in, validated Pydantic object out.

Everything else in the package depends on `StructuredLLM`, not on LangChain or
a provider, so tests use a scripted fake and switching Gemini <-> OpenAI is a
config change. Layers, outermost first:

    CachedLLM     disk cache keyed by (model, schema, temperature, prompt)
    LangChainLLM  with_structured_output + retries + shared rate limiter
    chat model    ChatGoogleGenerativeAI or ChatOpenAI

The cache matters on the free tier. Re-running the eval doesn't spend quota,
and results are reproducible.
"""

import hashlib
import json
import logging
import os
import re
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol, TypeVar

from langchain_core.rate_limiters import InMemoryRateLimiter
from pydantic import BaseModel, ValidationError

from qgen.config import ConfigError, Settings

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)
DEFAULT_MAX_ATTEMPTS = 4
REQUEST_TIMEOUT_S = 120

_KEY_HELP = {
    "gemini": "GOOGLE_API_KEY is not set. Get a free key at https://aistudio.google.com/apikey "
    "and put it in .env.",
    "openai": "OPENAI_API_KEY is not set. Add it to .env (for OpenRouter, Groq and other "
    "OpenAI-compatible services, also set OPENAI_BASE_URL).",
}
_KEY_ENV = {"gemini": "GOOGLE_API_KEY", "openai": "OPENAI_API_KEY"}


class LLMError(RuntimeError):
    """The model did not return a usable structured answer."""


class QuotaExhaustedError(LLMError):
    """The provider's daily quota is used up. Retrying before it resets is pointless."""


# Gemini names the quota it refused, e.g. GenerateRequestsPerDayPerProjectPerModel-FreeTier.
_DAILY_QUOTA = re.compile(r"per\s*day|daily", re.IGNORECASE)
_RATE_LIMITED = re.compile(r"429|RESOURCE_EXHAUSTED|rate.?limit", re.IGNORECASE)
MAX_BACKOFF_S = 30.0


def _is_daily_quota(error: Exception) -> bool:
    text = f"{type(error).__name__} {error}"
    return bool(_RATE_LIMITED.search(text) and _DAILY_QUOTA.search(text))


class StructuredLLM(Protocol):
    @property
    def name(self) -> str: ...

    def generate(self, prompt: str, schema: type[T], *, temperature: float = 0.0) -> T: ...


class LangChainLLM:
    def __init__(
        self,
        name: str,
        chat_factory: Callable[[float], Any],
        callbacks: Sequence[Any] = (),
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.name = name
        self._sleep = sleep
        self._chat_factory = chat_factory
        self._callbacks = list(callbacks)
        self._max_attempts = max_attempts
        self._models: dict[float, Any] = {}

    def generate(self, prompt: str, schema: type[T], *, temperature: float = 0.0) -> T:
        runnable = self._chat_model(temperature).with_structured_output(schema)
        result = self._invoke_with_retry(runnable, prompt, schema.__name__)
        if isinstance(result, schema):
            return result
        if result is None:
            raise LLMError(f"{self.name} returned no {schema.__name__}")
        try:
            return schema.model_validate(result)
        except ValidationError as exc:
            raise LLMError(f"{self.name} returned an invalid {schema.__name__}: {exc}") from exc

    def _invoke_with_retry(self, runnable: Any, prompt: str, run_name: str) -> Any:
        """Back off and retry transient failures (per-minute limits, 5xx, timeouts).

        A used-up daily quota is not transient: it won't reset for hours, so it is
        raised at once instead of being retried. The first real batch retried it
        169 times across 27 questions before giving up.
        """
        config = {"callbacks": self._callbacks, "run_name": run_name}
        for attempt in range(1, self._max_attempts + 1):
            try:
                return runnable.invoke(prompt, config=config)
            except Exception as error:
                if _is_daily_quota(error):
                    raise QuotaExhaustedError(
                        f"{self.name}: daily quota used up ({str(error)[:200]})"
                    ) from error
                if attempt == self._max_attempts:
                    raise
                delay = min(2.0**attempt, MAX_BACKOFF_S)
                log.warning(
                    "%s attempt %d failed (%s); retrying in %gs",
                    self.name,
                    attempt,
                    str(error)[:120],
                    delay,
                )
                self._sleep(delay)
        raise AssertionError("unreachable")

    def _chat_model(self, temperature: float) -> Any:
        if temperature not in self._models:
            self._models[temperature] = self._chat_factory(temperature)
        return self._models[temperature]


class CachedLLM:
    def __init__(self, inner: StructuredLLM, cache_dir: Path):
        self._inner = inner
        self._cache_dir = cache_dir

    @property
    def name(self) -> str:
        return self._inner.name

    def generate(self, prompt: str, schema: type[T], *, temperature: float = 0.0) -> T:
        path = self._path(prompt, schema, temperature)
        if path.exists():
            try:
                return schema.model_validate_json(path.read_text())
            except ValidationError:
                log.warning("Ignoring unreadable cache entry %s", path.name)

        result = self._inner.generate(prompt, schema, temperature=temperature)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(result.model_dump_json())
        tmp.replace(path)  # atomic, so a crash never leaves half a file behind
        return result

    def _path(self, prompt: str, schema: type[BaseModel], temperature: float) -> Path:
        material = json.dumps(
            {
                "model": self.name,
                "schema": schema.__name__,
                "json_schema": schema.model_json_schema(),
                "temperature": temperature,
                "prompt": prompt,
            },
            sort_keys=True,
        )
        key = hashlib.sha256(material.encode()).hexdigest()
        return self._cache_dir / key[:2] / f"{key}.json"


def build_llm(settings: Settings, env: Mapping[str, str] | None = None) -> StructuredLLM:
    env = os.environ if env is None else env
    if not env.get(_KEY_ENV[settings.provider]):
        raise ConfigError(_KEY_HELP[settings.provider])

    limiter = InMemoryRateLimiter(
        requests_per_second=settings.requests_per_minute / 60,
        check_every_n_seconds=0.1,
        max_bucket_size=1,
    )
    api_key = env[_KEY_ENV[settings.provider]]

    if settings.provider == "gemini":

        def factory(temperature: float) -> Any:
            from langchain_google_genai import ChatGoogleGenerativeAI

            return ChatGoogleGenerativeAI(
                model=settings.model,
                temperature=temperature,
                google_api_key=api_key,
                max_retries=2,
                timeout=REQUEST_TIMEOUT_S,
                rate_limiter=limiter,
            )
    else:

        def factory(temperature: float) -> Any:
            from langchain_openai import ChatOpenAI

            return ChatOpenAI(
                model=settings.model,
                temperature=temperature,
                api_key=api_key,
                base_url=settings.openai_base_url,
                max_retries=2,
                timeout=REQUEST_TIMEOUT_S,
                rate_limiter=limiter,
            )

    inner = LangChainLLM(_model_label(settings), factory, callbacks=_tracing_callbacks(settings))
    return CachedLLM(inner, settings.cache_dir)


def _model_label(settings: Settings) -> str:
    """Also the cache namespace, so two endpoints serving the same model name don't share."""
    if settings.openai_base_url and settings.provider == "openai":
        return f"openai@{settings.openai_base_url}:{settings.model}"
    return f"{settings.provider}:{settings.model}"


def _tracing_callbacks(settings: Settings) -> list[Any]:
    if not settings.langfuse_enabled:
        return []
    from langfuse.langchain import CallbackHandler  # reads LANGFUSE_* from the env

    return [CallbackHandler()]
