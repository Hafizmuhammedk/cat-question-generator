"""Score the pipeline against the human labels from the review console.

The human label is the reference. For each question the reviewer records
whether the key is correct, whether it's ambiguous, its true difficulty and
an explanation score. They label blind, so the pipeline's verdict can't
steer them. Here those labels become precision and recall for each check,
key accuracy before and after filtering, and agreement on difficulty.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from qgen.eval.metrics import cohen_kappa, confusion, detection, ratio
from qgen.schemas import (
    Decision,
    Difficulty,
    GeneratedQuestion,
    ReviewAction,
    ReviewIn,
    Severity,
    ValidationReport,
)

LEVELS = tuple(level.value for level in (Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD))
DECISIONS = tuple(
    d.value for d in (Decision.AUTO_PASS, Decision.NEEDS_REVIEW, Decision.AUTO_REJECT)
)
ACTIONS = tuple(a.value for a in (ReviewAction.APPROVE, ReviewAction.EDIT, ReviewAction.REJECT))
WEAK_HUMAN_SCORE = 2  # matches the judge's own "weak" line


@dataclass(frozen=True)
class Labelled:
    question: GeneratedQuestion
    report: ValidationReport
    review: ReviewIn  # the latest review of this question


def flagged(report: ValidationReport, check: str) -> bool:
    """Did this check raise anything a person has to act on (WARN or FAIL)?"""
    return any(
        flag.severity is not Severity.INFO
        for result in report.results
        if result.check == check
        for flag in result.flags
    )


def judged_difficulty(report: ValidationReport) -> str | None:
    for result in report.results:
        if result.check == "difficulty":
            value = result.evidence.get("difficulty")
            return str(value) if value in LEVELS else None
    return None


def agreement(items: Sequence[Labelled]) -> dict:
    if not items:
        return {"labelled": 0}

    key_wrong = [not i.review.key_correct for i in items]
    passed = [i for i in items if i.report.decision is Decision.AUTO_PASS]
    kept = [i for i in items if i.report.decision is not Decision.AUTO_REJECT]

    judged = [(judged_difficulty(i.report), i.review.true_difficulty.value) for i in items]
    judged = [(j, h) for j, h in judged if j is not None]
    targets = [(i.question.spec.difficulty.value, i.review.true_difficulty.value) for i in items]

    return {
        "labelled": len(items),
        "key": {
            "correct_overall": ratio(sum(i.review.key_correct for i in items), len(items)),
            "correct_in_auto_pass": ratio(sum(i.review.key_correct for i in passed), len(passed)),
            "correct_when_not_rejected": ratio(sum(i.review.key_correct for i in kept), len(kept)),
            "answer_key_check": detection(
                [flagged(i.report, "answer_key") for i in items], key_wrong
            ),
        },
        "ambiguity_check": detection(
            [flagged(i.report, "ambiguity") for i in items], [i.review.ambiguous for i in items]
        ),
        "difficulty": {
            "target_matches_human": ratio(sum(t == h for t, h in targets), len(targets)),
            "target_vs_human": confusion(targets, LEVELS),
            "target_kappa": cohen_kappa(*_columns(targets), LEVELS, weighted=True),
            "judge_vs_human": confusion(judged, LEVELS),
            "judge_kappa": cohen_kappa(*_columns(judged), LEVELS, weighted=True),
        },
        "explanation": {
            "mean_human_score": round(
                sum(i.review.explanation_score for i in items) / len(items), 2
            ),
            "weak_flag_vs_human": detection(
                [flagged(i.report, "explanation") for i in items],
                [i.review.explanation_score <= WEAK_HUMAN_SCORE for i in items],
            ),
        },
        "decision_vs_action": confusion(
            [(i.report.decision.value, i.review.action.value) for i in items], DECISIONS, ACTIONS
        ),
        # Auto-passed questions a person rejected or found keyed wrong: the costly misses.
        "escapes": [
            i.question.id
            for i in passed
            if not i.review.key_correct or i.review.action is ReviewAction.REJECT
        ],
    }


def _columns(pairs: Sequence[tuple[str, str]]) -> tuple[list[str], list[str]]:
    return [a for a, _ in pairs], [b for _, b in pairs]
