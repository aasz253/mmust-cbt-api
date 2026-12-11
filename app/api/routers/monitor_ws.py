from __future__ import annotations

import time
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect, status
from sqlalchemy.orm import Session

from app.api.deps import get_db, require_attempt, require_lecturer
from app.core.database import SessionLocal
from app.core.security import decode_token
from app.models import ExaminationAttempt, User

router = APIRouter(tags=["Live camera monitor"])


class _MonitorHub:
    """In-process registry of live exam-page sockets (single worker only).

    Media never passes through the server: this hub only relays the small
    WebRTC signalling messages (offer/answer/ICE) between one lecturer
    socket and one candidate socket. A lecturer watches one candidate at a
    time; the video itself flows peer-to-peer.
    """

    def __init__(self) -> None:
        self.candidates: dict[str, tuple[WebSocket, dict]] = {}
        self.lecturers: dict[str, WebSocket] = {}
        # Latest camera frame per watched attempt (snapshot fallback when
        # peer-to-peer video cannot connect). Memory-only, one frame each.
        self.frames: dict[str, tuple[bytes, float]] = {}

    async def broadcast_lecturers(self, payload: dict) -> None:
        for ws in list(self.lecturers.values()):
            try:
                await ws.send_json(payload)
            except Exception:
                pass


HUB = _MonitorHub()

MAX_FRAME_BYTES = 300_000


@router.post("/examinations/{exam_id}/candidate/frame", status_code=status.HTTP_204_NO_CONTENT)
async def upload_camera_frame(
    exam_id: uuid.UUID,
    request: Request,
    attempt: ExaminationAttempt = Depends(require_attempt),
) -> Response:
    """Store the candidate's latest camera frame (snapshot fallback).

    The exam page uploads a small JPEG every ~2.5s only while a lecturer is
    watching this attempt, so NATs that block peer-to-peer video still let
    the lecturer see the candidate over plain HTTPS."""
    body = await request.body()
    if len(body) > MAX_FRAME_BYTES:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Frame too large")
    if body:
        HUB.frames[str(attempt.id)] = (body, time.time())
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/lecturer/attempts/{attempt_id}/frame")
def get_camera_frame(
    attempt_id: uuid.UUID,
    db: Session = Depends(get_db),
    _lecturer: User = Depends(require_lecturer),
) -> Response:
    frame = HUB.frames.get(str(attempt_id))
    if frame is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No camera frame received yet")
    data, _ts = frame
    return Response(
        content=data,
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store"},
    )


def _candidate_info(db: Session, attempt: ExaminationAttempt) -> dict:
    student = attempt.student
    return {
        "attempt_id": str(attempt.id),
        "name": attempt.candidate_full_name or (student.full_name if student else "Candidate"),
        "registration_number": (
            attempt.candidate_registration_number
            or (student.registration_number if student else None)
        ),
        "examination_id": str(attempt.examination_id),
    }


@router.websocket("/ws/monitor")
async def monitor_ws(
    ws: WebSocket,
    role: str = Query(...),
    token: str = Query(...),
    attempt_id: Optional[str] = Query(default=None),
) -> None:
    db = SessionLocal()
    try:
        if role == "lecturer":
            payload = decode_token(token, expected_type="access")
            subject = payload.get("sub") or ""
            user = db.get(User, uuid.UUID(subject)) if subject else None
            if user is None or user.role != "lecturer" or not user.is_active:
                await ws.close(code=4403)
                return
            info: dict | None = None
        elif role == "candidate":
            if not attempt_id:
                await ws.close(code=4401)
                return
            payload = decode_token(token, expected_type="attempt")
            if payload.get("sub") != attempt_id:
                await ws.close(code=4403)
                return
            attempt = db.get(ExaminationAttempt, uuid.UUID(attempt_id))
            if attempt is None:
                await ws.close(code=4404)
                return
            info = _candidate_info(db, attempt)
        else:
            await ws.close(code=4400)
            return
    except Exception:
        try:
            await ws.close(code=4401)
        except Exception:
            pass
        return
    finally:
        db.close()

    await ws.accept()

    if role == "candidate":
        assert attempt_id is not None and info is not None
        HUB.candidates[attempt_id] = (ws, info)
        await HUB.broadcast_lecturers({"type": "candidate_online", **info})
        try:
            while True:
                message = await ws.receive_json()
                lecturer_id = message.get("lecturer_id")
                lecturer_ws = HUB.lecturers.get(str(lecturer_id)) if lecturer_id else None
                if lecturer_ws is not None:
                    await lecturer_ws.send_json({**message, "from_attempt_id": attempt_id})
        except WebSocketDisconnect:
            pass
        except Exception:
            pass
        finally:
            current = HUB.candidates.get(attempt_id)
            if current is not None and current[0] is ws:
                del HUB.candidates[attempt_id]
                HUB.frames.pop(attempt_id, None)
                await HUB.broadcast_lecturers(
                    {"type": "candidate_offline", "attempt_id": attempt_id}
                )
        return

    lecturer_id = uuid.uuid4().hex
    HUB.lecturers[lecturer_id] = ws
    try:
        await ws.send_json(
            {
                "type": "online_list",
                "candidates": [info for _, info in HUB.candidates.values()],
            }
        )
        while True:
            message = await ws.receive_json()
            target_attempt = message.get("attempt_id") or message.get("to")
            entry = HUB.candidates.get(str(target_attempt)) if target_attempt else None
            if entry is None:
                continue
            candidate_ws = entry[0]
            if message.get("type") == "watch":
                await candidate_ws.send_json(
                    {"type": "watch_request", "lecturer_id": lecturer_id}
                )
            else:
                await candidate_ws.send_json({**message, "from_lecturer_id": lecturer_id})
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        HUB.lecturers.pop(lecturer_id, None)
