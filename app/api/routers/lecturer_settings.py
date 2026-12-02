from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import require_lecturer
from app.core.database import get_db
from app.models import AuditLog, User
from app.schemas.lecturer import (
    AuditLogRow,
    SystemSettingsOut,
    SystemSettingsUpdate,
)
from app.services.audit import write_audit
from app.services.grading import normalize_scale
from app.services.settings import get_examination_defaults, get_settings_row

router = APIRouter(prefix="/lecturer", tags=["Settings"])


@router.get("/settings", response_model=SystemSettingsOut)
def get_settings(
    db: Session = Depends(get_db), _lecturer: User = Depends(require_lecturer)
) -> SystemSettingsOut:
    defaults = get_examination_defaults(db)
    db.commit()
    return SystemSettingsOut(**defaults)


@router.put("/settings", response_model=SystemSettingsOut)
def update_settings(
    payload: SystemSettingsUpdate,
    request: Request,
    db: Session = Depends(get_db),
    lecturer: User = Depends(require_lecturer),
) -> SystemSettingsOut:
    row = get_settings_row(db)
    row.value = {
        "grading_scale": normalize_scale(
            [band.model_dump() for band in payload.grading_scale]
        ),
        "default_duration_minutes": payload.default_duration_minutes,
        "default_pass_mark_percentage": payload.default_pass_mark_percentage,
    }
    write_audit(
        db,
        actor_id=lecturer.id,
        action="SETTINGS_UPDATED",
        entity_type="system_settings",
        entity_id=str(row.id),
        details={"grading_scale": row.value["grading_scale"]},
        request=request,
    )
    db.commit()
    return SystemSettingsOut(**row.value)


@router.get("/audit-logs", response_model=list[AuditLogRow])
def audit_logs(
    db: Session = Depends(get_db), _lecturer: User = Depends(require_lecturer)
) -> list[AuditLogRow]:
    logs = db.scalars(
        select(AuditLog).order_by(AuditLog.created_at.desc()).limit(300)
    ).all()
    return [
        AuditLogRow(
            id=log.id,
            actor_id=log.actor_id,
            action=log.action,
            entity_type=log.entity_type,
            entity_id=log.entity_id,
            details=log.details,
            created_at=log.created_at,
        )
        for log in logs
    ]
