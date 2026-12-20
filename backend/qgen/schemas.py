"""Data shapes shared by the generator, validators, store and API.

Pydantic here only enforces *shape*: types, required fields, a valid topic.
Business rules such as "four distinct options" live in the validators, because a
question that breaks them should come back as a flagged report, not an exception.
"""

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from qgen.taxonomy import Difficulty, is_known_subtopic

__all__ = [
    "CheckResult",
    "Decision",
    "Difficulty",
    "Flag",
    "GeneratedQuestion",
    "QuestionSpec",
    "QuestionType",
    "ReasonCode",
    "Review",
    "ReviewAction",
    "ReviewIn",
    "Severity",
    "ValidationReport",
]


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class QuestionType(StrEnum):
    MCQ = "mcq"  # four options, one correct
    TITA = "tita"  # "type in the answer": a numeric answer, no options


class QuestionSpec(Frozen):
    topic: str
    subtopic: str
    difficulty: Difficulty
    qtype: QuestionType = QuestionType.MCQ

    @model_validator(mode="after")
    def _subtopic_belongs_to_topic(self) -> "QuestionSpec":
        if not is_known_subtopic(self.topic, self.subtopic):
            raise ValueError(f"'{self.subtopic}' is not a subtopic of '{self.topic}'")
        return self


class GeneratedQuestion(Frozen):
    id: str
    spec: QuestionSpec
    stem: str
    options: tuple[str, ...] = ()  # empty for TITA
    answer: str  # option letter A-D for MCQ, a number for TITA
    explanation: str
    solution_code: str  # Python that assigns the final value to `answer`
    concepts: tuple[str, ...] = ()
    claimed_difficulty: Difficulty


class Severity(StrEnum):
    INFO = "info"  # worth showing a reviewer, never blocks
    WARN = "warn"  # a person has to look at it
    FAIL = "fail"  # certain enough to reject without a person


class Flag(Frozen):
    code: str
    severity: Severity
    message: str


class CheckResult(Frozen):
    check: str
    flags: tuple[Flag, ...] = ()
    evidence: dict[str, Any] = Field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return all(flag.severity is Severity.INFO for flag in self.flags)


class Decision(StrEnum):
    AUTO_PASS = "auto_pass"
    NEEDS_REVIEW = "needs_review"
    AUTO_REJECT = "auto_reject"


class ValidationReport(Frozen):
    question_id: str
    results: tuple[CheckResult, ...]
    decision: Decision
    reasons: tuple[str, ...] = ()


# --- human review ---


class ReviewAction(StrEnum):
    APPROVE = "approve"
    EDIT = "edit"  # approve with corrections
    REJECT = "reject"


class ReasonCode(StrEnum):
    """Why a reviewer decided what they did. Fixed codes so they can be counted."""

    OK = "ok"
    WRONG_KEY = "wrong_key"
    NO_CORRECT_OPTION = "no_correct_option"  # the true answer isn't among the options
    AMBIGUOUS = "ambiguous"
    DUPLICATE = "duplicate"
    WRONG_DIFFICULTY = "wrong_difficulty"
    WEAK_EXPLANATION = "weak_explanation"
    BROKEN = "broken"  # unsolvable, contradictory or missing data
    OTHER = "other"


class ReviewIn(Frozen):
    """One reviewer decision, plus the labels the evaluation compares against."""

    action: ReviewAction
    reason: ReasonCode
    key_correct: bool
    ambiguous: bool
    true_difficulty: Difficulty
    explanation_score: int = Field(ge=1, le=5)
    notes: str = Field(default="", max_length=2000)
    reviewer: str = Field(default="reviewer", min_length=1, max_length=50)
    edited_question: GeneratedQuestion | None = None

    @model_validator(mode="after")
    def _action_matches_details(self) -> "ReviewIn":
        if self.action is ReviewAction.EDIT and self.edited_question is None:
            raise ValueError("an edit needs edited_question")
        if self.action is not ReviewAction.EDIT and self.edited_question is not None:
            raise ValueError("edited_question is only allowed with action 'edit'")
        if self.action is ReviewAction.REJECT and self.reason is ReasonCode.OK:
            raise ValueError("a rejection needs a reason other than 'ok'")
        return self


class Review(ReviewIn):
    id: int
    question_id: str
    created_at: str  # ISO 8601, UTC
