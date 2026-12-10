from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import ForeignKey, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin


class ExaminationCandidate(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "examination_candidates"

    examination_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("examinations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("examination_attempts.id", ondelete="CASCADE"), nullable=True, index=True
    )
    registration_number: Mapped[Optional[str]] = mapped_column(
        String(50), unique=True, index=True, nullable=True
    )
    full_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    examination: Mapped["Examination"] = relationship(back_populates="candidates")
    attempt: Mapped[Optional["ExaminationAttempt"]] = relationship(
        back_populates="candidate", foreign_keys=[candidate_id]
    )