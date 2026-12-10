from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin


class ExaminationAttempt(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "examination_attempts"

    examination_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("examinations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(20), default="in_progress", nullable=False, index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deadline_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_saved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    time_spent_seconds: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    question_order: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    option_order: Mapped[dict[str, list[str]]] = mapped_column(JSON, nullable=False)
    current_question_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    candidate_full_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    candidate_registration_number: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)

    __table_args__ = (
        UniqueConstraint("examination_id", "student_id", name="uq_attempt_exam_student"),
        UniqueConstraint("examination_id", "candidate_registration_number", name="uq_attempt_exam_candidate_reg"),
        Index("ix_attempts_exam_status", "examination_id", "status"),
    )

    examination: Mapped["Examination"] = relationship(back_populates="attempts")
    student: Mapped[Optional["User"]] = relationship(foreign_keys=[student_id])
    candidate: Mapped[Optional["ExaminationCandidate"]] = relationship(
        back_populates="attempt", foreign_keys="ExaminationCandidate.candidate_id"
    )
    answers: Mapped[list["StudentAnswer"]] = relationship(
        back_populates="attempt", cascade="all, delete-orphan"
    )
    violations: Mapped[list["ExaminationViolation"]] = relationship(
        back_populates="attempt", cascade="all, delete-orphan"
    )
    sessions: Mapped[list["ExaminationSession"]] = relationship(
        back_populates="attempt", cascade="all, delete-orphan"
    )
    result: Mapped[Optional["ExaminationResult"]] = relationship(
        back_populates="attempt", uselist=False, cascade="all, delete-orphan"
    )


class StudentAnswer(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "student_answers"

    attempt_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("examination_attempts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    question_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("questions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    selected_option_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("question_options.id", ondelete="SET NULL"), nullable=True
    )
    is_flagged: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    answered_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("attempt_id", "question_id", name="uq_answer_attempt_question"),
    )

    attempt: Mapped["ExaminationAttempt"] = relationship(back_populates="answers")
    question: Mapped["Question"] = relationship()
    selected_option: Mapped[Optional["QuestionOption"]] = relationship()
    answer_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    awarded_marks: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)


class ExaminationSession(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "examination_sessions"

    attempt_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("examination_attempts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    session_token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    user_agent: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    attempt: Mapped["ExaminationAttempt"] = relationship(back_populates="sessions")


class ExaminationResult(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "examination_results"

    attempt_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("examination_attempts.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
        index=True,
    )
    score: Mapped[int] = mapped_column(Integer, nullable=False)
    total_marks: Mapped[int] = mapped_column(Integer, nullable=False)
    percentage: Mapped[float] = mapped_column(nullable=False)
    grade: Mapped[str] = mapped_column(String(5), nullable=False)
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    time_spent_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    attempt: Mapped["ExaminationAttempt"] = relationship(back_populates="result")
