from qgen.eval.human import Labelled, agreement
from qgen.schemas import (
    CheckResult,
    Decision,
    Difficulty,
    Flag,
    ReasonCode,
    ReviewAction,
    ReviewIn,
    Severity,
    ValidationReport,
)
from tests.test_structural import make_question


def item(
    qid: str,
    decision: Decision,
    *,
    key_flag: bool = False,
    ambiguity_flag: bool = False,
    judged: Difficulty = Difficulty.EASY,
    key_correct: bool = True,
    ambiguous: bool = False,
    true_difficulty: Difficulty = Difficulty.EASY,
    score: int = 4,
    action: ReviewAction = ReviewAction.APPROVE,
) -> Labelled:
    def check(name: str, flagged: bool, evidence: dict | None = None) -> CheckResult:
        flags = (Flag(code=f"{name}_flag", severity=Severity.WARN, message="x"),) if flagged else ()
        return CheckResult(check=name, flags=flags, evidence=evidence or {})

    report = ValidationReport(
        question_id=qid,
        decision=decision,
        results=(
            check("answer_key", key_flag),
            check("ambiguity", ambiguity_flag),
            check("difficulty", False, {"difficulty": judged}),
            check("explanation", score <= 2, {"mean": 4.0}),
        ),
    )
    review = ReviewIn(
        action=action,
        reason=ReasonCode.OK if action is not ReviewAction.REJECT else ReasonCode.WRONG_KEY,
        key_correct=key_correct,
        ambiguous=ambiguous,
        true_difficulty=true_difficulty,
        explanation_score=score,
    )
    return Labelled(question=make_question(id=qid), report=report, review=review)


ITEMS = [
    item("a", Decision.AUTO_PASS),
    item("b", Decision.AUTO_PASS, key_correct=False, action=ReviewAction.REJECT),  # an escape
    item("c", Decision.AUTO_REJECT, key_flag=True, key_correct=False, action=ReviewAction.REJECT),
    item("d", Decision.NEEDS_REVIEW, key_flag=True, ambiguity_flag=True, ambiguous=True),
    item("e", Decision.NEEDS_REVIEW, judged=Difficulty.HARD, true_difficulty=Difficulty.HARD),
]


def test_key_accuracy_before_and_after_the_pipeline():
    result = agreement(ITEMS)
    assert result["labelled"] == 5
    assert str(result["key"]["correct_overall"]) == "3/5 (60%)"
    assert str(result["key"]["correct_in_auto_pass"]) == "1/2 (50%)"


def test_answer_key_check_is_scored_against_the_human_key_label():
    check = agreement(ITEMS)["key"]["answer_key_check"]
    # flagged c (wrong) and d (actually fine); missed b
    assert (check.tp, check.fp, check.fn, check.tn) == (1, 1, 1, 2)


def test_ambiguity_check_against_the_human_label():
    check = agreement(ITEMS)["ambiguity_check"]
    assert (check.tp, check.fp, check.fn) == (1, 0, 0)


def test_escapes_are_auto_passes_a_person_rejected_or_found_wrong():
    assert agreement(ITEMS)["escapes"] == ["b"]


def test_difficulty_agreement_uses_the_judge_and_the_target():
    result = agreement(ITEMS)["difficulty"]
    # The target was easy for all five; the human said hard for e.
    assert str(result["target_matches_human"]) == "4/5 (80%)"
    assert result["judge_vs_human"]["hard"]["hard"] == 1
    assert result["judge_kappa"] == 1.0


def test_decision_against_action_table():
    table = agreement(ITEMS)["decision_vs_action"]
    assert table["auto_pass"] == {"approve": 1, "edit": 0, "reject": 1}
    assert table["auto_reject"]["reject"] == 1


def test_no_labels_gives_an_empty_summary():
    assert agreement([]) == {"labelled": 0}
