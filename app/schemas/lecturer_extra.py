from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

from app.schemas.exam import ViolationOut


class StudentStatusUpdate(BaseModel):
    is_active: bool


class StudentDetailResponse(BaseModel):
    student: dict
    history: list[dict]
    violations: list[dict]


class ViolationReviewAllRequest(BaseModel):
    review_status: str = Field(pattern="^(pending|reviewed|escalated)$")
    notes: Optional[str] = Field(default=None, max_length=2000)


class ViolationTimelineItem(BaseModel):
    id: uuid.UUID
    attempt_id: uuid.UUID
    violation_type: str
    severity: str
    occurred_at: datetime
    duration_seconds: Optional[int]
    details: Optional[dict]
    review_status: str
    review_notes: Optional[str]


class QuestionImportError(BaseModel):
    row: int
    message: str


class QuestionImportResponse(BaseModel):
    imported: int
    errors: list[QuestionImportError]


class ReleaseResultsResponse(BaseModel):
    message: str
    results_released: bool
