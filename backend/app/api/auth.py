import hashlib
import hmac
from datetime import datetime, timedelta
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status, Request, Response, Cookie, Header
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload
from jose import jwt, JWTError
from passlib.hash import sha256_crypt

from app.db.session import get_db
from app.core.config import settings
from app.core.time import normalize_zone
from app.core import rate_limit
from app.models.user import User, UserRole, TutorProfile
from app.schemas.auth import (
    UserCreate, UserLogin, UserRead, Token, TokenPayload, 
    Message, UserUpdate, PasswordChangeRequest,
)

router = APIRouter()

SECRET_KEY = settings.SECRET_KEY
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = settings.ACCESS_TOKEN_EXPIRE_MINUTES
REFRESH_TOKEN_EXPIRE_DAYS = 7
COOKIE_SECURE = settings.ENVIRONMENT == "production"


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return sha256_crypt.verify(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    return sha256_crypt.hash(password)


# Verifying against a real hash even when the email is unknown keeps the
# response time the same, so login cannot be used to discover accounts.
_DUMMY_HASH = sha256_crypt.hash("not-a-real-password")


def password_fingerprint(hashed_password: str) -> str:
    """A short keyed digest of the stored hash, carried in every token.

    Changing the password changes the hash, so every token issued before the
    change stops matching and is refused - a stolen session does not outlive
    the password it was stolen with. Keyed with SECRET_KEY so the claim says
    nothing about the hash itself.
    """
    return hmac.new(SECRET_KEY.encode(), hashed_password.encode(), hashlib.sha256).hexdigest()[:24]


def token_claims(user: User) -> dict:
    return {
        "sub": user.id,
        "email": user.email,
        "role": user.role.value,
        "pwd": password_fingerprint(user.hashed_password),
    }


def normalize_email(email: str) -> str:
    return email.strip().lower()


def _token_matches_user(payload: TokenPayload, user: User) -> bool:
    if not payload.pwd:
        return False
    return hmac.compare_digest(payload.pwd, password_fingerprint(user.hashed_password))


def set_auth_cookies(response: Response, access_token: str, refresh_token: str) -> None:
    response.set_cookie(
        key="access_token",
        value=f"Bearer {access_token}",
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
        max_age=ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
        max_age=REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
    )


def issue_tokens(response: Response, user: User) -> Token:
    claims = token_claims(user)
    access_token = create_access_token(claims)
    refresh_token = create_refresh_token(claims)
    set_auth_cookies(response, access_token, refresh_token)
    return Token(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    if "sub" in to_encode:
        to_encode["sub"] = str(to_encode["sub"])
    expire = datetime.utcnow() + (expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode.update({"exp": expire, "iat": datetime.utcnow(), "type": "access"})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def create_refresh_token(data: dict) -> str:
    to_encode = data.copy()
    if "sub" in to_encode:
        to_encode["sub"] = str(to_encode["sub"])
    expire = datetime.utcnow() + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)
    to_encode.update({"exp": expire, "iat": datetime.utcnow(), "type": "refresh"})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str) -> TokenPayload:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        if "sub" in payload:
            payload["sub"] = int(payload["sub"])
        return TokenPayload(**payload)
    except (JWTError, ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )


async def get_current_user(
    db: AsyncSession = Depends(get_db),
    authorization: Optional[str] = Cookie(None, alias="access_token"),
    auth_header: Optional[str] = Header(None, alias="Authorization"),
) -> User:
    token = None
    
    # Try Authorization header first (standard for API)
    if auth_header and auth_header.startswith("Bearer "):
        token = auth_header.split(" ")[1]
    # Fallback to cookie
    elif authorization and authorization.startswith("Bearer "):
        token = authorization.split(" ")[1]
    
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload = decode_token(token)
    if payload.type != "access":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type",
        )
    result = await db.execute(
        select(User).options(selectinload(User.tutor_profile)).where(User.id == payload.sub)
    )
    user = result.scalar_one_or_none()
    if not user or not user.is_active or not _token_matches_user(payload, user):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
        )
    return user


async def get_current_active_user(current_user: User = Depends(get_current_user)) -> User:
    if not current_user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")
    return current_user


def require_role(*allowed_roles: UserRole):
    async def role_checker(current_user: User = Depends(get_current_active_user)) -> User:
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions",
            )
        return current_user
    return role_checker


@router.post("/auth/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
async def register(user_in: UserCreate, request: Request, db: AsyncSession = Depends(get_db)):
    rate_limit.register_per_client.check_and_hit(rate_limit.client_key(request))
    email = normalize_email(user_in.email)
    # Case-insensitive: "A@x.com" and "a@x.com" are one mailbox, so one account.
    result = await db.execute(select(User).where(func.lower(User.email) == email))
    if result.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Email already registered")

    # Every new account starts as a STUDENT. A client-supplied `role` is
    # ignored on purpose: tutor access is granted only when an admin approves
    # a tutor application (see app/api/tutor_application.py review_application).
    # Self-declaring TUTOR here previously bypassed verification entirely and,
    # because only students may apply, also locked the user out of that path.
    # The zone is held to the same rule as PATCH /auth/me: sign-up is where most
    # accounts set one, and a name that does not exist is worse than none.
    try:
        zone = normalize_zone(user_in.timezone)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    user = User(
        email=email,
        full_name=user_in.full_name,
        hashed_password=get_password_hash(user_in.password),
        role=UserRole.STUDENT,
        native_language=user_in.native_language,
        timezone=zone,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


@router.post("/auth/login", response_model=Token)
async def login(
    request: Request,
    response: Response,
    credentials: UserLogin,
    db: AsyncSession = Depends(get_db),
):
    email = normalize_email(credentials.email)
    # Brute-force brake: per account (guessing one password from many IPs) and
    # per caller (spraying many accounts from one place).
    retry = rate_limit.login_failures_per_email.blocked(email)
    if retry:
        raise rate_limit.too_many(retry)
    rate_limit.login_attempts_per_client.check_and_hit(rate_limit.client_key(request))

    result = await db.execute(
        select(User).options(selectinload(User.tutor_profile)).where(func.lower(User.email) == email)
    )
    user = result.scalar_one_or_none()
    password_ok = verify_password(
        credentials.password, user.hashed_password if user else _DUMMY_HASH
    )
    if not user or not password_ok:
        rate_limit.login_failures_per_email.hit(email)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
        )
    if not user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")

    rate_limit.login_failures_per_email.reset(email)
    user.last_login_at = datetime.utcnow()
    await db.commit()

    return issue_tokens(response, user)


@router.post("/auth/refresh", response_model=Token)
async def refresh_token(
    response: Response,
    refresh_token: str = Cookie(None, alias="refresh_token"),
    db: AsyncSession = Depends(get_db),
):
    if not refresh_token:
        raise HTTPException(status_code=401, detail="Refresh token missing")
    
    payload = decode_token(refresh_token)
    if payload.type != "refresh":
        raise HTTPException(status_code=401, detail="Invalid token type")

    result = await db.execute(
        select(User).options(selectinload(User.tutor_profile)).where(User.id == payload.sub)
    )
    user = result.scalar_one_or_none()
    if not user or not user.is_active or not _token_matches_user(payload, user):
        raise HTTPException(status_code=401, detail="User not found or inactive")

    return issue_tokens(response, user)


@router.post("/auth/logout", response_model=Message)
async def logout(response: Response):
    # Same attributes the cookies were set with, or some browsers keep them.
    response.delete_cookie("access_token", httponly=True, secure=COOKIE_SECURE, samesite="lax")
    response.delete_cookie("refresh_token", httponly=True, secure=COOKIE_SECURE, samesite="lax")
    return Message(message="Successfully logged out")


@router.get("/auth/me", response_model=UserRead)
async def get_me(current_user: User = Depends(get_current_active_user)):
    return current_user


@router.patch("/auth/me", response_model=UserRead)
async def update_me(
    payload: UserUpdate,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """The settings an account owns: display name, native language and the
    timezone every rendered time is shown in. Email and role are not here -
    identity is issued by the school, not chosen at the form."""
    if payload.full_name is not None:
        name = payload.full_name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="A name cannot be blank")
        current_user.full_name = name

    if payload.native_language is not None:
        current_user.native_language = payload.native_language.strip() or None

    if payload.timezone is not None:
        # A made-up zone would poison every time rendered from it, so
        # only real IANA zones are stored.
        try:
            current_user.timezone = normalize_zone(payload.timezone)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    await db.commit()
    await db.refresh(current_user)
    return current_user


@router.post("/auth/change-password", response_model=Message)
async def change_password(
    payload: PasswordChangeRequest,
    response: Response,
    current_user: User = Depends(get_current_active_user),
    db: AsyncSession = Depends(get_db),
):
    """Proof of the current password buys the change; the old one stops
    being a key the moment the new hash is written.

    The new hash changes the token fingerprint, so every other session (and
    any stolen token) is signed out. This browser gets fresh cookies."""
    key = f"pwchange:{current_user.id}"
    retry = rate_limit.login_failures_per_email.blocked(key)
    if retry:
        raise rate_limit.too_many(retry)
    if not verify_password(payload.current_password, current_user.hashed_password):
        rate_limit.login_failures_per_email.hit(key)
        raise HTTPException(status_code=400, detail="Current password is incorrect")

    current_user.hashed_password = get_password_hash(payload.new_password)
    await db.commit()
    issue_tokens(response, current_user)
    return Message(message="Password updated")


require_tutor = require_role(UserRole.TUTOR, UserRole.ADMIN)
require_admin = require_role(UserRole.ADMIN)