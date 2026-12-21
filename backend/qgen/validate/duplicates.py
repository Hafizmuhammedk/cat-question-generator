"""Flag questions that copy a public problem or repeat one we already generated.

Two signals, because neither works alone. Measured on the real index:

    case                                   cosine   text overlap
    exact copy                              1.00       1.00
    paraphrase                              0.93       0.75
    same problem, numbers changed           0.86       0.96
    different problem, same topic           0.84       0.60
    different problem, very close subject   0.92       0.78

Cosine can't separate a paraphrase (0.93) from a genuinely different question
(0.92) and misses number-swapped clones (0.86). Text overlap catches the
clones. So: near-copies are rejected; anything merely similar goes to a person
with the matching question attached.

`qgen eval` probes these thresholds with copies, renumbered copies and LLM
rewordings (samples/eval_summary.md). Copies and renumbered copies are caught;
a rewording that also changes the numbers mostly isn't, and no cosine
threshold fixes that without flagging many genuinely different questions.
"""

from typing import Protocol

from rapidfuzz import fuzz

from qgen.retrieval import Match
from qgen.schemas import CheckResult, Flag, GeneratedQuestion, Severity

CHECK = "duplicates"

EXACT_COSINE = 0.97
CLONE_TEXT_OVERLAP = 0.95
CLONE_MIN_COSINE = 0.80  # overlap alone fires on short generic stems
SIMILAR_COSINE = 0.88
SIMILAR_TEXT_OVERLAP = 0.85
NEIGHBOURS = 3


class SimilarityLookup(Protocol):
    def nearest(self, text: str, k: int = 3) -> list[Match]: ...


def score_neighbours(
    question: GeneratedQuestion, lookup: SimilarityLookup
) -> list[tuple[Match, float]]:
    """The closest stored questions, other than this one, each with its text overlap."""
    neighbours = [m for m in lookup.nearest(question.stem, k=NEIGHBOURS + 1) if m.id != question.id]
    return [(m, fuzz.token_set_ratio(question.stem, m.text) / 100) for m in neighbours][:NEIGHBOURS]


def check_duplicates(question: GeneratedQuestion, lookup: SimilarityLookup) -> CheckResult:
    scored = score_neighbours(question, lookup)

    evidence = {
        "matches": [
            {
                "id": m.id,
                "source": m.source,
                "cosine": round(m.similarity, 3),
                "text_overlap": round(overlap, 3),
                "text": m.text[:300],
            }
            for m, overlap in scored
        ]
    }

    copies = [(m, o) for m, o in scored if is_copy(m.similarity, o)]
    if copies:
        m, overlap = copies[0]
        flag = Flag(
            code="near_duplicate",
            severity=Severity.FAIL,
            message=f"Near-copy of {_describe(m)} (cosine {m.similarity:.2f}, "
            f"text overlap {overlap:.2f}).",
        )
        return CheckResult(check=CHECK, flags=(flag,), evidence=evidence)

    similar = [(m, o) for m, o in scored if is_similar(m.similarity, o)]
    if similar:
        m, overlap = similar[0]
        flag = Flag(
            code="similar_question",
            severity=Severity.WARN,
            message=f"Close to {_describe(m)} (cosine {m.similarity:.2f}, "
            f"text overlap {overlap:.2f}); check it isn't a paraphrase.",
        )
        return CheckResult(check=CHECK, flags=(flag,), evidence=evidence)

    return CheckResult(check=CHECK, evidence=evidence)


def is_copy(cosine: float, overlap: float) -> bool:
    return cosine >= EXACT_COSINE or (overlap >= CLONE_TEXT_OVERLAP and cosine >= CLONE_MIN_COSINE)


def is_similar(cosine: float, overlap: float, similar_cosine: float = SIMILAR_COSINE) -> bool:
    return cosine >= similar_cosine or (
        overlap >= SIMILAR_TEXT_OVERLAP and cosine >= CLONE_MIN_COSINE
    )


def _describe(match: Match) -> str:
    if match.source == "bank":
        return f"previously generated question {match.id}"
    return f"reference problem {match.id}"
