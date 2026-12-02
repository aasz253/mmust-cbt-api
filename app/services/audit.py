from __future__ import annotations

import uuid
from typing import Any, Optional

from fastapi import Request
from sqlalchemy.orm import Session

from app.models import AuditLog


def write_audit(
    db: Session,
    *,
    actor_id: Optional[uuid.UUID],
    action: str,
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
    details: Optional[dict[str, Any]] = None,
    request: Optional[Request] = None,
) -> AuditLog:
    log = AuditLog(
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id else None,
        details=details,
        ip_address=(
            request.headers.get("x-forwarded-for", "").split(",")[0].strip()
            if request and request.headers.get("x-forwarded-for")
            else (request.client.host if request and request.client else None)
        ),
        user_agent=request.headers.get("user-agent") if request else None,
    )
    db.add(log)
    return log
