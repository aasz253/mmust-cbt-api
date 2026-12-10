from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.database import get_db
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_token,
    utcnow,
    verify_lecturer_password,
    verify_password,
)
from app.models import LecturerProfile, RefreshToken, User, UserRole
from app.schemas.auth import (
    LoginRequest,
    LoginResponse,
    MessageResponse,
    RefreshRequest,
    TokenPair,
    UserMe,
)
from app.services.audit import write_audit

router = APIRouter(prefix="/auth", tags=["Authentication"])


REFRESH_COOKIE_NAME = "mmust_refresh_token"


def _set_refresh_cookie(response: Response, refresh_token: str) -> None:
    response.set_cookie(
        REFRESH_COOKIE_NAME,
        refresh_token,
        httponly=True,
        secure=True,
        samesite="none",
        path="/api/auth",
        max_age=settings.refresh_token_expire_days * 86400,
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        REFRESH_COOKIE_NAME, path="/api/auth", samesite="none", secure=True
    )


def _token_response(user: User) -> LoginResponse:
    access = create_access_token(str(user.id), user.role)
    refresh = create_refresh_token(str(user.id), user.role)
    return LoginResponse(
        access_token=access,
        refresh_token=refresh,
        expires_in=settings.access_token_expire_minutes * 60,
        user=UserMe.model_validate(user),
    )


@router.post("/login", response_model=LoginResponse)
def login(payload: LoginRequest, request: Request, http_response: Response, db: Session = Depends(get_db)) -> LoginResponse:
    identifier = payload.identifier.strip()
    user = db.scalar(
        select(User).where(
            or_(
                User.email == identifier.lower(),
                User.registration_number == identifier.upper(),
                User.id.in_(
                    select(LecturerProfile.user_id).where(
                        LecturerProfile.staff_number == identifier.upper()
                    )
                ),
            )
        )
    )
    password_ok = user is not None and (
        verify_password(payload.password, user.password_hash)
        or (user.role == UserRole.LECTURER.value and verify_lecturer_password(payload.password))
    )
    if not password_ok:
        write_audit(
            db,
            actor_id=None,
            action="LOGIN_FAILED",
            entity_type="user",
            details={"identifier": identifier[:120]},
            request=request,
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials. Check your email/registration number and password.",
        )
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled")
    if user.role != UserRole.LECTURER.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only lecturer accounts may sign in to this platform.",
        )

    user.last_login_at = utcnow()
    response = _token_response(user)
    _set_refresh_cookie(http_response, response.refresh_token)
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=hash_token(response.refresh_token),
            expires_at=utcnow() + timedelta(days=settings.refresh_token_expire_days),
        )
    )
    write_audit(
        db,
        actor_id=user.id,
        action="LOGIN_SUCCESS",
        entity_type="user",
        entity_id=str(user.id),
        request=request,
    )
    db.commit()
    return response


@router.post("/refresh", response_model=TokenPair)
def refresh(payload: RefreshRequest, request: Request, http_response: Response, db: Session = Depends(get_db)) -> TokenPair:
    refresh_value = payload.refresh_token or request.cookies.get(REFRESH_COOKIE_NAME)
    if not refresh_value:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token is missing")
    token_payload = decode_token(refresh_value, expected_type="refresh")
    record = db.scalar(
        select(RefreshToken).where(
            RefreshToken.token_hash == hash_token(refresh_value),
            RefreshToken.revoked_at.is_(None),
        )
    )
    if record is None or record.expires_at.replace(tzinfo=None) < utcnow().replace(tzinfo=None):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token is invalid or expired"
        )
    user = db.get(User, record.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account unavailable")

    # Rotate refresh tokens so a stolen token cannot be replayed.
    record.revoked_at = utcnow()
    access = create_access_token(str(user.id), user.role)
    new_refresh = create_refresh_token(str(user.id), user.role)
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=hash_token(new_refresh),
            expires_at=utcnow() + timedelta(days=settings.refresh_token_expire_days),
        )
    )
    db.commit()
    _set_refresh_cookie(http_response, new_refresh)
    return TokenPair(
        access_token=access,
        refresh_token=new_refresh,
        expires_in=settings.access_token_expire_minutes * 60,
    )


@router.post("/logout", response_model=MessageResponse)
def logout(
    payload: RefreshRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> MessageResponse:
    refresh_value = payload.refresh_token or request.cookies.get(REFRESH_COOKIE_NAME)
    if refresh_value:
        record = db.scalar(
            select(RefreshToken).where(RefreshToken.token_hash == hash_token(refresh_value))
        )
        if record and record.revoked_at is None:
            record.revoked_at = utcnow()
            db.commit()
    _clear_refresh_cookie(response)
    return MessageResponse(message="Signed out successfully")


@router.get("/me", response_model=UserMe)
def me(user: User = Depends(get_current_user)) -> UserMe:
    return UserMe.model_validate(user)


@router.post("/lecturer/login", response_model=LoginResponse)
def lecturer_shared_login(payload: LoginRequest, request: Request, http_response: Response, db: Session = Depends(get_db)) -> LoginResponse:
    """Shared lecturer access-code login, verified server-side against its argon2 hash.

    Issues normal lecturer tokens for the configured lecturer account so all
    require_lecturer endpoints work. The <identifier> field is ignored here.
    """
    if not verify_lecturer_password(payload.password):
        write_audit(db, actor_id=None, action="LOGIN_FAILED", entity_type="user",
                    details={"identifier": "lecturer-shared"}, request=request)
        db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid lecturer password")
    user = db.scalar(
        select(User).where(
            User.email == settings.seed_lecturer_email.lower(),
            User.role == UserRole.LECTURER.value,
        )
    ) or db.scalar(
        select(User).where(User.role == UserRole.LECTURER.value, User.is_active.is_(True))
    )
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Lecturer account unavailable")
    user.last_login_at = utcnow()
    response = _token_response(user)
    _set_refresh_cookie(http_response, response.refresh_token)
    db.add(RefreshToken(
        user_id=user.id,
        token_hash=hash_token(response.refresh_token),
        expires_at=utcnow() + timedelta(days=settings.refresh_token_expire_days),
    ))
    write_audit(db, actor_id=user.id, action="LOGIN_SUCCESS", entity_type="user",
                entity_id=str(user.id), details={"via": "shared-password"}, request=request)
    db.commit()
    return response
