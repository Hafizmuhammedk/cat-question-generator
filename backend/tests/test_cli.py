import json

import pytest
from typer.testing import CliRunner

from qgen import cli, config
from tests.test_pipeline import FakeBank, scripted

runner = CliRunner()


@pytest.fixture
def env(monkeypatch, tmp_path):
    for name in ("GOOGLE_API_KEY", "OPENAI_API_KEY", "LLM_PROVIDER", "LANGFUSE_PUBLIC_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("QGEN_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "load_dotenv", lambda *a, **k: None)  # ignore a real .env
    return monkeypatch


def test_doctor_reports_key_presence_but_never_the_key(env):
    env.setenv("GOOGLE_API_KEY", "AIza-not-a-real-key-123")
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 0
    assert "GOOGLE_API_KEY is set" in result.output
    assert "AIza-not-a-real-key-123" not in result.output
    assert "not built" in result.output


def test_generate_without_a_key_explains_where_to_get_one(env, tmp_path):
    (tmp_path / "chroma").mkdir()
    result = runner.invoke(cli.app, ["generate", "--n", "1"])
    assert result.exit_code == 1
    assert "aistudio.google.com" in result.output


def test_bad_provider_is_a_clean_error(env):
    env.setenv("LLM_PROVIDER", "claude")
    result = runner.invoke(cli.app, ["doctor"])
    assert result.exit_code == 1
    assert "LLM_PROVIDER" in result.output


def test_generate_then_validate_round_trip(env, tmp_path):
    env.setattr(cli, "_llm", lambda settings: scripted())
    env.setattr(cli, "_index", lambda settings: FakeBank())
    batch = tmp_path / "batch.jsonl"

    result = runner.invoke(cli.app, ["generate", "--n", "2", "--seed", "1", "--out", str(batch)])
    assert result.exit_code == 0, result.output
    records = [json.loads(line) for line in batch.read_text().splitlines()]
    assert len(records) == 2
    assert all(r["question"] and r["report"]["decision"] for r in records)

    result = runner.invoke(cli.app, ["validate", str(batch)])
    assert result.exit_code == 0, result.output
    revalidated = batch.with_name("batch.revalidated.jsonl").read_text().splitlines()
    assert len(revalidated) == 2
