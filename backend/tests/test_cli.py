import json

import pytest
from typer.testing import CliRunner

from qgen import cli, config, pipeline
from qgen.llm import QuotaExhaustedError
from qgen.validate.judges import ExplanationVerdict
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


def _fake_backends(env):
    env.setattr(cli, "_llm", lambda settings: scripted())
    env.setattr(cli, "_index", lambda settings: FakeBank())


def test_validate_refuses_to_overwrite_its_input(env, tmp_path):
    _fake_backends(env)
    batch = tmp_path / "batch.jsonl"
    batch.write_text('{"question": null}\n')
    result = runner.invoke(cli.app, ["validate", str(batch), "--out", str(batch)])
    assert result.exit_code == 1
    assert batch.read_text() == '{"question": null}\n'


def test_validate_skips_bad_lines_and_keeps_going(env, tmp_path):
    _fake_backends(env)
    batch = tmp_path / "batch.jsonl"
    runner.invoke(cli.app, ["generate", "--n", "1", "--out", str(batch)])
    good = batch.read_text().strip()
    batch.write_text(f"{{not json\n\n{good}\n" + '{"question": {"id": 1}}\n')
    result = runner.invoke(cli.app, ["validate", str(batch)])
    assert result.exit_code == 0, result.output
    assert len(batch.with_name("batch.revalidated.jsonl").read_text().splitlines()) == 1


def test_run_that_dies_midway_keeps_the_previous_batch(env, tmp_path):
    _fake_backends(env)
    batch = tmp_path / "batch.jsonl"
    batch.write_text("earlier finished batch\n")
    real_run_batch = pipeline.run_batch

    def dies_after_one(*args, **kwargs):
        yield next(real_run_batch(*args, **kwargs))
        raise KeyboardInterrupt

    env.setattr(pipeline, "run_batch", dies_after_one)
    runner.invoke(cli.app, ["generate", "--n", "2", "--out", str(batch)])
    assert batch.read_text() == "earlier finished batch\n"
    assert len(batch.with_name("batch.jsonl.part").read_text().splitlines()) == 1


def test_quota_stop_says_how_to_resume(env, tmp_path):
    def quota(prompt):
        raise QuotaExhaustedError("daily quota used up")

    env.setattr(cli, "_llm", lambda settings: scripted({ExplanationVerdict: quota}))
    env.setattr(cli, "_index", lambda settings: FakeBank())
    batch = tmp_path / "batch.jsonl"
    result = runner.invoke(cli.app, ["generate", "--n", "3", "--out", str(batch)])
    assert result.exit_code == 1
    assert "daily quota" in result.output and "cached" in result.output
    records = [json.loads(line) for line in batch.read_text().splitlines()]
    assert len(records) < 3  # stopped early
    assert "quota" in records[-1]["error"] and records[-1]["question"]  # work kept


def test_load_puts_a_batch_in_the_review_database(env, tmp_path):
    _fake_backends(env)
    batch = tmp_path / "batch.jsonl"
    runner.invoke(cli.app, ["generate", "--n", "2", "--out", str(batch)])
    first = runner.invoke(cli.app, ["load", str(batch)])
    again = runner.invoke(cli.app, ["load", str(batch)])
    assert first.exit_code == 0 and "loaded 2 questions" in first.output
    assert "loaded 2 questions" in again.output  # repeatable, no duplicates
    from qgen.store import Store

    assert Store(tmp_path / "qgen.db").list_questions().total == 2


def test_eval_writes_results_and_reads_human_labels(env, tmp_path):
    from qgen.schemas import Difficulty, ReasonCode, ReviewAction, ReviewIn
    from qgen.store import Store
    from tests.test_eval_run import FakeIndex
    from tests.test_eval_run import llm as eval_llm

    _fake_backends(env)
    batch = tmp_path / "batch.jsonl"
    runner.invoke(cli.app, ["generate", "--n", "2", "--seed", "1", "--out", str(batch)])
    runner.invoke(cli.app, ["load", str(batch)])
    store = Store(tmp_path / "qgen.db")
    first = store.list_questions().items[0].id
    store.add_review(
        first,
        ReviewIn(
            action=ReviewAction.APPROVE,
            reason=ReasonCode.OK,
            key_correct=True,
            ambiguous=False,
            true_difficulty=Difficulty.EASY,
            explanation_score=4,
        ),
    )

    env.setattr(cli, "_llm", lambda settings: eval_llm())
    env.setattr(cli, "_index", lambda settings: FakeIndex(reference={"aqua-1": "A train 120 m."}))
    out = tmp_path / "samples"
    result = runner.invoke(
        cli.app, ["eval", str(batch), "--out-dir", str(out), "--references", "1"]
    )
    assert result.exit_code == 0, result.output
    results = json.loads((out / "eval_results.json").read_text())
    assert results["human"]["labelled"] == 1
    assert "## Seeded faults" in (out / "eval_summary.md").read_text()
