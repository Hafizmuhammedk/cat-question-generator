"""Write a validated batch as a readable markdown file, for people who won't open JSONL.

The JSONL stays the source of truth; this is the same content laid out for reading,
with the pipeline's verdict and flags under each question.
"""

from collections.abc import Sequence

from qgen.schemas import GeneratedQuestion, Severity, ValidationReport
from qgen.validate.structural import OPTION_LETTERS


def render_questions(batch: Sequence[tuple[GeneratedQuestion, ValidationReport]]) -> str:
    counts: dict[str, int] = {}
    for _, report in batch:
        counts[report.decision.value] = counts.get(report.decision.value, 0) + 1
    summary = ", ".join(f"{n} {decision}" for decision, n in sorted(counts.items()))
    parts = [
        "# Sample questions",
        f"{len(batch)} generated questions with the pipeline's verdict on each: {summary}. "
        "Keys are shown as generated; a key the checks dispute is flagged under the question, "
        "not corrected.",
    ]
    parts.extend(_question(n, q, r) for n, (q, r) in enumerate(batch, start=1))
    return "\n\n".join(parts) + "\n"


def _question(number: int, question: GeneratedQuestion, report: ValidationReport) -> str:
    spec = question.spec
    lines = [
        f"## {number}. {spec.topic} / {spec.subtopic}",
        f"Target {spec.difficulty} · {spec.qtype.upper()} · `{question.id}` · "
        f"**{report.decision.value}**",
        "",
        question.stem.strip(),
        "",
    ]
    if question.options:
        for letter, option in zip(OPTION_LETTERS, question.options, strict=False):
            marker = " ← key" if letter == question.answer else ""
            lines.append(f"- **{letter}.** {option}{marker}")
    else:
        lines.append(f"Answer (type-in): **{question.answer}**")
    lines += ["", f"**Explanation.** {' '.join(question.explanation.split())}", ""]
    flags = [
        f"- {result.check}: `{flag.code}` ({flag.severity}) {flag.message}"
        for result in report.results
        for flag in result.flags
        if flag.severity is not Severity.INFO
    ]
    lines.append("**Flags.**" if flags else "**Flags.** none")
    lines.extend(flags)
    return "\n".join(lines)
