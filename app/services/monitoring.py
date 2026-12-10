from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ExaminationAttempt, ExaminationViolation, ViolationSeverity, ViolationType

WARNINGS = {
    ViolationType.FULLSCREEN_EXIT.value: (
        "WARNING: You have exited examination fullscreen mode. This event has been "
        "recorded and reported to your lecturer. Return to fullscreen to continue."
    ),
    ViolationType.CAMERA_NOT_ENABLED.value: (
        "WARNING: Your camera is not enabled. This examination requires camera access. "
        "Allow camera access to continue; this event has been recorded."
    ),
    ViolationType.CAMERA_OFF.value: (
        "WARNING: Your camera was turned off or disconnected during the examination. "
        "This event has been recorded. Turn your camera back on immediately."
    ),
    ViolationType.TAB_SWITCH.value: (
        "WARNING: You switched away from the examination tab. The time away from the "
        "examination has been recorded and reported to your lecturer."
    ),
    ViolationType.WINDOW_BLUR.value: (
        "WARNING: The examination window lost focus. This event has been recorded. "
        "Keep the examination window active until you submit."
    ),
    ViolationType.PAGE_RELOAD.value: (
        "WARNING: A page reload was detected during your examination. This event has "
        "been recorded. Your timer was not restarted."
    ),
    ViolationType.CONNECTION_INTERRUPTION.value: (
        "WARNING: A connection interruption was detected. Your answers are saved on the "
        "server. Check your connection and continue."
    ),
    ViolationType.FAILED_SUBMISSION.value: (
        "WARNING: An attempt to submit failed. Please try again. The event has been recorded."
    ),
    ViolationType.UNEXPECTED_NAVIGATION.value: (
        "WARNING: Unexpected examination navigation was detected and recorded."
    ),
}

DEFAULT_WARNING = (
    "WARNING: Suspicious examination activity was recorded and reported to your lecturer."
)


def calculate_severity(
    db: Session, attempt: ExaminationAttempt, violation_type: str
) -> str:
    db.flush()
    previous = db.scalar(
        select(func.count(ExaminationViolation.id)).where(
            ExaminationViolation.attempt_id == attempt.id,
            ExaminationViolation.violation_type == violation_type,
        )
    ) or 0
    occurrence = previous + 1
    total = db.scalar(
        select(func.count(ExaminationViolation.id)).where(
            ExaminationViolation.attempt_id == attempt.id
        )
    ) or 0

    if violation_type == ViolationType.FULLSCREEN_EXIT.value:
        severity = (
            ViolationSeverity.HIGH.value
            if occurrence >= 3
            else ViolationSeverity.MEDIUM.value
            if occurrence == 2
            else ViolationSeverity.LOW.value
        )
    elif violation_type == ViolationType.TAB_SWITCH.value:
        severity = (
            ViolationSeverity.HIGH.value
            if occurrence >= 5
            else ViolationSeverity.MEDIUM.value
            if occurrence >= 2
            else ViolationSeverity.LOW.value
        )
    elif violation_type == ViolationType.WINDOW_BLUR.value:
        severity = (
            ViolationSeverity.MEDIUM.value if occurrence >= 5 else ViolationSeverity.LOW.value
        )
    elif violation_type in {
        ViolationType.CAMERA_NOT_ENABLED.value,
        ViolationType.CAMERA_OFF.value,
    }:
        severity = (
            ViolationSeverity.HIGH.value
            if occurrence >= 2
            else ViolationSeverity.MEDIUM.value
        )
    elif violation_type in {
        ViolationType.PAGE_RELOAD.value,
        ViolationType.CONNECTION_INTERRUPTION.value,
        ViolationType.FAILED_SUBMISSION.value,
        ViolationType.UNEXPECTED_NAVIGATION.value,
    }:
        severity = ViolationSeverity.MEDIUM.value
    else:
        severity = ViolationSeverity.HIGH.value

    if total >= 12:
        severity = ViolationSeverity.HIGH.value
    elif total >= 6 and severity == ViolationSeverity.LOW.value:
        severity = ViolationSeverity.MEDIUM.value
    return severity


def warning_for(violation_type: str) -> str:
    return WARNINGS.get(violation_type, DEFAULT_WARNING)
