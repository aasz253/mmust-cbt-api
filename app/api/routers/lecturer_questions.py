from __future__ import annotations

import csv
import io
import uuid
from typing import Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import require_lecturer
from app.core.database import get_db
from app.models import (
    AttemptStatus,
    Course,
    ExaminationAttempt,
    Question,
    QuestionOption,
    User,
)
from app.schemas.lecturer import (
    QuestionCreate,
    QuestionListResponse,
    QuestionOut,
    QuestionUpdate,
)
from pydantic import BaseModel, Field

from app.schemas.lecturer_extra import QuestionImportError, QuestionImportResponse
from app.services.ai_questions import AIQuestionError, generate_questions
from app.services.audit import write_audit

router = APIRouter(prefix="/lecturer/questions", tags=["Question bank"])


def _question_query():
    return select(Question).options(
        selectinload(Question.options),
        selectinload(Question.course),
    )


@router.get("", response_model=QuestionListResponse)
def list_questions(
    course_id: Optional[uuid.UUID] = None,
    search: Optional[str] = Query(default=None, max_length=200),
    include_inactive: bool = True,
    db: Session = Depends(get_db),
    _lecturer: User = Depends(require_lecturer),
) -> QuestionListResponse:
    query = _question_query()
    if course_id:
        query = query.where(Question.course_id == course_id)
    if not include_inactive:
        query = query.where(Question.is_active.is_(True))
    if search:
        term = f"%{search.strip()}%"
        query = query.where(
            or_(Question.question_text.ilike(term), Question.topic.ilike(term))
        )
    questions = db.scalars(query.order_by(Question.created_at.desc())).unique().all()
    return QuestionListResponse(
        questions=[QuestionOut.model_validate(question) for question in questions],
        total=len(questions),
    )


def _apply_options(db: Session, question: Question, options) -> None:
    existing = {option.label: option for option in question.options}
    incoming_labels = set()
    for item in options:
        incoming_labels.add(item.label)
        if item.label in existing:
            option = existing[item.label]
            option.option_text = item.text
            option.is_correct = item.is_correct
        else:
            db.add(
                QuestionOption(
                    question_id=question.id,
                    label=item.label,
                    option_text=item.text,
                    is_correct=item.is_correct,
                )
            )
    for label, option in existing.items():
        if label not in incoming_labels:
            db.delete(option)
    db.flush()


@router.post("", response_model=QuestionOut, status_code=status.HTTP_201_CREATED)
def create_question(
    payload: QuestionCreate,
    request: Request,
    db: Session = Depends(get_db),
    lecturer: User = Depends(require_lecturer),
) -> QuestionOut:
    course = db.get(Course, payload.course_id)
    if course is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
    question = Question(
        course_id=payload.course_id,
        created_by=lecturer.id,
        topic=payload.topic.strip(),
        question_text=payload.question_text.strip(),
        explanation=payload.explanation.strip() if payload.explanation else None,
        difficulty=payload.difficulty,
        is_active=payload.is_active,
    )
    db.add(question)
    db.flush()
    _apply_options(db, question, payload.options)
    write_audit(
        db,
        actor_id=lecturer.id,
        action="QUESTION_CREATED",
        entity_type="question",
        entity_id=str(question.id),
        details={"topic": question.topic},
        request=request,
    )
    db.commit()
    db.refresh(question)
    return QuestionOut.model_validate(question)


@router.put("/{question_id}", response_model=QuestionOut)
def update_question(
    question_id: uuid.UUID,
    payload: QuestionUpdate,
    request: Request,
    db: Session = Depends(get_db),
    lecturer: User = Depends(require_lecturer),
) -> QuestionOut:
    question = db.scalar(_question_query().where(Question.id == question_id))
    if question is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found")
    data = payload.model_dump(exclude_unset=True)
    options = data.pop("options", None)
    for field, value in data.items():
        setattr(question, field, value)
    if options is not None:
        from app.schemas.lecturer import QuestionOptionIn

        normalized = [QuestionOptionIn(**option) for option in options]
        _apply_options(db, question, normalized)
    write_audit(
        db,
        actor_id=lecturer.id,
        action="QUESTION_UPDATED",
        entity_type="question",
        entity_id=str(question.id),
        request=request,
    )
    db.commit()
    db.refresh(question)
    return QuestionOut.model_validate(question)


@router.delete("/{question_id}")
def delete_question(
    question_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
    lecturer: User = Depends(require_lecturer),
) -> dict:
    question = db.get(Question, question_id)
    if question is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found")
    from app.models import Examination

    active_attempts = (
        db.scalar(
            select(func.count(ExaminationAttempt.id))
            .join(Examination, Examination.id == ExaminationAttempt.examination_id)
            .where(
                Examination.course_id == question.course_id,
                ExaminationAttempt.status == AttemptStatus.IN_PROGRESS.value,
            )
        )
        or 0
    )
    if active_attempts:
        question.is_active = False
        message = (
            "Question is part of an active examination and was archived instead of deleted. "
            "It will not be used in future examinations."
        )
        action = "QUESTION_ARCHIVED"
    else:
        db.delete(question)
        message = "Question deleted"
        action = "QUESTION_DELETED"
    write_audit(
        db,
        actor_id=lecturer.id,
        action=action,
        entity_type="question",
        entity_id=str(question_id),
        request=request,
    )
    db.commit()
    return {"message": message}


class GenerateAIRequest(BaseModel):
    course_id: uuid.UUID
    topic: str = Field(min_length=2, max_length=150)
    count: int = Field(default=10, ge=1, le=50)
    difficulty: str = Field(default="medium", max_length=20)


@router.post("/generate-ai")
def generate_ai_questions(
    payload: GenerateAIRequest,
    request: Request,
    db: Session = Depends(get_db),
    lecturer: User = Depends(require_lecturer),
) -> dict:
    """Generate MCQs with a free OpenRouter model for the given topic/count.

    The lecturer enters one topic and how many questions (e.g. “create me
    15”); the service generates them, shuffles each question's options
    server-side, skips duplicates already in the bank, and saves the rest
    to this unit's question bank ready to use in an examination.
    """
    course = db.get(Course, payload.course_id)
    if course is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
    difficulty = payload.difficulty.strip().lower()
    if difficulty not in {"easy", "medium", "hard"}:
        difficulty = "medium"
    try:
        items = generate_questions(
            topic=payload.topic.strip(),
            count=payload.count,
            difficulty=difficulty,
            course_title=f"{course.code} {course.title}",
        )
    except AIQuestionError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)
        ) from exc
    existing_texts = {
        row[0].casefold()
        for row in db.execute(
            select(Question.question_text).where(Question.course_id == course.id)
        ).all()
    }
    created: list[dict] = []
    skipped = 0
    for item in items:
        if item["question_text"].casefold() in existing_texts:
            skipped += 1
            continue
        question = Question(
            course_id=course.id,
            created_by=lecturer.id,
            topic=payload.topic.strip(),
            question_text=item["question_text"],
            explanation="",
            difficulty=difficulty,
            question_type="mcq",
            marks=1,
            is_active=True,
        )
        db.add(question)
        db.flush()
        for label, option in zip("ABCD", item["options"]):
            db.add(
                QuestionOption(
                    question_id=question.id,
                    label=label,
                    option_text=option["text"],
                    is_correct=bool(option["is_correct"]),
                )
            )
        created.append(
            {
                "id": str(question.id),
                "topic": question.topic,
                "question_text": question.question_text,
            }
        )
        existing_texts.add(item["question_text"].casefold())
    write_audit(
        db,
        actor_id=lecturer.id,
        action="AI_QUESTIONS_GENERATED",
        entity_type="course",
        entity_id=str(course.id),
        details={
            "topic": payload.topic.strip(),
            "requested": payload.count,
            "created": len(created),
            "skipped_duplicates": skipped,
            "difficulty": difficulty,
        },
        request=request,
    )
    db.commit()
    return {"created": len(created), "skipped": skipped, "questions": created}


@router.post("/import", response_model=QuestionImportResponse)
async def import_questions(
    request: Request,
    course_id: uuid.UUID,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    lecturer: User = Depends(require_lecturer),
) -> QuestionImportResponse:
    course = db.get(Course, course_id)
    if course is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Upload a CSV file")
    raw = await file.read()
    if len(raw) > 2 * 1024 * 1024:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="CSV too large")
    try:
        decoded = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="CSV must be UTF-8 encoded")

    reader = csv.DictReader(io.StringIO(decoded))
    required = {
        "topic",
        "question",
        "option_a",
        "option_b",
        "option_c",
        "option_d",
        "correct_option",
    }
    if not reader.fieldnames or not required.issubset({name.strip().lower() for name in reader.fieldnames}):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "CSV columns must include: topic, question, option_a, option_b, option_c, "
                "option_d, correct_option (A-D), and optionally explanation, difficulty"
            ),
        )
    valid_payloads: list[QuestionCreate] = []
    errors: list[QuestionImportError] = []
    for row_number, raw_row in enumerate(reader, start=2):
        row = {(key or "").strip().lower(): (value or "").strip() for key, value in raw_row.items()}
        try:
            correct = row.get("correct_option", "").upper()
            if correct not in {"A", "B", "C", "D"}:
                raise ValueError("correct_option must be A, B, C or D")
            options = []
            for label in ["A", "B", "C", "D"]:
                text = row.get(f"option_{label.lower()}", "")
                if not text:
                    raise ValueError(f"option_{label.lower()} is required")
                options.append(
                    {"label": label, "text": text[:2000], "is_correct": label == correct}
                )
            payload = QuestionCreate(
                course_id=course.id,
                topic=row.get("topic") or "General",
                question_text=row.get("question") or "",
                explanation=row.get("explanation") or None,
                difficulty=(row.get("difficulty") or "medium").lower(),
                options=options,
            )
            valid_payloads.append(payload)
        except Exception as exc:
            errors.append(QuestionImportError(row=row_number, message=str(exc)[:300]))

    imported = 0
    for payload in valid_payloads:
        question = Question(
            course_id=course.id,
            created_by=lecturer.id,
            topic=payload.topic,
            question_text=payload.question_text,
            explanation=payload.explanation,
            difficulty=payload.difficulty,
            is_active=True,
        )
        db.add(question)
        db.flush()
        _apply_options(db, question, payload.options)
        imported += 1

    write_audit(
        db,
        actor_id=lecturer.id,
        action="QUESTIONS_IMPORTED",
        entity_type="course",
        entity_id=str(course.id),
        details={"imported": imported, "errors": len(errors)},
        request=request,
    )
    db.commit()
    return QuestionImportResponse(imported=imported, errors=errors)
