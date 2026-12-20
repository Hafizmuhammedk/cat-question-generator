import pytest
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from qgen.config import DEFAULT_GEMINI_MODEL, ConfigError, load_settings
from qgen.llm import CachedLLM, LangChainLLM, LLMError, QuotaExhaustedError, build_llm


class Answer(BaseModel):
    value: int


class CountingLLM:
    name = "counting:test"

    def __init__(self):
        self.calls = 0

    def generate(self, prompt, schema, *, temperature=0.0):
        self.calls += 1
        return schema(value=len(prompt))


def settings(tmp_path, **env):
    return load_settings({"QGEN_DATA_DIR": str(tmp_path), **env})


# --- settings ---


def test_defaults_to_gemini(tmp_path):
    s = settings(tmp_path)
    assert s.provider == "gemini"
    assert s.model == DEFAULT_GEMINI_MODEL
    assert s.cache_dir == tmp_path / "llm_cache"
    assert not s.langfuse_enabled


def test_openai_needs_an_explicit_model(tmp_path):
    with pytest.raises(ConfigError, match="OPENAI_MODEL"):
        settings(tmp_path, LLM_PROVIDER="openai")
    s = settings(tmp_path, LLM_PROVIDER="openai", OPENAI_MODEL="m", OPENAI_BASE_URL="http://x")
    assert (s.model, s.openai_base_url) == ("m", "http://x")


@pytest.mark.parametrize(
    "env",
    [
        {"LLM_PROVIDER": "claude"},
        {"LLM_REQUESTS_PER_MINUTE": "0"},
        {"LLM_REQUESTS_PER_MINUTE": "x"},
        {"LLM_REQUESTS_PER_MINUTE": "nan"},
        {"LLM_REQUESTS_PER_MINUTE": "inf"},
    ],
)
def test_bad_settings_fail_with_a_clear_error(tmp_path, env):
    with pytest.raises(ConfigError):
        settings(tmp_path, **env)


def test_langfuse_turns_on_only_with_both_keys(tmp_path):
    assert not settings(tmp_path, LANGFUSE_PUBLIC_KEY="pk").langfuse_enabled
    assert settings(tmp_path, LANGFUSE_PUBLIC_KEY="pk", LANGFUSE_SECRET_KEY="sk").langfuse_enabled


def test_build_llm_explains_where_to_get_a_missing_key(tmp_path):
    with pytest.raises(ConfigError, match="aistudio"):
        build_llm(settings(tmp_path), env={})


def test_build_llm_does_not_touch_the_network(tmp_path):
    llm = build_llm(settings(tmp_path), env={"GOOGLE_API_KEY": "test-key"})
    assert llm.name == f"gemini:{DEFAULT_GEMINI_MODEL}"


def test_cache_namespace_separates_openai_compatible_endpoints(tmp_path):
    def named(base_url):
        s = settings(tmp_path, LLM_PROVIDER="openai", OPENAI_MODEL="m", OPENAI_BASE_URL=base_url)
        return build_llm(s, env={"OPENAI_API_KEY": "test-key"}).name

    assert named("https://openrouter.ai/api/v1") != named("https://api.groq.com/openai/v1")


# --- cache ---


def test_cache_returns_stored_result_without_calling_the_model(tmp_path):
    inner = CountingLLM()
    llm = CachedLLM(inner, tmp_path)
    first = llm.generate("abc", Answer)
    second = CachedLLM(inner, tmp_path).generate("abc", Answer)
    assert first == second == Answer(value=3)
    assert inner.calls == 1


def test_cache_key_includes_prompt_and_temperature(tmp_path):
    inner = CountingLLM()
    llm = CachedLLM(inner, tmp_path)
    llm.generate("abc", Answer)
    llm.generate("abcd", Answer)
    llm.generate("abc", Answer, temperature=0.7)
    assert inner.calls == 3


def test_corrupt_cache_entry_is_regenerated(tmp_path):
    inner = CountingLLM()
    llm = CachedLLM(inner, tmp_path)
    llm.generate("abc", Answer)
    for entry in tmp_path.rglob("*.json"):
        entry.write_text("{not json")
    assert llm.generate("abc", Answer) == Answer(value=3)
    assert inner.calls == 2


# --- LangChain adapter ---


class StubChatModel:
    def __init__(self, output):
        self.output = output

    def with_structured_output(self, schema):
        return RunnableLambda(lambda _prompt: self.output)


def test_adapter_validates_dict_output_into_the_schema():
    llm = LangChainLLM("stub:model", lambda _t: StubChatModel({"value": 7}))
    assert llm.generate("p", Answer) == Answer(value=7)


def test_adapter_raises_when_the_model_returns_nothing_usable():
    llm = LangChainLLM("stub:model", lambda _t: StubChatModel(None), max_attempts=1)
    with pytest.raises(LLMError):
        llm.generate("p", Answer)


class FailingChatModel:
    """Raises the scripted errors in order, then returns the value."""

    def __init__(self, errors, value=7):
        self.errors = list(errors)
        self.calls = 0
        self.value = value

    def with_structured_output(self, schema):
        def call(_prompt):
            self.calls += 1
            if self.errors:
                raise self.errors.pop(0)
            return {"value": self.value}

        return RunnableLambda(call)


DAILY = RuntimeError(
    "429 RESOURCE_EXHAUSTED. quotaId: 'GenerateRequestsPerDayPerProjectPerModel-FreeTier'"
)
PER_MINUTE = RuntimeError(
    "429 RESOURCE_EXHAUSTED. quotaId: 'GenerateRequestsPerMinutePerProjectPerModel-FreeTier'"
)


def adapter(model, attempts=4):
    return LangChainLLM(
        "stub:model", lambda _t: model, max_attempts=attempts, sleep=lambda _s: None
    )


def test_daily_quota_stops_at_once_without_retrying():
    model = FailingChatModel([DAILY, DAILY, DAILY])
    with pytest.raises(QuotaExhaustedError, match="daily"):
        adapter(model).generate("p", Answer)
    assert model.calls == 1


def test_transient_errors_are_retried():
    model = FailingChatModel([PER_MINUTE, RuntimeError("503 UNAVAILABLE")])
    assert adapter(model).generate("p", Answer) == Answer(value=7)
    assert model.calls == 3


def test_retries_give_up_with_the_last_error():
    model = FailingChatModel([RuntimeError("503")] * 5)
    with pytest.raises(RuntimeError, match="503"):
        adapter(model, attempts=3).generate("p", Answer)
    assert model.calls == 3
