from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models import (
    Examination,
    ExaminationAttempt,
    ExaminationResult,
    Question,
    QuestionOption,
    StudentAnswer,
    User,
    StudentProfile,
)
from app.schemas.exam import ResultPublic
from app.services.exam_results import finalize_expired_attempts


def export_exam_submissions_as_doc(db: Session, exam_id: uuid.UUID) -> bytes:
    """Export all examination attempt submissions for an exam as a downloadable doc file.
    
    Generates a formatted text document containing:
    - Examination details
    - All candidate attempts with student info, answers, scores, and violations
    """
    finalize_expired_attempts(db)

    exam = db.scalar(
        select(Examination).where(Examination.id == exam_id)
    )
    if exam is None:
        raise ValueError("Examination not found")

    # Build examination header
    lines: list[str] = []
    lines.append("=" * 60)
    lines.append("EXAMINATION SUBMISSION RECORD")
    lines.append("=" * 60)
    lines.append("")
    lines.append(f"Examination: {exam.title}")
    lines.append(f"Course: {exam.course.code} — {exam.course.title}")
    lines.append(f"Academic Year: {exam.academic_year}")
    lines.append(f"Semester: {exam.semester}")
    lines.append(f"Duration: {exam.duration_minutes} minutes")
    lines.append(f"Total Marks: {exam.question_count * exam.marks_per_question}")
    lines.append(f"Pass Mark: {exam.pass_mark_percentage}%")
    lines.append(f"Status: {exam.status}")
    lines.append(f"Results Released: {'Yes' if exam.results_released else 'No'}")
    lines.append(f"Generated At: {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}")
    lines.append("")

    # Get all attempts for this examination
    attempts = db.scalars(
        select(ExaminationAttempt)
        .where(ExaminationAttempt.examination_id == exam_id)
        .options(
            selectinload(ExaminationAttempt.student).selectinload(
                User.student_profile
            ),
            selectinload(ExaminationAttempt.result),
            selectinload(ExaminationAttempt.answers),
            selectinload(ExaminationAttempt.examination),
        )
        .order_by(ExaminationAttempt.started_at.desc())
    ).all()

    lines.append("-" * 60)
    lines.append("CANDIDATE ATTEMPTS")
    lines.append("-" * 60)

    for attempt in attempts:
        student = attempt.student
        profile = student.student_profile if student else None
        result = attempt.result

        # Candidate info
        reg_number = (
            attempt.candidate_registration_number
            if attempt.candidate_registration_number
            else (profile.registration_number if profile else "N/A")
        )
        full_name = (
            attempt.candidate_full_name
            if attempt.candidate_full_name
            else (student.full_name if student else "Unknown")
        )

        lines.append("")
        lines.append("-" * 60)
        lines.append(f"Candidate: {full_name}")
        lines.append(f"Registration Number: {reg_number}")
        lines.append(f"Student ID: {attempt.student_id}")
        lines.append(f"Status: {attempt.status}")
        lines.append(f"Started At: {attempt.started_at}")
        lines.append(f"Submitted At: {attempt.submitted_at or 'Not submitted'}")
        if result:
            lines.append(f"Score: {result.score}/{result.total_marks}")
            lines.append(f"Percentage: {result.percentage}%")
            lines.append(f"Grade: {result.grade}")
            lines.append(f"Passed: {'Yes' if result.passed else 'No'}")
        lines.append(f"Time Spent: {attempt.result.time_spent_seconds // 60} minutes "
                      f"({attempt.result.time_spent_seconds} seconds)" if result
                      else "Time Spent: N/A")
        lines.append(f"Violations: {len(attempt.violations)}")

        # Answers summary
        lines.append("")
        lines.append(f"  Question Responses:")
        answered_count = sum(
            1 for a in attempt.answers if a.selected_option_id is not None
        )
        total_q = len(attempt.question_order)
        lines.append(
            f"    Answered: {answered_count}/{total_q} "
            f"({round(answered_count / total_q * 100) if total_q else 0}%)"
        )

        for answer in attempt.answers:
            question = answer.question
            if question is None:
                continue
            selected = None
            if answer.selected_option_id:
                selected_option = next(
                    (opt for opt in question.options if opt.id == answer.selected_option_id),
                    None,
                )
                if selected_option:
                    selected = f"{Qoption_label(selected_option.label)}: {selected_option.option_text[:60]}"
            lines.append(
                f"    Q{answer.question_number} ({question.topic}): "
                f"{selected or 'Unanswered'}"
            )

        # Violations detail
        if attempt.violations:
            lines.append("")
            lines.append("  Violations Recorded:")
            for v in attempt.violations:
                lines.append(
                    f"    - {v.violation_type} (severity: {v.severity}) "
                    f"at {v.occurred_at}"
                )

    lines.append("")
    lines.append("=" * 60)
    lines.append("END OF SUBMISSION RECORD")
    lines.append("=" * 60)

    import io
    doc_content = "\n".join(lines)
    return doc_content.encode("utf-8")


def Qoption_label(label: str) -> str:
    """Convert option label to readable form."""
    return label.strip().upper()


def generate_submission_download_response(
    db: Session, exam_id: uuid.UUID, filename: str = "exam_submissions.doc"
) -> dict:
    """Generate a downloadable doc file for exam submissions.
    
    Returns a dict suitable as a FastAPI response with media type and content-disposition.
    """
    doc_bytes = export_exam_submissions_as_doc(db, exam_id)
    
    import io
    from fastapi.responses import Response
    
    return {
        "content": doc_bytes,
        "media_type": "application/msword",
        "filename": filename,
    }