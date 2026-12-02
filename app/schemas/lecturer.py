from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator


class DashboardOverview(BaseModel):
    total_students: int
    not_started: int
    in_progress: int
    submitted: int
    with_violations: int
    average_score: Optional[float] = None
    pass_rate: Optional[float] = None
    active_examination: Optional["LecturerExamOut"] = None


class StudentCreate(BaseModel):
    full_name: str = Field(min_length=3, max_length=255)
    registration_number: str = Field(min_length=3, max_length=50)
    email: Optional[EmailStr] = None
    programme: str = Field(min_length=3, max_length=180)
    password: str = Field(min_length=8, max_length=128)
    admission_year: Optional[int] = Field(default=None, ge=2000, le=2100)
    phone: Optional[str] = Field(default=None, max_length=30)

    @field_validator("registration_number")
    @classmethod
    def uppercase_registration(cls, value: str) -> str:
        return value.strip().upper()


class StudentRow(BaseModel):
    id: uuid.UUID
    full_name: str
    registration_number: Optional[str]
    email: Optional[str]
    programme: Optional[str]
    is_active: bool
    attempt_id: Optional[uuid.UUID] = None
    attempt_status: Optional[str] = None
    started_at: Optional[datetime] = None
    submitted_at: Optional[datetime] = None
    score: Optional[int] = None
    total_marks: Optional[int] = None
    percentage: Optional[float] = None
    grade: Optional[str] = None
    violation_count: int = 0


class StudentListResponse(BaseModel):
    students: list[StudentRow]
    total: int


class QuestionOptionIn(BaseModel):
    label: str = Field(min_length=1, max_length=5)
    text: str = Field(min_length=1, max_length=2000)
    is_correct: bool = False

    @field_validator("label")
    @classmethod
    def normalize_label(cls, value: str) -> str:
        return value.strip().upper()


class QuestionCreate(BaseModel):
    course_id: uuid.UUID
    topic: str = Field(min_length=2, max_length=150)
    question_text: str = Field(min_length=5, max_length=5000)
    explanation: Optional[str] = Field(default=None, max_length=5000)
    difficulty: str = "medium"
    is_active: bool = True
    question_type: str = "mcq"
    marks: int = Field(default=1, ge=1, le=100)
    options: Optional[list[QuestionOptionIn]] = None

    @model_validator(mode="after")
    def validate_question(self) -> "QuestionCreate":
        question_type = (self.question_type or "mcq").strip().lower()
        if question_type == "open_ended":
            self.question_type = "open_ended"
            self.options = self.options or []
            return self
        if self.options is None or len(self.options) < 2:
            raise ValueError("Multiple choice questions require at least two options")
        correct = [option for option in self.options if option.is_correct]
        if len(correct) != 1:
            raise ValueError("Exactly one option must be marked as correct")
        labels = [option.label for option in self.options]
        if len(labels) != len(set(labels)):
            raise ValueError("Option labels must be unique")
        return self


class QuestionUpdate(BaseModel):
    topic: Optional[str] = Field(default=None, min_length=2, max_length=150)
    question_text: Optional[str] = Field(default=None, min_length=5, max_length=5000)
    explanation: Optional[str] = Field(default=None, max_length=5000)
    difficulty: Optional[str] = None
    is_active: Optional[bool] = None
    question_type: Optional[str] = None
    marks: Optional[int] = Field(default=None, ge=1, le=100)
    options: Optional[list[QuestionOptionIn]] = None

    @model_validator(mode="after")
    def validate_question(self) -> "QuestionUpdate":
        question_type = (self.question_type or "mcq").strip().lower()
        if question_type == "open_ended":
            self.question_type = "open_ended"
            if self.options is not None and len(self.options) < 1:
                self.options = []
            return self
        if self.options is not None:
            if len(self.options) < 2:
                raise ValueError("Multiple choice questions require at least two options")
            correct = [option for option in self.options if option.is_correct]
            if len(correct) != 1:
                raise ValueError("Exactly one option must be marked as correct")
            labels = [option.label for option in self.options]
            if len(labels) != len(set(labels)):
                raise ValueError("Option labels must be unique")
        return self


class QuestionOptionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    label: str
    text: str = Field(validation_alias="option_text")
    is_correct: bool


class QuestionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    course_id: uuid.UUID
    topic: str
    question_text: str
    explanation: Optional[str]
    difficulty: str
    is_active: bool
    question_type: str = "mcq"
    marks: int = 1
    options: list[QuestionOptionOut] = []


class QuestionListResponse(BaseModel):
    questions: list[QuestionOut]
    total: int


class CandidateAttemptRow(BaseModel):
    attempt_id: uuid.UUID
    registration_number: Optional[str]
    full_name: Optional[str]
    status: str
    started_at: datetime
    submitted_at: Optional[datetime]
    score: Optional[int] = None
    total_marks: Optional[int] = None
    percentage: Optional[float] = None
    grade: Optional[str] = None
    violation_count: int = 0


class ExaminationCandidatesResponse(BaseModel):
    examination: Optional[LecturerExamOut] = None
    candidates: list[CandidateAttemptRow]
    total: int


class GradeBand(BaseModel):
    grade: str = Field(min_length=1, max_length=5)
    min: int = Field(ge=0, le=100)
    max: int = Field(ge=0, le=100)

    @model_validator(mode="after")
    def valid_range(self) -> "GradeBand":
        if self.min > self.max:
            raise ValueError("min cannot be greater than max")
        return self


class ExamCreate(BaseModel):
    course_id: uuid.UUID
    title: str = Field(min_length=5, max_length=220)
    academic_year: str = "2026/2027"
    semester: str = "I"
    instructions: str = Field(min_length=20)
    duration_minutes: int = Field(default=50, ge=1, le=480)
    starts_at: datetime
    closes_at: datetime
    question_count: int = Field(default=30, ge=1, le=300)
    marks_per_question: int = Field(default=1, ge=1, le=100)
    pass_mark_percentage: int = Field(default=40, ge=0, le=100)
    randomize_questions: bool = True
    randomize_options: bool = True
    grading_scale: Optional[list[GradeBand]] = None

    @model_validator(mode="after")
    def dates_in_order(self) -> "ExamCreate":
        if self.closes_at <= self.starts_at:
            raise ValueError("Closing time must be after the start time")
        return self


class ExamUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=5, max_length=220)
    academic_year: Optional[str] = None
    semester: Optional[str] = None
    instructions: Optional[str] = Field(default=None, min_length=20)
    duration_minutes: Optional[int] = Field(default=None, ge=1, le=480)
    starts_at: Optional[datetime] = None
    closes_at: Optional[datetime] = None
    question_count: Optional[int] = Field(default=None, ge=1, le=300)
    marks_per_question: Optional[int] = Field(default=None, ge=1, le=100)
    pass_mark_percentage: Optional[int] = Field(default=None, ge=0, le=100)
    randomize_questions: Optional[bool] = None
    randomize_options: Optional[bool] = None
    grading_scale: Optional[list[GradeBand]] = None


class CourseBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    title: str


class LecturerExamOut(BaseModel):
    id: uuid.UUID
    title: str
    academic_year: str
    semester: str
    instructions: str
    duration_minutes: int
    starts_at: datetime
    closes_at: datetime
    question_count: int
    marks_per_question: int
    pass_mark_percentage: int
    randomize_questions: bool
    randomize_options: bool
    status: str
    results_released: bool
    grading_scale: Optional[list[GradeBand]] = None
    course: CourseBrief
    available_questions: int = 0
    attempt_count: int = 0


class ExamListResponse(BaseModel):
    examinations: list[LecturerExamOut]
    total: int


class AttemptMonitorRow(BaseModel):
    attempt_id: uuid.UUID
    student_id: uuid.UUID
    student_name: str
    registration_number: Optional[str]
    programme: Optional[str]
    status: str
    started_at: datetime
    deadline_at: datetime
    submitted_at: Optional[datetime]
    seconds_remaining: int
    score: Optional[int] = None
    total_marks: Optional[int] = None
    percentage: Optional[float] = None
    grade: Optional[str] = None
    violation_count: int
    last_seen_at: Optional[datetime] = None


class AttemptListResponse(BaseModel):
    attempts: list[AttemptMonitorRow]
    total: int
    examination: Optional[LecturerExamOut] = None


class AttemptAnswerDetail(BaseModel):
    question_id: uuid.UUID
    question_number: int
    question_text: str
    selected_option: Optional[str]
    selected_label: Optional[str]
    answered_at: Optional[datetime]
    is_flagged: bool


class AttemptDetail(BaseModel):
    attempt: AttemptMonitorRow
    answers: list[AttemptAnswerDetail]
    violations: list["ViolationMonitorRow"]


class ResultRow(BaseModel):
    no: int
    attempt_id: uuid.UUID
    student_id: uuid.UUID
    student_name: str
    registration_number: Optional[str]
    programme: Optional[str]
    score: int
    total_marks: int
    percentage: float
    grade: str
    passed: bool
    status: str
    submitted_at: datetime
    time_spent_seconds: int
    violations: int


class ResultsSummary(BaseModel):
    total_students: int
    sat: int
    passed: int
    failed: int
    average_score: Optional[float]
    highest_score: Optional[int]
    lowest_score: Optional[int]


class ResultsResponse(BaseModel):
    results: list[ResultRow]
    summary: ResultsSummary
    examination: Optional[LecturerExamOut] = None


class ViolationMonitorRow(BaseModel):
    id: uuid.UUID
    attempt_id: uuid.UUID
    student_id: uuid.UUID
    student_name: str
    registration_number: Optional[str]
    violation_type: str
    severity: str
    occurrences: int
    first_occurrence: datetime
    last_occurrence: datetime
    examination_status: str
    review_status: str
    reviewed_at: Optional[datetime] = None
    review_notes: Optional[str] = None


class ViolationListResponse(BaseModel):
    violations: list[ViolationMonitorRow]
    total: int


class ViolationReviewRequest(BaseModel):
    review_status: str = Field(pattern="^(pending|reviewed|escalated)$")
    notes: Optional[str] = Field(default=None, max_length=2000)


class AuditLogRow(BaseModel):
    id: uuid.UUID
    actor_id: Optional[uuid.UUID]
    action: str
    entity_type: Optional[str]
    entity_id: Optional[str]
    details: Optional[dict]
    created_at: datetime


class GradingSettings(BaseModel):
    grading_scale: list[GradeBand]


class SystemSettingsOut(BaseModel):
    grading_scale: list[GradeBand]
    default_duration_minutes: int
    default_pass_mark_percentage: int


class SystemSettingsUpdate(BaseModel):
    grading_scale: list[GradeBand]
    default_duration_minutes: int = Field(ge=1, le=480)
    default_pass_mark_percentage: int = Field(ge=0, le=100)

    @model_validator(mode="after")
    def validate_scale(self) -> "SystemSettingsUpdate":
        if not self.grading_scale:
            raise ValueError("At least one grade band is required")
        return self


class ExamPublishRequest(BaseModel):
    acknowledge_question_count: bool = True


DashboardOverview.model_rebuild()
AttemptDetail.model_rebuild()
