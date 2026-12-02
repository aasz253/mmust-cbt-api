from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel

from app.schemas.auth import UserMe
from app.schemas.exam import ExamSummary, ResultPublic


class StudentStats(BaseModel):
    examinations_available: int
    completed: int
    results_released: int
    average_percentage: Optional[float] = None


class StudentMeResponse(BaseModel):
    user: UserMe
    stats: StudentStats


class StudentExaminationsResponse(BaseModel):
    examinations: list[ExamSummary]
    total: int


class StudentResultsResponse(BaseModel):
    results: list[ResultPublic]
    total: int


class HistoryItem(BaseModel):
    attempt_id: uuid.UUID
    examination_id: uuid.UUID
    examination_title: str
    course_code: str
    course_title: str
    status: str
    started_at: datetime
    submitted_at: Optional[datetime]
    score: Optional[int]
    total_marks: Optional[int]
    percentage: Optional[float]
    grade: Optional[str]
    passed: Optional[bool]
    results_released: bool
    violations: int


class StudentHistoryResponse(BaseModel):
    history: list[HistoryItem]
    total: int
