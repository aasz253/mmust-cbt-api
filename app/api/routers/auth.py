from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.security import verify_lecturer_password, create_access_token
from app.schemas.auth import LoginRequest, TokenPair

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/lecturer/login", response_model=TokenPair)
def lecturer_login(
    payload: LoginRequest,
    db: Session = Depends(get_db),
) -> TokenPair:
    """Authenticate the shared lecturer access password.
    
    The shared password is LEC-2026.2007.CATS. This is a shared access credential,
    not individual lecturer authentication. All lecturers use the same password to
    access the lecturer dashboard and view results for their respective course units.
    
    The password is verified server-side using argon2 hash. The plaintext password
    is never exposed in API responses or frontend code.
    
    On successful login, a bearer token is returned that can be used to access
    all lecturer endpoints (/api/lecturer/..., /api/students/..., etc.).
    """
    from app.core.security import verify_lecturer_password
    
    is_valid = verify_lecturer_password(payload.password)
    if not is_valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid lecturer password",
        )
    
    # Create a token for shared lecturer access
    # The token identifies this as lecturer shared access
    access_token = create_access_token("lecturer_shared", "lecturer")
    refresh_token = create_access_token("lecturer_shared", "lecturer")
    
    return TokenPair(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        expires_in=1800,  # 30 minutes
    )