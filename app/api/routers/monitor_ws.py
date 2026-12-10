from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session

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

    async def broadcast_lecturers(self, payload: dict) -> None:
        for ws in list(self.lecturers.values()):
            try:
                await ws.send_json(payload)
            except Exception:
                pass


HUB = _MonitorHub()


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
