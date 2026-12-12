from pydantic import BaseModel, ConfigDict, EmailStr, Field
from typing import Optional, List
from datetime import datetime
from app.models.user import UserRole


class UserBase(BaseModel):
    email: EmailStr
    full_name: str = Field(..., min_length=1, max_length=100)


class UserCreate(UserBase):
    password: str = Field(..., min_length=8, max_length=128)
    # Accepted for backwards compatibility but deliberately ignored on write:
    # tutor access is granted only after an approved application, never
    # self-declared at signup. See app/api/auth.py register().
    role: Optional[UserRole] = None
    # Analytics only - records that the applicant arrived via "Become a Tutor".
    # Never influences the stored role.
    intent: Optional[str] = Field(None, max_length=32)
    native_language: Optional[str] = Field(None, max_length=50)
    timezone: Optional[str] = Field(None, max_length=50)


class UserLogin(BaseModel):
    email: EmailStr
    # Bounded so a multi-megabyte "password" cannot be fed to the hasher.
    password: str = Field(..., min_length=1, max_length=128)


class UserUpdate(BaseModel):
    """The settings an account may change about itself. Role, email and the
    verification flags deliberately do not appear here."""
    full_name: Optional[str] = Field(None, min_length=1, max_length=100)
    native_language: Optional[str] = Field(None, max_length=60)
    timezone: Optional[str] = Field(None, max_length=60)


class PasswordChangeRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)


class UserRead(UserBase):
    id: int
    role: UserRole
    avatar_url: Optional[str] = None
    native_language: Optional[str] = None
    timezone: Optional[str] = None
    is_active: bool
    is_verified: bool
    last_login_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class Token(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class TokenPayload(BaseModel):
    sub: int
    email: str
    role: UserRole
    exp: int
    iat: int
    type: str
    # Fingerprint of the password hash the token was issued against.
    pwd: Optional[str] = None


class RefreshTokenRequest(BaseModel):
    refresh_token: str


class Message(BaseModel):
    message: str