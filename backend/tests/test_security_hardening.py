"""Regression tests for the security hardening pass.

Each test pins one hole that used to be open:
- evidence links an applicant saves must be http(s) - a `javascript:` URL ran
  in the reviewing admin's browser when clicked;
- tokens die when the password changes;
- login is throttled per account;
- emails are one account regardless of case;
- payment webhooks are signed over a timestamp, so a captured call cannot be
  replayed later;
- production refuses to boot with a guessable SECRET_KEY or wildcard CORS.
"""
import contextlib
import hashlib
import hmac
import time

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import select

from app.api.auth import create_access_token, get_password_hash, token_claims
from app.api.packages import verify_webhook_signature
from app.core.config import Settings, validate_production_settings
from app.db.session import get_db
from app.main import app
from app.models.user import User, UserRole
from app.schemas.tutor_application import TutorApplicationUpdate
from tests.sqlite_fixtures import db_session  # noqa: F401  (fixture registration)


@contextlib.asynccontextmanager
async def _real_auth_client(db):
    """Only get_db is overridden, so token checks really run."""
    async def _override_get_db():
        yield db

    app.dependency_overrides.clear()
    app.dependency_overrides[get_db] = _override_get_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


async def _user(db, email="sec.user@example.com", password="correct horse battery"):
    user = User(
        email=email,
        hashed_password=get_password_hash(password),
        full_name="Sec User",
        role=UserRole.STUDENT,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


# ---------------------------------------------------------- evidence links

@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(document.cookie)",
        "JavaScript:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "vbscript:msgbox(1)",
        "//evil.example.com/x",
        "https://" + "a" * 600 + ".com",
    ],
)
def test_draft_evidence_links_must_be_http(url):
    with pytest.raises(ValidationError):
        TutorApplicationUpdate(id_document_url=url)
    with pytest.raises(ValidationError):
        TutorApplicationUpdate(intro_video_url=url)


def test_draft_accepts_real_links_and_blank():
    draft = TutorApplicationUpdate(
        id_document_url="https://drive.example.com/id.pdf",
        english_proof_url="",
    )
    assert draft.id_document_url == "https://drive.example.com/id.pdf"
    assert draft.english_proof_url is None


# ---------------------------------------------------------- token revocation

@pytest.mark.asyncio
async def test_password_change_revokes_old_tokens(db_session):
    user = await _user(db_session)
    old_token = create_access_token(token_claims(user))

    async with _real_auth_client(db_session) as client:
        headers = {"Authorization": f"Bearer {old_token}"}
        assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 200

        res = await client.post(
            "/api/v1/auth/change-password",
            headers=headers,
            json={"current_password": "correct horse battery", "new_password": "a brand new secret"},
        )
        assert res.status_code == 200, res.text

        client.cookies.clear()
        assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 401


@pytest.mark.asyncio
async def test_token_without_fingerprint_is_refused(db_session):
    user = await _user(db_session)
    legacy = create_access_token({"sub": user.id, "email": user.email, "role": user.role.value})
    async with _real_auth_client(db_session) as client:
        res = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {legacy}"})
    assert res.status_code == 401


# ---------------------------------------------------------- login throttling

@pytest.mark.asyncio
async def test_login_is_throttled_per_account(db_session):
    await _user(db_session)
    async with _real_auth_client(db_session) as client:
        for _ in range(10):
            res = await client.post(
                "/api/v1/auth/login",
                json={"email": "sec.user@example.com", "password": "wrong password"},
            )
            assert res.status_code == 401
        # Even the right password waits once the budget is spent.
        res = await client.post(
            "/api/v1/auth/login",
            json={"email": "sec.user@example.com", "password": "correct horse battery"},
        )
    assert res.status_code == 429
    assert "Retry-After" in res.headers


@pytest.mark.asyncio
async def test_oversized_password_is_rejected_before_hashing(db_session):
    async with _real_auth_client(db_session) as client:
        res = await client.post(
            "/api/v1/auth/login",
            json={"email": "x@example.com", "password": "p" * 100_000},
        )
    assert res.status_code == 422


# ---------------------------------------------------------- email case

@pytest.mark.asyncio
async def test_email_is_case_insensitive(db_session):
    async with _real_auth_client(db_session) as client:
        res = await client.post(
            "/api/v1/auth/register",
            json={"email": "Mixed.Case@Example.com", "full_name": "Mixed", "password": "long enough pw"},
        )
        assert res.status_code == 201, res.text
        assert res.json()["email"] == "mixed.case@example.com"

        dup = await client.post(
            "/api/v1/auth/register",
            json={"email": "MIXED.CASE@example.com", "full_name": "Dup", "password": "long enough pw"},
        )
        assert dup.status_code == 400

        login = await client.post(
            "/api/v1/auth/login",
            json={"email": "MIXED.case@EXAMPLE.com", "password": "long enough pw"},
        )
        assert login.status_code == 200, login.text

    rows = (await db_session.scalars(select(User).where(User.full_name.in_(["Mixed", "Dup"])))).all()
    assert len(rows) == 1


# ---------------------------------------------------------- webhook replay

SECRET = "whsec_test"


def _sign(body: bytes, ts: int, secret: str = SECRET) -> str:
    return hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()


def test_webhook_signature_accepts_fresh_call():
    body = b'{"order_id": 1}'
    ts = int(time.time())
    assert verify_webhook_signature(body, _sign(body, ts), str(ts), secret=SECRET, tolerance_seconds=300)


def test_webhook_signature_rejects_replay_of_old_call():
    body = b'{"order_id": 1}'
    ts = int(time.time()) - 3600
    assert not verify_webhook_signature(body, _sign(body, ts), str(ts), secret=SECRET, tolerance_seconds=300)


def test_webhook_signature_rejects_tampering_and_missing_parts():
    body = b'{"order_id": 1}'
    ts = int(time.time())
    sig = _sign(body, ts)
    assert not verify_webhook_signature(b'{"order_id": 2}', sig, str(ts), secret=SECRET, tolerance_seconds=300)
    assert not verify_webhook_signature(body, sig, str(ts + 1), secret=SECRET, tolerance_seconds=300)
    assert not verify_webhook_signature(body, sig, None, secret=SECRET, tolerance_seconds=300)
    assert not verify_webhook_signature(body, sig, str(ts), secret=None, tolerance_seconds=300)
    # The old body-only signature no longer passes.
    legacy = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    assert not verify_webhook_signature(body, legacy, str(ts), secret=SECRET, tolerance_seconds=300)


# ---------------------------------------------------------- production config

def _settings(**overrides) -> Settings:
    base = {
        "DATABASE_URL": "sqlite+aiosqlite:////tmp/x.db",
        "SECRET_KEY": "k" * 48,
        "ENVIRONMENT": "development",
    }
    base.update(overrides)
    return Settings(**base)


def test_production_rejects_weak_secret():
    with pytest.raises(ValueError):
        validate_production_settings(_settings(SECRET_KEY="dev-secret-change-in-production"))
    with pytest.raises(ValueError):
        validate_production_settings(_settings(SECRET_KEY="short"))


def test_production_rejects_wildcard_cors():
    with pytest.raises(ValueError):
        validate_production_settings(_settings(BACKEND_CORS_ORIGINS=["*"]))


def test_production_forces_sql_echo_off():
    s = _settings(SQL_ECHO=True)
    validate_production_settings(s)
    assert s.SQL_ECHO is False
