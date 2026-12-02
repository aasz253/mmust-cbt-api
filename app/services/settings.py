from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import SystemSetting
from app.services.grading import DEFAULT_GRADING_SCALE, normalize_scale

DEFAULT_SETTINGS_KEY = "examination_defaults"


def default_settings() -> dict:
    return {
        "grading_scale": [band.copy() for band in DEFAULT_GRADING_SCALE],
        "default_duration_minutes": 50,
        "default_pass_mark_percentage": 40,
    }


def get_settings_row(db: Session) -> SystemSetting:
    row = db.scalar(select(SystemSetting).where(SystemSetting.key == DEFAULT_SETTINGS_KEY))
    if row is None:
        row = SystemSetting(key=DEFAULT_SETTINGS_KEY, value=default_settings())
        db.add(row)
        db.flush()
    return row


def get_examination_defaults(db: Session) -> dict:
    row = get_settings_row(db)
    value = row.value or {}
    return {
        "grading_scale": normalize_scale(value.get("grading_scale")),
        "default_duration_minutes": int(value.get("default_duration_minutes", 50)),
        "default_pass_mark_percentage": int(value.get("default_pass_mark_percentage", 40)),
    }
