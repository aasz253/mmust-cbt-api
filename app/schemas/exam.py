from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class CourseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    title: str
    school: str
    department: str


class ExamSummary(BaseModel):
    id: uuid.UUID
    title: str
    academic_year: str
    semester: str
    duration_minutes: int
    question_count: int
    marks_per_question: int
    total_marks: int
    pass_mark_percentage: int
    starts_at: datetime
    closes_at: datetime
    status: str
    results_released: bool
    course: CourseOut
    attempt_status: Optional[str] = None
    score: Optional[int] = None
    percentage: Optional[float] = None
    grade: Optional[str] = None


class ExamDetail(ExamSummary):
    instructions: str
    randomize_questions: bool
    randomize_options: bool
    lecturer_name: Optional[str] = None
    lecturer_email: Optional[str] = None
    lecturer_phone: Optional[str] = None
    lecture_room: Optional[str] = None


class OptionPublic(BaseModel):
    id: uuid.UUID
    label: str
    text: str


class QuestionPublic(BaseModel):
    id: uuid.UUID
    number: int
    topic: str
    question_text: str
    question_type: str = "mcq"
    marks: Optional[int] = None
    options: list[OptionPublic] = []


class AnswerState(BaseModel):
    question_id: uuid.UUID
    selected_option_id: Optional[uuid.UUID] = None
    is_flagged: bool = False
    answer_text: Optional[str] = None


class AttemptState(BaseModel):
    attempt_id: uuid.UUID
    examination_id: uuid.UUID
    status: str
    started_at: datetime
    deadline_at: datetime
    server_time: datetime
    seconds_remaining: int
    current_question_index: int
    questions: list[QuestionPublic]
    answers: list[AnswerState]
    total_questions: int
    answered_count: int
    flagged_count: int
    token: Optional[str] = None
    candidate_full_name: Optional[str] = None
    candidate_registration_number: Optional[str] = None


class CandidateStartRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=255)
    registration_number: str = Field(min_length=3, max_length=50)
    pin: Optional[str] = Field(default=None, max_length=32)


class CandidateStartByPinRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=255)
    registration_number: str = Field(min_length=3, max_length=50)
    pin: str = Field(min_length=4, max_length=32)


class AnswerSaveRequest(BaseModel):
    question_id: uuid.UUID
    selected_option_id: Optional[uuid.UUID] = None
    is_flagged: Optional[bool] = None
    current_question_index: Optional[int] = Field(default=None, ge=0)
    answer_text: Optional[str] = Field(default=None, max_length=5000)


class AnswerSaveResponse(BaseModel):
    saved: bool
    answered_count: int
    flagged_count: int
    saved_at: datetime
    seconds_remaining: int


class HeartbeatRequest(BaseModel):
    current_question_index: Optional[int] = Field(default=None, ge=0)
    client_answered_count: Optional[int] = Field(default=None, ge=0)


class HeartbeatResponse(BaseModel):
    server_time: datetime
    seconds_remaining: int
    status: str
    answered_count: int


class SubmitRequest(BaseModel):
    confirm: bool = True


class ResultPublic(BaseModel):
    examination_title: str
    course_code: str
    course_title: str
    score: int
    total_marks: int
    percentage: float
    grade: str
    passed: bool
    pass_mark_percentage: int
    submitted_at: datetime
    time_spent_seconds: int
    results_released: bool
    attempt_status: str
    violation_count: int


class SubmitResponse(BaseModel):
    submitted: bool
    attempt_id: uuid.UUID
    submitted_at: datetime
    already_submitted: bool = False
    result_visible: bool
    result: Optional[ResultPublic] = None
    message: str


class AnswerEvaluation(BaseModel):
    question_id: uuid.UUID
    awarded_marks: int = Field(ge=0, le=100)


class AttemptEvaluationRequest(BaseModel):
    evaluations: list[AnswerEvaluation] = Field(min_length=1, max_length=300)


class AttemptEvaluationResponse(BaseModel):
    attempt_id: uuid.UUID
    score: int
    total_marks: int
    percentage: float
    grade: str
    passed: bool
    awarded_marks: dict[str, int] = {}


ViolationTypeLiteral = Literal[
    "FULLSCREEN_EXIT",
    "TAB_SWITCH",
    "WINDOW_BLUR",
    "PAGE_RELOAD",
    "UNEXPECTED_NAVIGATION",
    "CONNECTION_INTERRUPTION",
    "FAILED_SUBMISSION",
    "SUSPICIOUS_ACTIVITY",
    "REPEATED_FULLSCREEN_EXIT",
    "CAMERA_NOT_ENABLED",
    "CAMERA_OFF",
]


class ViolationCreate(BaseModel):
    violation_type: ViolationTypeLiteral
    occurred_at: Optional[datetime] = None
    duration_seconds: Optional[int] = Field(default=None, ge=0, le=86400)
    details: Optional[dict[str, Any]] = None


class ViolationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    violation_type: str
    severity: str
    occurred_at: datetime
    duration_seconds: Optional[int] = None
    details: Optional[dict[str, Any]] = None
    review_status: str
    review_notes: Optional[str] = None


class ViolationCreateResponse(BaseModel):
    recorded: bool
    violation: ViolationOut
    total_violations: int
    severity: str
    warning: str
