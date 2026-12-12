from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from typing import List, Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


def normalize_asyncpg_url(url: str) -> str:
    """Convert common PostgreSQL URLs into URLs accepted by asyncpg."""
    if url.startswith("postgres://"):
        url = "postgresql+asyncpg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+asyncpg://" + url[len("postgresql://"):]

    parsed = urlsplit(url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    if "sslmode" in query:
        query["ssl"] = query.pop("sslmode")
    query.pop("channel_binding", None)
    return urlunsplit(parsed._replace(query=urlencode(query)))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", case_sensitive=True, extra="ignore")

    DATABASE_URL: str
    # Neon migrations should use the direct (unpooled) endpoint. Runtime API
    # traffic may continue using the pooled endpoint in DATABASE_URL.
    DATABASE_URL_UNPOOLED: Optional[str] = None
    API_V1_STR: str = "/api/v1"
    PROJECT_NAME: str = "LinguaBridge API"
    SECRET_KEY: str
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 10080
    PAYMENT_WEBHOOK_SECRET: Optional[str] = None
    PAYMENT_WEBHOOK_TOLERANCE_SECONDS: int = 300
    BACKEND_CORS_ORIGINS: List[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]
    ENVIRONMENT: str = "development"

    # In-app lesson calls (LiveKit). All three must be present for the feature
    # to light up; without them the app keeps using external Zoom/Meet links.
    LIVEKIT_URL: Optional[str] = None
    LIVEKIT_API_KEY: Optional[str] = None
    LIVEKIT_API_SECRET: Optional[str] = None

    # Logs every SQL statement *with its bound parameters* (emails, password
    # hashes, notes). Off unless explicitly asked for, and never in production.
    SQL_ECHO: bool = False

    @property
    def calls_enabled(self) -> bool:
        return bool(self.LIVEKIT_URL and self.LIVEKIT_API_KEY and self.LIVEKIT_API_SECRET)

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.lower() == "production"

    def model_post_init(self, __context: object) -> None:
        self.DATABASE_URL = normalize_asyncpg_url(self.DATABASE_URL)
        if self.DATABASE_URL_UNPOOLED:
            self.DATABASE_URL_UNPOOLED = normalize_asyncpg_url(self.DATABASE_URL_UNPOOLED)
        if self.is_production:
            validate_production_settings(self)


# Values that have shipped in this repo or its docs; a deployment using one
# signs tokens with a key anyone can read.
KNOWN_WEAK_SECRETS = {
    "dev-secret-change-in-production",
    "changeme",
    "secret",
    "test",
}
MIN_SECRET_KEY_LENGTH = 32


def validate_production_settings(s: "Settings") -> None:
    """Refuse to boot production with settings that make auth forgeable."""
    if s.SECRET_KEY in KNOWN_WEAK_SECRETS or len(s.SECRET_KEY) < MIN_SECRET_KEY_LENGTH:
        raise ValueError(
            f"SECRET_KEY must be a random value of at least {MIN_SECRET_KEY_LENGTH} "
            "characters in production (e.g. `python -c \"import secrets; print(secrets.token_urlsafe(48))\"`)."
        )
    if "*" in s.BACKEND_CORS_ORIGINS:
        raise ValueError(
            "BACKEND_CORS_ORIGINS cannot contain '*' in production: credentials are "
            "allowed, so a wildcard would let any site make signed-in requests."
        )
    s.SQL_ECHO = False


settings = Settings()