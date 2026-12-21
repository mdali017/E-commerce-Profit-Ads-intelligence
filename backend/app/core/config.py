from typing import List, Union, Optional
from pydantic import AnyHttpUrl, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
import email_validator

# Disable DNS MX lookup for fast offline validation
email_validator.CHECK_DELIVERABILITY = False


# Public development fallback. It must never be used when ENVIRONMENT=production.
DEV_SECRET_KEY = "supersecretdevelopmentkeythatisatleast32byteslong123456"


class Settings(BaseSettings):
    PROJECT_NAME: str = "E-commerce Profit & Ads Intelligence SaaS"
    VERSION: str = "1.0.0"
    API_V1_STR: str = "/api/v1"
    ENVIRONMENT: str = "development"
    DEBUG: bool = True

    # Database
    # Standard format: postgresql+asyncpg://user:pass@host/dbname
    DATABASE_URL: str = "sqlite+aiosqlite:///./test.db"

    # Redis / Upstash Cache & Task Queue
    UPSTASH_REDIS_REST_URL: Optional[str] = None
    UPSTASH_REDIS_REST_TOKEN: Optional[str] = None
    REDIS_URL: Optional[str] = None

    # Security & JWT
    SECRET_KEY: str = DEV_SECRET_KEY
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 days

    # Initial Platform Super Admin (optional bootstrap via seed_admin CLI)
    INITIAL_SUPERUSER_EMAIL: Optional[str] = None
    INITIAL_SUPERUSER_PASSWORD: Optional[str] = None
    INITIAL_SUPERUSER_NAME: str = "Platform Super Admin"

    # Frontend & Email / Password Recovery
    FRONTEND_URL: str = "http://localhost:3000"
    PASSWORD_RESET_EXPIRE_MINUTES: int = 30
    SMTP_HOST: Optional[str] = None
    SMTP_PORT: int = 587
    SMTP_USER: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None
    SMTP_FROM_EMAIL: str = "noreply@profitpulse.app"
    SMTP_USE_TLS: bool = True
    RESEND_API_KEY: Optional[str] = None

    # Mock/sandbox integrations (fake couriers, fake Meta data, simulated SMS).
    # Unset = allowed in development, always OFF in production.
    ALLOW_MOCK_INTEGRATIONS: Optional[bool] = None

    # Rate limiting & proxy trust
    RATE_LIMIT_ENABLED: bool = True
    # Only set True when the API sits behind your own reverse proxy / platform router that sets X-Forwarded-For.
    TRUST_PROXY_HEADERS: bool = False

    # CORS
    BACKEND_CORS_ORIGINS: List[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def assemble_db_connection(cls, v: str) -> str:
        if isinstance(v, str):
            # If standard postgresql:// is provided from Neon, convert to postgresql+asyncpg://
            if v.startswith("postgresql://"):
                v = v.replace("postgresql://", "postgresql+asyncpg://", 1)
            elif v.startswith("postgres://"):
                v = v.replace("postgres://", "postgresql+asyncpg://", 1)
            # asyncpg handles SSL via connect_args; strip libpq query parameters from URL
            if "?" in v:
                v = v.split("?")[0]
        return v

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.strip().lower() == "production"

    @property
    def mock_integrations_allowed(self) -> bool:
        if self.is_production:
            return False
        return True if self.ALLOW_MOCK_INTEGRATIONS is None else self.ALLOW_MOCK_INTEGRATIONS

    @model_validator(mode="after")
    def _refuse_unsafe_production_config(self):
        if not self.is_production:
            return self
        problems = []
        if self.SECRET_KEY == DEV_SECRET_KEY or len(self.SECRET_KEY) < 32:
            problems.append("SECRET_KEY must be a unique random value of at least 32 characters")
        if self.DEBUG:
            problems.append("DEBUG must be False")
        if self.DATABASE_URL.startswith("sqlite"):
            problems.append("DATABASE_URL must point to PostgreSQL, not SQLite")
        if self.ALLOW_MOCK_INTEGRATIONS:
            problems.append("ALLOW_MOCK_INTEGRATIONS must not be enabled")
        if problems:
            raise ValueError("Unsafe production configuration: " + "; ".join(problems))
        return self

    model_config = SettingsConfigDict(
        env_file=(".env", "backend/.env"),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


settings = Settings()
