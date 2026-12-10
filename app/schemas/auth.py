from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class LoginRequest(BaseModel):
    identifier: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=6, max_length=200)

    @field_validator("identifier")
    @classmethod
    def normalize_identifier(cls, value: str) -> str:
        return value.strip()


class RefreshRequest(BaseModel):
    # Optional: the refresh token is normally carried by the httpOnly
    # mmust_refresh_token cookie; the body field remains for migration.
    refresh_token: Optional[str] = Field(default=None, min_length=20)


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class StudentProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    programme: str
    admission_year: Optional[int] = None
    phone: Optional[str] = None


class LecturerProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    staff_number: Optional[str] = None
    phone: Optional[str] = None
    office: Optional[str] = None
    department: str


class UserMe(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    full_name: str
    email: Optional[EmailStr] = None
    registration_number: Optional[str] = None
    role: str
    is_active: bool
    last_login_at: Optional[datetime] = None
    student_profile: Optional[StudentProfileOut] = None
    lecturer_profile: Optional[LecturerProfileOut] = None


class LoginResponse(TokenPair):
    user: UserMe


class MessageResponse(BaseModel):
    message: str
