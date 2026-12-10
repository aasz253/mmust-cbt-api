from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.base import TimestampMixin, UUIDPrimaryKeyMixin


class CandidatePin(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Per-candidate exam PIN issued by the lecturer.

    Only the argon2 hash of the PIN is stored. When PINs exist for an
    examination, candidates must present their registration number plus
    the matching PIN to start/resume an attempt; without PINs configured
    the legacy name + registration-number flow is used.
    """

    __tablename__ = "candidate_pins"

    examination_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("examinations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    registration_number: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    pin_hash: Mapped[str] = mapped_column(String(255), nullable=False)

    __table_args__ = (
        UniqueConstraint("examination_id", "registration_number", name="uq_candidate_pin_exam_reg"),
    )

    examination: Mapped["Examination"] = relationship(back_populates="candidate_pins")
