"""Command line: qgen doctor | ingest | generate | validate.

Batches are written as JSON Lines, one outcome per line, so a run that dies
halfway still leaves every finished question on disk.
"""

import json
import logging
import os
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import typer

from qgen.config import REPO_ROOT, ConfigError, Settings, load_settings
from qgen.pipeline import Outcome

if TYPE_CHECKING:
    from qgen.store import Store

app = typer.Typer(help="Generate and validate CAT Quant questions.", no_args_is_help=True)

_KEY_ENV = {"gemini": "GOOGLE_API_KEY", "openai": "OPENAI_API_KEY"}


@app.callback()
def main(verbose: Annotated[bool, typer.Option("--verbose", "-v")] = False) -> None:
    logging.basicConfig(
        level=logging.INFO if verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )


@app.command()
def doctor() -> None:
    """Check configuration without calling the LLM. Never prints key values."""
    from qgen.validate.sandbox import sandbox_backend

    settings = _settings()
    key_env = _KEY_ENV[settings.provider]
    backend = sandbox_backend()
    rows = [
        ("provider", f"{settings.provider} ({settings.model})"),
        ("api key", f"{key_env} is {'set' if os.environ.get(key_env) else 'MISSING'}"),
        ("base url", settings.openai_base_url or "-"),
        ("rate limit", f"{settings.requests_per_minute:g} requests/minute"),
        ("tracing", "langfuse" if settings.langfuse_enabled else "off"),
        ("sandbox", backend or "NONE: solution code will be refused"),
        ("data dir", str(settings.data_dir)),
        ("index", _index_summary(settings)),
    ]
    for name, value in rows:
        typer.echo(f"{name:<11} {value}")


@app.command()
def ingest(
    train_limit: Annotated[int, typer.Option(help="AQuA train records to index.")] = 3000,
) -> None:
    """Download AQuA-RAT and index it with the concept notes into Chroma."""
    from qgen.corpus.ingest import (
        fetch_aqua_split,
        index_reference,
        load_concept_notes,
        read_aqua_records,
    )

    settings = _settings()
    items = []
    for split, limit in (("test", None), ("dev", None), ("train", train_limit)):
        path = fetch_aqua_split(settings.raw_dir, split, limit)
        records = read_aqua_records(path, split, limit)
        typer.echo(f"AQuA {split}: {len(records)} records")
        items.extend(records)
    notes = load_concept_notes()
    count = index_reference(settings.chroma_dir, _embeddings(settings), items, notes)
    typer.echo(f"indexed {count} documents ({len(notes)} concept notes) in {settings.chroma_dir}")


@app.command()
def generate(
    n: Annotated[int, typer.Option(min=1, max=200, help="How many questions.")] = 30,
    seed: Annotated[int, typer.Option(help="Seed for the topic and difficulty plan.")] = 7,
    out: Annotated[Path | None, typer.Option(help="JSONL output path.")] = None,
) -> None:
    """Plan a balanced batch, generate every question, and validate each one."""
    from qgen.generate import plan_specs
    from qgen.pipeline import run_batch

    settings = _settings()
    llm = _llm(settings)
    index = _index(settings)
    out = out or settings.data_dir / "runs" / f"batch-n{n}-seed{seed}.jsonl"
    _write_outcomes(out, run_batch(plan_specs(n, seed), llm, index))


@app.command()
def validate(
    source: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    out: Annotated[Path | None, typer.Option(help="JSONL output path.")] = None,
) -> None:
    """Re-run every check on questions from an earlier batch file."""
    from qgen.pipeline import validate_question
    from qgen.schemas import GeneratedQuestion

    settings = _settings()
    llm = _llm(settings)
    index = _index(settings)
    out = out or source.with_name(f"{source.stem}.revalidated.jsonl")
    if out.resolve() == source.resolve():
        _exit("--out must be a different file from the batch being validated.")
    lines = source.read_text(encoding="utf-8").splitlines()

    def outcomes() -> Iterable[Outcome]:
        for number, line in enumerate(lines, start=1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
                if not record.get("question"):
                    continue
                question = GeneratedQuestion.model_validate(record["question"])
            except (ValueError, AttributeError) as error:  # JSON and pydantic errors
                typer.secho(f"skipping line {number}: {str(error)[:200]}", fg="yellow", err=True)
                continue
            report = validate_question(question, llm, index)
            yield Outcome(spec=question.spec, question=question, report=report)

    _write_outcomes(out, outcomes())


@app.command("eval")
def evaluate_batch(
    source: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    out_dir: Annotated[Path, typer.Option(help="Where results go.")] = REPO_ROOT / "samples",
    references: Annotated[int, typer.Option(min=1, max=500, help="AQuA problems to probe.")] = 20,
) -> None:
    """Seeded faults, duplicate probes and agreement with human labels, for one batch."""
    from qgen.eval.report import render
    from qgen.eval.run import evaluate
    from qgen.llm import QuotaExhaustedError

    settings = _settings()
    batch = _read_validated(source)
    labelled = _labelled(settings, batch)
    try:
        results = evaluate(
            batch,
            _llm(settings),
            _index(settings),
            labelled,
            n_reference=references,
            progress=typer.echo,
        )
    except QuotaExhaustedError as error:
        _exit(f"{error}\nFinished calls are cached; rerun the same command later to carry on.")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "eval_results.json").write_text(json.dumps(results, indent=2) + "\n")
    (out_dir / "eval_summary.md").write_text(render(results))
    typer.echo(
        f"wrote {out_dir / 'eval_results.json'} and eval_summary.md ({len(labelled)} labelled)"
    )


@app.command()
def export(
    source: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    out_dir: Annotated[Path, typer.Option(help="Where the samples go.")] = REPO_ROOT / "samples",
) -> None:
    """Copy a validated batch into samples/ as questions.jsonl plus a readable questions.md."""
    from qgen.export import render_questions

    batch = _read_validated(source)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "questions.jsonl").write_text(source.read_text(encoding="utf-8"))
    (out_dir / "questions.md").write_text(render_questions(batch))
    typer.echo(f"wrote {len(batch)} questions to {out_dir}")


def _read_validated(source: Path) -> list:
    from qgen.schemas import GeneratedQuestion, ValidationReport

    batch = []
    for line in source.read_text(encoding="utf-8").splitlines():
        record = json.loads(line) if line.strip() else {}
        if record.get("question") and record.get("report"):
            batch.append(
                (
                    GeneratedQuestion.model_validate(record["question"]),
                    ValidationReport.model_validate(record["report"]),
                )
            )
    if not batch:
        _exit(f"{source.name} has no validated questions.")
    return batch


def _labelled(settings: Settings, batch: list) -> list:
    """The latest human review of each question in the batch, if it has one."""
    from qgen.eval.human import Labelled
    from qgen.store import QuestionNotFound

    store = _store(settings)
    labelled = []
    for question, report in batch:
        try:
            review = store.get_question(question.id).latest_review
        except QuestionNotFound:
            continue
        if review is not None:
            labelled.append(Labelled(question=question, report=report, review=review))
    return labelled


@app.command()
def load(
    source: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    batch: Annotated[
        str | None, typer.Option(help="Batch name; defaults to the file name.")
    ] = None,
) -> None:
    """Load a validated batch into the review database (safe to repeat)."""
    count = _store(_settings()).load_batch(source, batch)
    typer.echo(f"loaded {count} questions from {source.name}")


@app.command()
def serve(
    port: Annotated[int, typer.Option(min=1024, max=65535)] = 8000,
) -> None:
    """Run the review API on 127.0.0.1, plus the built console if there is one."""
    import uvicorn

    from qgen.api import create_app

    settings = _settings()
    console = REPO_ROOT / "frontend" / "dist"
    api = create_app(_store(settings), static_dir=console)
    where = f"http://127.0.0.1:{port}"
    typer.echo(f"API {where}/api/docs" + (f"  console {where}/" if console.is_dir() else ""))
    uvicorn.run(api, host="127.0.0.1", port=port, log_level="warning")


def _store(settings: Settings) -> "Store":
    from qgen.store import Store

    return Store(settings.data_dir / "qgen.db")


def _write_outcomes(path: Path, outcomes: Iterable[Outcome]) -> None:
    """Write to a .part file and rename at the end.

    An earlier batch at the same path is only replaced by a run that finished.
    If the run dies (quota, Ctrl-C), what it made is still in the .part file.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    decisions: Counter[str] = Counter()
    stopped = False
    with part.open("w", encoding="utf-8") as handle:
        for i, outcome in enumerate(outcomes, start=1):
            handle.write(json.dumps(_record(outcome)) + "\n")
            handle.flush()
            label = outcome.report.decision.value if outcome.report else "error"
            decisions[label] += 1
            typer.echo(f"{i:>3} {outcome.spec.topic} / {outcome.spec.subtopic}: {label}")
            for reason in outcome.report.reasons if outcome.report else [outcome.error]:
                typer.echo(f"      {reason}")
            stopped = outcome.stopped_batch
    part.replace(path)
    summary = ", ".join(f"{count} {label}" for label, count in sorted(decisions.items()))
    typer.echo(f"\n{summary}\nwrote {path}")
    if stopped:
        _exit(
            "Stopped early: the LLM provider's daily quota is used up. Run the same command "
            "again after it resets; every call that already succeeded is cached and free."
        )


def _record(outcome: Outcome) -> dict:
    return {
        "spec": outcome.spec.model_dump(mode="json"),
        "question": outcome.question.model_dump(mode="json") if outcome.question else None,
        "report": outcome.report.model_dump(mode="json") if outcome.report else None,
        "error": outcome.error,
    }


def _settings() -> Settings:
    try:
        return load_settings()
    except ConfigError as error:
        _exit(str(error))


def _llm(settings: Settings):
    from qgen.llm import build_llm

    try:
        return build_llm(settings)
    except ConfigError as error:
        _exit(str(error))


def _embeddings(settings: Settings):
    from qgen.embeddings import LocalEmbeddings

    return LocalEmbeddings(cache_dir=settings.data_dir / "models")


def _index(settings: Settings):
    from qgen.retrieval import EmptyIndexError, ReferenceIndex

    if not settings.chroma_dir.exists():
        _exit("No reference index yet. Run `qgen ingest` first.")
    try:
        return ReferenceIndex.open(settings.chroma_dir, _embeddings(settings))
    except EmptyIndexError as error:
        _exit(str(error))


def _index_summary(settings: Settings) -> str:
    if not settings.chroma_dir.exists():
        return "not built (run `qgen ingest`)"
    import chromadb

    client = chromadb.PersistentClient(path=str(settings.chroma_dir))
    counts = {c.name: c.count() for c in client.list_collections()}
    return ", ".join(f"{name}: {count}" for name, count in sorted(counts.items())) or "empty"


def _exit(message: str):
    typer.secho(message, fg=typer.colors.RED, err=True)
    raise typer.Exit(code=1)
