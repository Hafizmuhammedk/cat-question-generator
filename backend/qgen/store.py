"""SQLite store for generated questions and the human reviews of them.

Two tables:

- questions: one row per generated question, holding the question and its
  validation report as JSON documents. They are always read and written
  whole, so splitting them into columns would add joins and gain nothing.
  The fields the console filters and sorts on are real indexed columns.
- reviews: an append-only audit log. A new decision adds a row and never
  overwrites one, so the history of who changed their mind, and why, stays.
  An edit stores the corrected question next to the untouched original.

Loading a batch again (after re-validation) updates the report and keeps
every review.
"""

import json
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel
from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    case,
    create_engine,
    event,
    func,
    select,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from qgen.schemas import (
    Decision,
    GeneratedQuestion,
    Review,
    ReviewAction,
    ReviewIn,
    ValidationReport,
)

MAX_PAGE = 200
# Risk order for the review queue: the items a person must look at come first.
_QUEUE_ORDER = {Decision.NEEDS_REVIEW: 0, Decision.AUTO_REJECT: 1, Decision.AUTO_PASS: 2}


class InvalidReview(ValueError):
    """The review is well-formed but doesn't fit the question it's for."""


class QuestionNotFound(LookupError):
    pass


class Base(DeclarativeBase):
    pass


class QuestionRow(Base):
    __tablename__ = "questions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    batch: Mapped[str] = mapped_column(String(255), index=True)
    topic: Mapped[str] = mapped_column(String(64), index=True)
    subtopic: Mapped[str] = mapped_column(String(64))
    difficulty: Mapped[str] = mapped_column(String(16))
    qtype: Mapped[str] = mapped_column(String(8))
    decision: Mapped[str] = mapped_column(String(16), index=True)
    question: Mapped[dict[str, Any]] = mapped_column(JSON)
    report: Mapped[dict[str, Any]] = mapped_column(JSON)
    loaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(
            "decision IN ('auto_pass', 'needs_review', 'auto_reject')", name="valid_decision"
        ),
    )


class ReviewRow(Base):
    __tablename__ = "reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    question_id: Mapped[str] = mapped_column(
        ForeignKey("questions.id", ondelete="RESTRICT"), index=True
    )
    action: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str] = mapped_column(String(32))
    key_correct: Mapped[bool]
    ambiguous: Mapped[bool]
    true_difficulty: Mapped[str] = mapped_column(String(16))
    explanation_score: Mapped[int]
    notes: Mapped[str] = mapped_column(Text, default="")
    reviewer: Mapped[str] = mapped_column(String(50))
    # Stored as the reviewer typed it. Its solution_code is untrusted like any
    # other: anything that runs it later must go through the sandbox.
    edited_question: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("action IN ('approve', 'edit', 'reject')", name="valid_action"),
        CheckConstraint("explanation_score BETWEEN 1 AND 5", name="valid_score"),
    )


class QuestionSummary(BaseModel):
    id: str
    batch: str
    topic: str
    subtopic: str
    difficulty: str
    qtype: str
    decision: Decision
    stem: str
    reasons: list[str]
    review_action: ReviewAction | None
    review_count: int


class QuestionPage(BaseModel):
    items: list[QuestionSummary]
    total: int
    limit: int
    offset: int


class QuestionDetail(BaseModel):
    batch: str
    question: GeneratedQuestion
    report: ValidationReport
    reviews: list[Review]

    @property
    def latest_review(self) -> Review | None:
        return self.reviews[-1] if self.reviews else None


class Stats(BaseModel):
    total: int
    reviewed: int
    by_decision: dict[str, int]
    by_review_action: dict[str, int]


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._engine = create_engine(f"sqlite:///{path}")
        event.listen(self._engine, "connect", _enable_foreign_keys)
        Base.metadata.create_all(self._engine)
        self._session = sessionmaker(self._engine, expire_on_commit=False)

    def load_batch(self, path: Path, batch: str | None = None) -> int:
        """Insert or update every validated question in a batch file. Returns how many."""
        batch = batch or path.stem
        records = [
            json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()
        ]
        rows = list(_rows(records, batch))
        with self._session.begin() as session:
            for row in rows:
                session.merge(row)
        return len(rows)

    def list_questions(
        self,
        *,
        decision: Decision | None = None,
        topic: str | None = None,
        reviewed: bool | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> QuestionPage:
        limit = max(1, min(limit, MAX_PAGE))
        offset = max(0, offset)
        review_count = (
            select(func.count(ReviewRow.id))
            .where(ReviewRow.question_id == QuestionRow.id)
            .scalar_subquery()
        )
        query = select(QuestionRow, review_count.label("review_count"))
        if decision is not None:
            query = query.where(QuestionRow.decision == decision.value)
        if topic:
            query = query.where(QuestionRow.topic == topic)
        if reviewed is not None:
            query = query.where(review_count > 0 if reviewed else review_count == 0)

        risk = case({d.value: rank for d, rank in _QUEUE_ORDER.items()}, value=QuestionRow.decision)
        with self._session() as session:
            total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
            page = session.execute(
                query.order_by(risk, QuestionRow.batch, QuestionRow.id).limit(limit).offset(offset)
            ).all()
            latest = _latest_actions(session, [row.id for row, _ in page])
        items = [_summary(row, count, latest.get(row.id)) for row, count in page]
        return QuestionPage(items=items, total=total, limit=limit, offset=offset)

    def get_question(self, question_id: str) -> QuestionDetail:
        with self._session() as session:
            row = session.get(QuestionRow, question_id)
            if row is None:
                raise QuestionNotFound(question_id)
            reviews = session.scalars(
                select(ReviewRow).where(ReviewRow.question_id == question_id).order_by(ReviewRow.id)
            ).all()
            return QuestionDetail(
                batch=row.batch,
                question=GeneratedQuestion.model_validate(row.question),
                report=ValidationReport.model_validate(row.report),
                reviews=[_review(r) for r in reviews],
            )

    def add_review(self, question_id: str, review: ReviewIn) -> Review:
        if review.edited_question is not None and review.edited_question.id != question_id:
            raise InvalidReview("an edit must keep the same question id")
        with self._session.begin() as session:
            if session.get(QuestionRow, question_id) is None:
                raise QuestionNotFound(question_id)
            row = ReviewRow(
                question_id=question_id,
                action=review.action.value,
                reason=review.reason.value,
                key_correct=review.key_correct,
                ambiguous=review.ambiguous,
                true_difficulty=review.true_difficulty.value,
                explanation_score=review.explanation_score,
                notes=review.notes,
                reviewer=review.reviewer,
                edited_question=review.edited_question.model_dump(mode="json")
                if review.edited_question
                else None,
                created_at=datetime.now(UTC),
            )
            session.add(row)
            session.flush()
            return _review(row)

    def stats(self) -> Stats:
        with self._session() as session:
            by_decision = dict(
                session.execute(
                    select(QuestionRow.decision, func.count()).group_by(QuestionRow.decision)
                ).all()
            )
            ids = session.scalars(select(QuestionRow.id)).all()
            latest = _latest_actions(session, list(ids))
        actions: dict[str, int] = {}
        for action in latest.values():
            actions[action.value] = actions.get(action.value, 0) + 1
        return Stats(
            total=sum(by_decision.values()),
            reviewed=len(latest),
            by_decision=by_decision,
            by_review_action=actions,
        )


def _enable_foreign_keys(connection, _record) -> None:
    connection.execute("PRAGMA foreign_keys = ON")  # SQLite leaves them off by default


def _rows(records: Iterable[dict], batch: str) -> Iterable[QuestionRow]:
    now = datetime.now(UTC)
    for record in records:
        if not record.get("question") or not record.get("report"):
            continue  # a failed generation or validation: nothing to review
        question = GeneratedQuestion.model_validate(record["question"])
        report = ValidationReport.model_validate(record["report"])
        yield QuestionRow(
            id=question.id,
            batch=batch,
            topic=question.spec.topic,
            subtopic=question.spec.subtopic,
            difficulty=question.spec.difficulty.value,
            qtype=question.spec.qtype.value,
            decision=report.decision.value,
            question=question.model_dump(mode="json"),
            report=report.model_dump(mode="json"),
            loaded_at=now,
        )


def _latest_actions(session: Session, ids: list[str]) -> dict[str, ReviewAction]:
    if not ids:
        return {}
    latest_id = (
        select(func.max(ReviewRow.id))
        .where(ReviewRow.question_id.in_(ids))
        .group_by(ReviewRow.question_id)
    )
    rows = session.execute(
        select(ReviewRow.question_id, ReviewRow.action).where(ReviewRow.id.in_(latest_id))
    ).all()
    return {qid: ReviewAction(action) for qid, action in rows}


def _summary(row: QuestionRow, review_count: int, action: ReviewAction | None) -> QuestionSummary:
    return QuestionSummary(
        id=row.id,
        batch=row.batch,
        topic=row.topic,
        subtopic=row.subtopic,
        difficulty=row.difficulty,
        qtype=row.qtype,
        decision=Decision(row.decision),
        stem=row.question["stem"],
        reasons=list(row.report.get("reasons", [])),
        review_action=action,
        review_count=review_count,
    )


def _review(row: ReviewRow) -> Review:
    return Review(
        id=row.id,
        question_id=row.question_id,
        action=ReviewAction(row.action),
        reason=row.reason,
        key_correct=row.key_correct,
        ambiguous=row.ambiguous,
        true_difficulty=row.true_difficulty,
        explanation_score=row.explanation_score,
        notes=row.notes,
        reviewer=row.reviewer,
        edited_question=row.edited_question,
        created_at=row.created_at.isoformat(),
    )
