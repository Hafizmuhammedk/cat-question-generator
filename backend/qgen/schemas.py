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
