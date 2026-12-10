"""Seed the MMUST CBT database with the courses, examiner and examination questions.

Candidates sit examinations by entering their full name and registration number
on the entry page; no student accounts are stored in the database.


Run from the backend directory:
    .venv/bin/python seed.py

The script is idempotent: existing records are updated rather than duplicated.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.security import hash_password, utcnow
from app.models import (
    Course,
    Examination,
    LecturerProfile,
    Question,
    QuestionOption,
    User,
    UserRole,
)
from app.services.grading import DEFAULT_GRADING_SCALE
from app.services.settings import get_examination_defaults, get_settings_row

LECTURER_NAME = "Waliaro M. Apollo"
LECTURER_EMAIL = "awaliaro@mmust.ac.ke"
LECTURER_STAFF_NUMBER = "SPD004"
LECTURER_PHONE = "0700176843"
LECTURER_OFFICE = "SPD004"

# No seeded student accounts: candidates are identified by the full name and
# registration number entered on the examination entry page (stored on the attempt).

def _get_or_create_user(db: Session, *, email: str, full_name: str, role: str) -> User:
    user = db.scalar(select(User).where(User.email == email.lower()))
    if user is None:
        user = User(
            email=email.lower(),
            full_name=full_name,
            password_hash=hash_password(settings.seed_lecturer_password),
            role=role,
            is_active=True,
        )
        db.add(user)
        db.flush()
    else:
        user.full_name = full_name
        user.role = role
        user.is_active = True
    return user


def seed() -> None:
    db = SessionLocal()
    try:
        lecturer = _get_or_create_user(
            db,
            email=LECTURER_EMAIL,
            full_name=LECTURER_NAME,
            role=UserRole.LECTURER.value,
        )
        lecturer.password_hash = hash_password(settings.seed_lecturer_password)
        if lecturer.lecturer_profile is None:
            db.add(
                LecturerProfile(
                    user_id=lecturer.id,
                    staff_number=LECTURER_STAFF_NUMBER,
                    phone=LECTURER_PHONE,
                    office=LECTURER_OFFICE,
                    department="Department of Computer Science",
                )
            )
        else:
            lecturer.lecturer_profile.staff_number = LECTURER_STAFF_NUMBER
            lecturer.lecturer_profile.phone = LECTURER_PHONE
            lecturer.lecturer_profile.office = LECTURER_OFFICE
        db.flush()

        from bcs_seed import ensure_bcs

        bcs_counts = ensure_bcs(db, lecturer)

        get_settings_row(db)
        defaults = get_examination_defaults(db)
        defaults["default_duration_minutes"] = 50
        db.commit()

        print("Seed complete")
        print(f"Lecturer: {LECTURER_EMAIL} (staff {LECTURER_STAFF_NUMBER})")
        print("Students: 0 (candidates enter name + registration number; no DB student accounts)")
        for code, count in bcs_counts.items():
            print(f"{code}: {count} questions, published CAT")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    seed()
