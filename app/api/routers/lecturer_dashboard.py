from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import require_lecturer
from app.core.database import get_db
from app.core.security import hash_password, utcnow
from app.models import (
    AttemptStatus,
    CandidatePin,
    Course,
    Examination,
    ExaminationAttempt,
    ExaminationResult,
    ExaminationSession,
    ExaminationViolation,
    Question,
    QuestionOption,
    StudentAnswer,
    StudentProfile,
    User,
    UserRole,
)
from app.schemas.lecturer import (
    DashboardOverview,
    StudentCreate,
    StudentListResponse,
    StudentRow,
)
from app.schemas.lecturer_extra import StudentStatusUpdate
from app.services.audit import write_audit
from app.services.exam_results import finalize_expired_attempts
from app.services.lecturer_views import attempt_to_row, exam_to_out

router = APIRouter(prefix="/lecturer", tags=["Lecturer"])


def _active_exam(db: Session, course_id: Optional[uuid.UUID] = None) -> Optional[Examination]:
    query = select(Examination).where(Examination.status == "published")
    if course_id is not None:
        query = query.where(Examination.course_id == course_id)
    exam = db.scalar(
        query.options(selectinload(Examination.course)).order_by(Examination.starts_at.desc())
    )
    if exam:
        return exam
    fallback = select(Examination)
    if course_id is not None:
        fallback = fallback.where(Examination.course_id == course_id)
    return db.scalar(
        fallback.options(selectinload(Examination.course)).order_by(Examination.created_at.desc())
    )


@router.get("/dashboard", response_model=DashboardOverview)
def dashboard(
    db: Session = Depends(get_db),
    _lecturer: User = Depends(require_lecturer),
    course_id: Optional[uuid.UUID] = None,
) -> DashboardOverview:
    finalize_expired_attempts(db)
    total_students = (
        db.scalar(select(func.count(User.id)).where(User.role == UserRole.STUDENT.value)) or 0
    )
    exam = _active_exam(db, course_id)
    if exam is None:
        return DashboardOverview(
            total_students=total_students,
            not_started=total_students,
            in_progress=0,
            submitted=0,
            with_violations=0,
            active_examination=None,
        )

    attempts = db.scalars(
        select(ExaminationAttempt)
        .where(ExaminationAttempt.examination_id == exam.id)
        .options(selectinload(ExaminationAttempt.result))
    ).all()
    in_progress = sum(1 for attempt in attempts if attempt.status == AttemptStatus.IN_PROGRESS.value)
    submitted = sum(1 for attempt in attempts if attempt.status != AttemptStatus.IN_PROGRESS.value)
    with_violations = (
        db.scalar(
            select(func.count(func.distinct(ExaminationViolation.attempt_id))).where(
                ExaminationViolation.examination_id == exam.id
            )
        )
        or 0
    )
    results = [attempt.result for attempt in attempts if attempt.result is not None]
    average = round(sum(result.percentage for result in results) / len(results), 2) if results else None
    pass_rate = (
        round(sum(1 for result in results if result.passed) / len(results) * 100, 2)
        if results
        else None
    )
    return DashboardOverview(
        total_students=total_students,
        not_started=max(0, total_students - len(attempts)),
        in_progress=in_progress,
        submitted=submitted,
        with_violations=with_violations,
        average_score=average,
        pass_rate=pass_rate,
        active_examination=exam_to_out(db, exam),
    )


def _student_row(db: Session, student: User, attempt: Optional[ExaminationAttempt]) -> StudentRow:
    profile = student.student_profile
    result = attempt.result if attempt else None
    violations = (
        db.scalar(
            select(func.count(ExaminationViolation.id)).where(
                ExaminationViolation.attempt_id == attempt.id
            )
        )
        if attempt
        else 0
    ) or 0
    return StudentRow(
        id=student.id,
        full_name=student.full_name,
        registration_number=student.registration_number,
        email=student.email,
        programme=profile.programme if profile else None,
        is_active=student.is_active,
        attempt_id=attempt.id if attempt else None,
        attempt_status=attempt.status if attempt else None,
        started_at=attempt.started_at if attempt else None,
        submitted_at=attempt.submitted_at if attempt else None,
        score=result.score if result else None,
        total_marks=result.total_marks if result else None,
        percentage=result.percentage if result else None,
        grade=result.grade if result else None,
        violation_count=violations,
    )


@router.get("/students", response_model=StudentListResponse)
def list_students(
    search: Optional[str] = Query(default=None, max_length=200),
    programme: Optional[str] = None,
    examination_id: Optional[uuid.UUID] = None,
    db: Session = Depends(get_db),
    _lecturer: User = Depends(require_lecturer),
) -> StudentListResponse:
    finalize_expired_attempts(db)
    query = (
        select(User)
        .where(User.role == UserRole.STUDENT.value)
        .options(selectinload(User.student_profile))
        .order_by(User.full_name.asc())
    )
    if search:
        term = f"%{search.strip()}%"
        query = query.where(
            or_(
                User.full_name.ilike(term),
                User.registration_number.ilike(term),
                User.email.ilike(term),
            )
        )
    if programme:
        query = query.join(StudentProfile).where(StudentProfile.programme == programme)
    students = db.scalars(query).all()

    exam_id = examination_id
    if exam_id is None:
        exam = _active_exam(db)
        exam_id = exam.id if exam else None
    attempts_by_student: dict[uuid.UUID, ExaminationAttempt] = {}
    if exam_id:
        attempts = db.scalars(
            select(ExaminationAttempt)
            .where(ExaminationAttempt.examination_id == exam_id)
            .options(selectinload(ExaminationAttempt.result))
        ).all()
        attempts_by_student = {attempt.student_id: attempt for attempt in attempts}

    rows = [
        _student_row(db, student, attempts_by_student.get(student.id)) for student in students
    ]
    return StudentListResponse(students=rows, total=len(rows))


@router.post("/students", response_model=StudentRow, status_code=status.HTTP_201_CREATED)
def create_student(
    payload: StudentCreate,
    request: Request,
    db: Session = Depends(get_db),
    lecturer: User = Depends(require_lecturer),
) -> StudentRow:
    existing = db.scalar(
        select(User).where(
            or_(
                User.registration_number == payload.registration_number,
                User.email == payload.email.lower() if payload.email else False,
            )
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with that registration number or email already exists",
        )
    user = User(
        full_name=payload.full_name.strip(),
        registration_number=payload.registration_number,
        email=payload.email.lower() if payload.email else None,
        password_hash=hash_password(payload.password),
        role=UserRole.STUDENT.value,
        is_active=True,
    )
    db.add(user)
    db.flush()
    db.add(
        StudentProfile(
            user_id=user.id,
            programme=payload.programme,
            admission_year=payload.admission_year,
            phone=payload.phone,
        )
    )
    write_audit(
        db,
        actor_id=lecturer.id,
        action="STUDENT_CREATED",
        entity_type="user",
        entity_id=str(user.id),
        details={"registration_number": payload.registration_number},
        request=request,
    )
    db.commit()
    db.refresh(user)
    return _student_row(db, user, None)


@router.patch("/students/{student_id}/status", response_model=StudentRow)
def update_student_status(
    student_id: uuid.UUID,
    payload: StudentStatusUpdate,
    request: Request,
    db: Session = Depends(get_db),
    lecturer: User = Depends(require_lecturer),
) -> StudentRow:
    student = db.get(User, student_id)
    if student is None or student.role != UserRole.STUDENT.value:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found")
    student.is_active = payload.is_active
    write_audit(
        db,
        actor_id=lecturer.id,
        action="STUDENT_STATUS_CHANGED",
        entity_type="user",
        entity_id=str(student.id),
        details={"is_active": payload.is_active},
        request=request,
    )
    db.commit()
    return _student_row(db, student, None)


@router.get("/students/{student_id}")
def student_detail(
    student_id: uuid.UUID,
    db: Session = Depends(get_db),
    _lecturer: User = Depends(require_lecturer),
) -> dict:
    student = db.scalar(
        select(User)
        .where(User.id == student_id, User.role == UserRole.STUDENT.value)
        .options(selectinload(User.student_profile))
    )
    if student is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Student not found")
    attempts = db.scalars(
        select(ExaminationAttempt)
        .where(ExaminationAttempt.student_id == student.id)
        .options(
            selectinload(ExaminationAttempt.result),
            selectinload(ExaminationAttempt.examination).selectinload(Examination.course),
        )
        .order_by(ExaminationAttempt.started_at.desc())
    ).all()
    violation_rows = db.execute(
        select(
            ExaminationViolation.attempt_id,
            ExaminationViolation.violation_type,
            func.count(ExaminationViolation.id),
            func.max(ExaminationViolation.severity),
            func.min(ExaminationViolation.occurred_at),
            func.max(ExaminationViolation.occurred_at),
        )
        .where(ExaminationViolation.student_id == student.id)
        .group_by(ExaminationViolation.attempt_id, ExaminationViolation.violation_type)
    ).all()
    return {
        "student": {
            "id": str(student.id),
            "full_name": student.full_name,
            "registration_number": student.registration_number,
            "email": student.email,
            "is_active": student.is_active,
            "programme": student.student_profile.programme if student.student_profile else None,
            "admission_year": student.student_profile.admission_year if student.student_profile else None,
            "phone": student.student_profile.phone if student.student_profile else None,
            "created_at": student.created_at,
        },
        "history": [
            {
                "attempt_id": str(attempt.id),
                "examination_id": str(attempt.examination_id),
                "examination_title": attempt.examination.title,
                "course_code": attempt.examination.course.code,
                "status": attempt.status,
                "started_at": attempt.started_at,
                "submitted_at": attempt.submitted_at,
                "score": attempt.result.score if attempt.result else None,
                "total_marks": attempt.result.total_marks if attempt.result else None,
                "percentage": attempt.result.percentage if attempt.result else None,
                "grade": attempt.result.grade if attempt.result else None,
                "passed": attempt.result.passed if attempt.result else None,
                "time_spent_seconds": attempt.result.time_spent_seconds if attempt.result else None,
            }
            for attempt in attempts
        ],
        "violations": [
            {
                "attempt_id": str(row[0]),
                "violation_type": row[1],
                "occurrences": row[2],
                "severity": row[3],
                "first_occurrence": row[4],
                "last_occurrence": row[5],
            }
            for row in violation_rows
        ],
    }


@router.get("/programmes", response_model=list[str])
def list_programmes(
    db: Session = Depends(get_db), _lecturer: User = Depends(require_lecturer)
) -> list[str]:
    programmes = db.scalars(
        select(StudentProfile.programme).distinct().order_by(StudentProfile.programme)
    ).all()
    return [programme for programme in programmes if programme]


@router.get("/courses")
def list_courses(
    db: Session = Depends(get_db), _lecturer: User = Depends(require_lecturer)
) -> list[dict]:
    courses = db.scalars(select(Course).order_by(Course.code.asc())).all()
    return [
        {"id": str(course.id), "code": course.code, "title": course.title}
        for course in courses
    ]


class CourseCreate(BaseModel):
    code: str = Field(min_length=2, max_length=30)
    title: str = Field(min_length=3, max_length=200)


@router.post("/courses", status_code=status.HTTP_201_CREATED)
def create_course(
    payload: CourseCreate,
    request: Request,
    db: Session = Depends(get_db),
    lecturer: User = Depends(require_lecturer),
) -> dict:
    """Add a new course unit. The lecturer then selects it, adds questions,
    creates/publishes its examination and sets its exam PIN for students."""
    code = payload.code.strip().upper()
    existing = db.scalar(select(Course).where(func.upper(Course.code) == code))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Course unit {code} already exists",
        )
    course = Course(
        code=code,
        title=payload.title.strip(),
        school="School of Computing and Informatics",
        department="Department of Computer Science",
        description="",
        created_by=lecturer.id,
    )
    db.add(course)
    db.flush()
    write_audit(
        db,
        actor_id=lecturer.id,
        action="COURSE_CREATED",
        entity_type="course",
        entity_id=str(course.id),
        details={"code": code, "title": course.title},
        request=request,
    )
    db.commit()
    return {"id": str(course.id), "code": course.code, "title": course.title}


@router.delete("/courses/{course_id}")
def delete_course(
    course_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
    lecturer: User = Depends(require_lecturer),
) -> dict:
    """Delete a course unit and ALL its data: examinations, questions,
    candidate PINs, attempts, answers, results, sessions and violations.
    Permanent and audited. The unit code becomes available again."""
    course = db.get(Course, course_id)
    if course is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
    code = course.code
    exams = db.scalars(select(Examination).where(Examination.course_id == course.id)).all()
    exam_ids = [e.id for e in exams]
    attempt_count = 0
    if exam_ids:
        attempt_ids = [
            a.id
            for a in db.scalars(
                select(ExaminationAttempt).where(ExaminationAttempt.examination_id.in_(exam_ids))
            ).all()
        ]
        attempt_count = len(attempt_ids)
        if attempt_ids:
            db.execute(delete(StudentAnswer).where(StudentAnswer.attempt_id.in_(attempt_ids)))
            db.execute(delete(ExaminationResult).where(ExaminationResult.attempt_id.in_(attempt_ids)))
            db.execute(delete(ExaminationSession).where(ExaminationSession.attempt_id.in_(attempt_ids)))
            db.execute(delete(ExaminationViolation).where(ExaminationViolation.examination_id.in_(exam_ids)))
            db.execute(delete(ExaminationAttempt).where(ExaminationAttempt.id.in_(attempt_ids)))
        db.execute(delete(CandidatePin).where(CandidatePin.examination_id.in_(exam_ids)))
        db.execute(delete(Examination).where(Examination.id.in_(exam_ids)))
    questions = db.scalars(select(Question).where(Question.course_id == course.id)).all()
    question_count = len(questions)
    if questions:
        qids = [q.id for q in questions]
        db.execute(delete(QuestionOption).where(QuestionOption.question_id.in_(qids)))
        db.execute(delete(Question).where(Question.id.in_(qids)))
    db.delete(course)
    db.flush()
    write_audit(
        db,
        actor_id=lecturer.id,
        action="COURSE_DELETED",
        entity_type="course",
        entity_id=str(course.id),
        details={
            "code": code,
            "examinations": len(exam_ids),
            "questions": question_count,
            "attempts": attempt_count,
        },
        request=request,
    )
    db.commit()
    return {
        "deleted": True,
        "code": code,
        "examinations": len(exam_ids),
        "questions": question_count,
        "attempts": attempt_count,
    }
