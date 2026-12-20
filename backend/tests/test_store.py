import json

import pytest
from pydantic import ValidationError

from qgen.schemas import (
    Decision,
    Difficulty,
    QuestionSpec,
    ReasonCode,
    ReviewAction,
    ReviewIn,
)
from qgen.store import QuestionNotFound, Store
from tests.test_structural import make_question


def record(qid: str, decision: Decision, topic: str = "Arithmetic") -> dict:
    overrides = {"id": qid}
    if topic == "Algebra":
        overrides["spec"] = QuestionSpec(
            topic="Algebra", subtopic="Logarithms", difficulty=Difficulty.EASY
        )
    question = make_question(**overrides).model_dump(mode="json")
    report = {"question_id": qid, "results": [], "decision": decision, "reasons": []}
    return {"spec": question["spec"], "question": question, "report": report, "error": None}


def write_batch(path, records) -> None:
    path.write_text("".join(json.dumps(r) + "\n" for r in records))


def review(**overrides) -> ReviewIn:
    base = {
        "action": ReviewAction.APPROVE,
        "reason": ReasonCode.OK,
        "key_correct": True,
        "ambiguous": False,
        "true_difficulty": Difficulty.EASY,
        "explanation_score": 4,
    }
    return ReviewIn(**{**base, **overrides})


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path / "qgen.db")
    batch = tmp_path / "batch.jsonl"
    write_batch(
        batch,
        [
            record("q-pass", Decision.AUTO_PASS),
            record("q-review", Decision.NEEDS_REVIEW, topic="Algebra"),
            record("q-reject", Decision.AUTO_REJECT),
            {
                "spec": record("x", Decision.AUTO_PASS)["spec"],
                "question": None,
                "report": None,
                "error": "quota",
            },
        ],
    )
    assert store.load_batch(batch) == 3  # the failed generation has nothing to store
    return store


def test_queue_puts_items_needing_review_first(store):
    page = store.list_questions()
    assert page.total == 3
    assert [q.id for q in page.items] == ["q-review", "q-reject", "q-pass"]


def test_filters_by_decision_topic_and_review_state(store):
    assert [q.id for q in store.list_questions(decision=Decision.AUTO_PASS).items] == ["q-pass"]
    assert [q.id for q in store.list_questions(topic="Algebra").items] == ["q-review"]
    store.add_review("q-pass", review())
    assert [q.id for q in store.list_questions(reviewed=True).items] == ["q-pass"]
    assert len(store.list_questions(reviewed=False).items) == 2


def test_pagination(store):
    page = store.list_questions(limit=2, offset=2)
    assert page.total == 3 and [q.id for q in page.items] == ["q-pass"]


def test_reviews_are_an_append_only_history(store):
    store.add_review(
        "q-review",
        review(action=ReviewAction.REJECT, reason=ReasonCode.WRONG_KEY, key_correct=False),
    )
    store.add_review("q-review", review(notes="second look: the key is fine after all"))
    detail = store.get_question("q-review")
    assert [r.action for r in detail.reviews] == [ReviewAction.REJECT, ReviewAction.APPROVE]
    assert detail.latest_review.notes.startswith("second look")
    summary = next(q for q in store.list_questions().items if q.id == "q-review")
    assert summary.review_action is ReviewAction.APPROVE


def test_edit_keeps_the_original_and_stores_the_corrected_question(store):
    original = store.get_question("q-pass").question
    fixed = original.model_copy(update={"answer": "C"})
    store.add_review(
        "q-pass",
        review(
            action=ReviewAction.EDIT,
            reason=ReasonCode.WRONG_KEY,
            key_correct=False,
            edited_question=fixed,
        ),
    )
    detail = store.get_question("q-pass")
    assert detail.question.answer == original.answer
    assert detail.latest_review.edited_question.answer == "C"


def test_edit_cannot_swap_in_a_different_question(store):
    other = store.get_question("q-review").question
    with pytest.raises(ValueError, match="same question"):
        store.add_review(
            "q-pass",
            review(action=ReviewAction.EDIT, reason=ReasonCode.OTHER, edited_question=other),
        )


def test_unknown_question_is_a_clear_error(store):
    with pytest.raises(QuestionNotFound):
        store.get_question("nope")
    with pytest.raises(QuestionNotFound):
        store.add_review("nope", review())


def test_reloading_a_batch_updates_reports_and_keeps_reviews(store, tmp_path):
    store.add_review("q-review", review())
    again = tmp_path / "revalidated.jsonl"
    write_batch(again, [record("q-review", Decision.AUTO_PASS, topic="Algebra")])
    assert store.load_batch(again) == 1
    detail = store.get_question("q-review")
    assert detail.report.decision is Decision.AUTO_PASS
    assert len(detail.reviews) == 1
    assert store.list_questions().total == 3


def test_stats_count_decisions_and_reviews(store):
    store.add_review("q-review", review())
    stats = store.stats()
    assert stats.by_decision == {"auto_pass": 1, "auto_reject": 1, "needs_review": 1}
    assert stats.reviewed == 1 and stats.total == 3


@pytest.mark.parametrize(
    "bad",
    [
        {"explanation_score": 0},
        {"explanation_score": 6},
        {"action": ReviewAction.REJECT, "reason": ReasonCode.OK},
        {"action": ReviewAction.EDIT},  # no edited question
        {"notes": "x" * 2001},
        {"reviewer": ""},
    ],
)
def test_invalid_reviews_are_refused(bad):
    with pytest.raises(ValidationError):
        review(**bad)
