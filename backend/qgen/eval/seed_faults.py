"""Break good questions on purpose, so we know what the checks should find.

Each mutator makes one known fault, deterministically, and leaves everything
else alone. Running the broken copies through the pipeline then measures
recall per fault type. The originals are known-good questions (auto_pass, keys
checked by hand), so any flag on a mutant comes from the fault we added.

Mutants keep the original's id, except the duplicate probes. The duplicate
check skips a question's own id, so a mutant isn't caught for resembling the
original it was made from. Only the duplicate probes should be.
"""

import re

from qgen.numeric import parse_number
from qgen.schemas import Difficulty, GeneratedQuestion, QuestionSpec
from qgen.validate.structural import OPTION_LETTERS

# A standalone number: not part of a word, a decimal, an exponent, a subscript or
# a fraction like 22/7 (the given value of pi is not a fact worth hiding).
_STEM_NUMBER = re.compile(r"(?<![\w.^{/])\d+(?:\.\d+)?(?![\w./])")
_CODE_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_PROBE_SPEC = QuestionSpec(topic="Arithmetic", subtopic="Percentages", difficulty=Difficulty.EASY)


def flip_key(question: GeneratedQuestion) -> GeneratedQuestion:
    """Key the wrong answer: the next option, or a TITA value off by one (or 10%)."""
    if question.options:
        index = OPTION_LETTERS.index(question.answer)
        wrong = OPTION_LETTERS[(index + 1) % len(question.options)]
    else:
        value = parse_number(question.answer)
        if value is None:
            raise ValueError(f"TITA answer {question.answer!r} is not a number")
        wrong = _format(value + 1 if value == int(value) else value * 1.1)
    return question.model_copy(update={"answer": wrong})


def drop_fact(question: GeneratedQuestion) -> GeneratedQuestion | None:
    """Replace a number the solution depends on with an unknown, so the question can't be solved.

    Prefers a stem number that also appears in the solution code, because that
    one demonstrably matters. Every standalone occurrence is replaced, or the
    fact would still be there. Returns None if the stem has no numbers.
    """
    numbers = [m.group() for m in _STEM_NUMBER.finditer(question.stem)]
    if not numbers:
        return None
    in_code = {float(n) for n in _CODE_NUMBER.findall(question.solution_code)}
    target = next((n for n in numbers if float(n) in in_code), numbers[0])
    unknown = next(v for v in ("k", "m", "t", "w") if not re.search(rf"\b{v}\b", question.stem))
    pattern = re.compile(rf"(?<![\w.^{{/]){re.escape(target)}(?![\w./])")
    return question.model_copy(update={"stem": pattern.sub(unknown, question.stem)})


def mislabel_difficulty(question: GeneratedQuestion, judged: Difficulty) -> GeneratedQuestion:
    """Retarget the question to the level furthest from what the judge thought it was."""
    wrong = Difficulty.EASY if judged is Difficulty.HARD else Difficulty.HARD
    spec = question.spec.model_copy(update={"difficulty": wrong})
    return question.model_copy(update={"spec": spec})


def renumber(text: str) -> str:
    """Change every number: small ones by one, larger ones by 20%. Same problem, new numbers."""

    def bump(match: re.Match[str]) -> str:
        value = float(match.group())
        if value != int(value):
            return _format(round(value * 1.2, 2))
        return _format(value + 1 if value < 10 else round(value * 1.2))

    return _STEM_NUMBER.sub(bump, text)


def probe(question_id: str, stem: str) -> GeneratedQuestion:
    """Wrap any text as a question, for the duplicate check (it only reads id and stem)."""
    return GeneratedQuestion(
        id=question_id,
        spec=_PROBE_SPEC,
        stem=stem,
        answer="0",
        explanation="",
        solution_code="",
        claimed_difficulty=Difficulty.EASY,
    )


def _format(value: float) -> str:
    rounded = round(value, 4)
    return str(int(rounded)) if rounded == int(rounded) else f"{rounded:g}"
