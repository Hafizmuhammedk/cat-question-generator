"""Cheap, deterministic checks that run before any LLM or sandbox call.

Anything caught here is a bug in the generated item itself (three options, a key
of "E", two options that are the same number), so most flags are FAIL.
"""

import re

from qgen.numeric import numbers_equal, parse_number
from qgen.schemas import CheckResult, Flag, GeneratedQuestion, QuestionType, Severity

CHECK = "structural"
OPTION_LETTERS = "ABCD"

# CAT does occasionally use "cannot be determined", so these go to review
# instead of being rejected outright.
_ESCAPE_OPTION = re.compile(
    r"none of (these|the above)|all of (these|the above)|cannot be determined|"
    r"data (is )?insufficient|more than one",
    re.IGNORECASE,
)


def check_structure(question: GeneratedQuestion) -> CheckResult:
    flags = [*_check_text_fields(question), *_check_difficulty_drift(question)]
    evidence: dict = {}

    if question.spec.qtype is QuestionType.MCQ:
        option_values = [parse_number(option) for option in question.options]
        evidence["option_values"] = option_values
        flags.extend(_check_mcq(question, option_values))
    else:
        flags.extend(_check_tita(question))

    return CheckResult(check=CHECK, flags=tuple(flags), evidence=evidence)


def answer_index(question: GeneratedQuestion) -> int | None:
    """Index into options for an MCQ key like "B", or None if the key is invalid."""
    key = question.answer.strip().upper()
    if len(key) != 1 or key not in OPTION_LETTERS[: len(question.options)]:
        return None
    return OPTION_LETTERS.index(key)


def _flag(code: str, severity: Severity, message: str) -> Flag:
    return Flag(code=code, severity=severity, message=message)


def _check_text_fields(question: GeneratedQuestion) -> list[Flag]:
    flags = []
    if not question.stem.strip():
        flags.append(_flag("empty_stem", Severity.FAIL, "Question stem is empty."))
    if not question.explanation.strip():
        flags.append(_flag("empty_explanation", Severity.FAIL, "Explanation is empty."))
    if not question.solution_code.strip():
        flags.append(
            _flag(
                "no_solution_code",
                Severity.WARN,
                "No solution code, so the key can't be checked by execution.",
            )
        )
    return flags


def _check_difficulty_drift(question: GeneratedQuestion) -> list[Flag]:
    if question.claimed_difficulty is question.spec.difficulty:
        return []
    return [
        _flag(
            "difficulty_drift",
            Severity.INFO,
            f"Asked for {question.spec.difficulty}, generator says {question.claimed_difficulty}.",
        )
    ]


def _check_mcq(question: GeneratedQuestion, option_values: list[float | None]) -> list[Flag]:
    flags = []
    options = question.options

    if len(options) != len(OPTION_LETTERS):
        flags.append(
            _flag(
                "wrong_option_count",
                Severity.FAIL,
                f"MCQ needs {len(OPTION_LETTERS)} options, got {len(options)}.",
            )
        )
    if any(not option.strip() for option in options):
        flags.append(_flag("empty_option", Severity.FAIL, "At least one option is blank."))

    duplicates = _duplicate_pairs(options, option_values)
    if duplicates:
        pairs = ", ".join(f"{OPTION_LETTERS[i]}={OPTION_LETTERS[j]}" for i, j in duplicates)
        flags.append(_flag("duplicate_options", Severity.FAIL, f"Options are equivalent: {pairs}."))

    if answer_index(question) is None:
        flags.append(
            _flag(
                "bad_answer_key",
                Severity.FAIL,
                f"Key '{question.answer}' is not one of the option letters.",
            )
        )

    escapes = [option for option in options if _ESCAPE_OPTION.search(option)]
    if escapes:
        flags.append(
            _flag(
                "escape_option",
                Severity.WARN,
                f"Catch-all option needs a human check: {escapes[0]!r}.",
            )
        )
    return flags


def _duplicate_pairs(options: tuple[str, ...], values: list[float | None]) -> list[tuple[int, int]]:
    normalized = [" ".join(option.lower().split()).rstrip(".") for option in options]
    pairs = []
    for i in range(len(options)):
        for j in range(i + 1, min(len(options), len(OPTION_LETTERS))):
            same_text = normalized[i] == normalized[j]
            a, b = values[i], values[j]
            same_number = a is not None and b is not None and numbers_equal(a, b)
            if same_text or same_number:
                pairs.append((i, j))
    return pairs


def _check_tita(question: GeneratedQuestion) -> list[Flag]:
    flags = []
    if question.options:
        flags.append(
            _flag("tita_has_options", Severity.FAIL, "TITA questions must not have options.")
        )

    value = parse_number(question.answer)
    if value is None:
        flags.append(
            _flag(
                "bad_answer_key",
                Severity.FAIL,
                f"TITA answer '{question.answer}' is not a number.",
            )
        )
    elif not value.is_integer():
        flags.append(
            _flag(
                "tita_not_integer",
                Severity.INFO,
                "Most CAT TITA answers are integers; this one isn't.",
            )
        )
    return flags
