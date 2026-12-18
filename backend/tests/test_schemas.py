import pytest
from pydantic import ValidationError

from qgen.schemas import (
    CheckResult,
    Difficulty,
    Flag,
    GeneratedQuestion,
    QuestionSpec,
    QuestionType,
    Severity,
)
from qgen.taxonomy import DIFFICULTY_RUBRIC, TOPICS, is_known_subtopic


def make_spec(**overrides):
    base = {
        "topic": "Arithmetic",
        "subtopic": "Profit and Loss",
        "difficulty": Difficulty.MEDIUM,
        "qtype": QuestionType.MCQ,
    }
    return QuestionSpec(**{**base, **overrides})


def test_spec_rejects_unknown_subtopic():
    with pytest.raises(ValidationError):
        make_spec(subtopic="Reading Comprehension")


def test_spec_rejects_subtopic_from_another_topic():
    with pytest.raises(ValidationError):
        make_spec(topic="Algebra", subtopic="Profit and Loss")


def test_question_is_immutable():
    q = GeneratedQuestion(
        id="q1",
        spec=make_spec(),
        stem="A shopkeeper...",
        options=("10%", "12%", "15%", "20%"),
        answer="C",
        explanation="...",
        solution_code="answer = 15",
        concepts=("markup",),
        claimed_difficulty=Difficulty.MEDIUM,
    )
    with pytest.raises(ValidationError):
        q.answer = "A"


def test_check_result_passed_ignores_info_flags():
    info = Flag(code="note", severity=Severity.INFO, message="fyi")
    warn = Flag(code="odd", severity=Severity.WARN, message="look at this")
    assert CheckResult(check="x", flags=(info,)).passed
    assert not CheckResult(check="x", flags=(info, warn)).passed


def test_taxonomy_has_rubric_for_every_difficulty():
    assert set(DIFFICULTY_RUBRIC) == set(Difficulty)
    assert all(subtopics for subtopics in TOPICS.values())
    assert is_known_subtopic("Modern Math", "Probability")
    assert not is_known_subtopic("Modern Math", "Percentages")
