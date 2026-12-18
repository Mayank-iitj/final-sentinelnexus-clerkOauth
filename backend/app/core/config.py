from __future__ import annotations

from functools import lru_cache
from typing import List

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "backend/.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Core
    APP_NAME: str = "SentinelNexus Guard"
    APP_VERSION: str = "1.0.0"
    ENV: str = "development"  # development|staging|production
    DEBUG: bool = True

    # Database / Redis (Azure Database for PostgreSQL Flexible Server)
    DATABASE_URL: str = ""
    AZURE_POSTGRES_URL: str = ""
    REDIS_URL: str

    # Security / JWT
    SECRET_KEY: str
    JWT_SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # CORS / hosts (Stored as string to prevent pydantic_settings JSONDecodeError)
    ALLOWED_ORIGINS: str = Field(default='["http://localhost:3000"]')
    ALLOWED_HOSTS: str = Field(default="*")

    # Hardcoded production origins — merged in as a safety net so CORS is never
    # broken by a stale Render dashboard env var.
    _PRODUCTION_ORIGINS: List[str] = [
        "https://sentinelnexus.mayankiitj.in",
        "https://www.sentinelnexus.mayankiitj.in",
        "https://sentinelnexus.vercel.app",
        "https://www.sentinelnexus.vercel.app",
        "https://final-sentinelnexus-clerkoauth.vercel.app",
        "https://sentinelnexus.mayyanks.app",
        "https://www.sentinelnexus.mayyanks.app",
    ]

    @property
    def parsed_allowed_origins(self) -> List[str]:
        origins = self._parse_list_var(self.ALLOWED_ORIGINS)
        # Merge unconditionally. This list used to apply only when
        # is_production was true — but the failure it guards against (a stale
        # or missing dashboard env var) is exactly the case where ENV itself is
        # unset, so the guard disabled the safety net precisely when it was
        # needed. These are fixed public frontend origins; allowing them in
        # development is harmless.
        return list(dict.fromkeys(origins + self._PRODUCTION_ORIGINS))

    @property
    def parsed_allowed_hosts(self) -> List[str]:
        return self._parse_list_var(self.ALLOWED_HOSTS)

    def _parse_list_var(self, v: str) -> List[str]:
        import json
        v = v.strip()
        v = v.replace("'", '"')
        if v.startswith("[") and v.endswith("]"):
            try:
                return json.loads(v)
            except Exception:
                pass
        return [i.strip() for i in v.split(",") if i.strip()]

    # Clerk Auth
    CLERK_SECRET_KEY: str = ""
    CLERK_JWKS_URL: str = ""
    CLERK_ISSUER: str = ""
    CLERK_WEBHOOK_SECRET: str = ""

    # PayU Configuration
    PAYU_MERCHANT_KEY: str = ""
    PAYU_MERCHANT_SALT: str = ""
    PAYU_BASE_URL: str = "https://test.payu.in/_payment"

    @property
    def active_payu_url(self) -> str:
        if self.is_production and "test.payu.in" in self.PAYU_BASE_URL:
            return "https://secure.payu.in/_payment"
        return self.PAYU_BASE_URL

    # AI Agents
    OPENROUTER_API_KEY: str = ""
    ALIENVAULT_OTX_API_KEY: str = ""

    # Rate limiting
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_REQUESTS: int = 100
    RATE_LIMIT_WINDOW_SECONDS: int = 60

    # ── Security Middleware (Production Engine) ─────────────────────────────────
    # Shadow mode default=True here (fail-safe for new deployments).
    # render.yaml sets False for production (per explicit user instruction).
    SECURITY_SHADOW_MODE: bool = True
    # Fail-open: pass through on middleware internal error
    SECURITY_FAIL_OPEN: bool = True
    # Max body bytes inspected (remainder forwarded uninspected, never dropped)
    SECURITY_MAX_BODY_BYTES: int = 65_536
    # Comma-separated paths that bypass middleware entirely
    SECURITY_SKIP_PATHS: str = "/health,/metrics,/"
    # Score threshold to block the request (0–100)
    SECURITY_BLOCK_SCORE_THRESHOLD: float = 80.0
    # Score threshold to emit a warning log without blocking
    SECURITY_WARN_SCORE_THRESHOLD: float = 50.0
    # Number of detected attacks before IP is auto-banned
    SECURITY_AUTO_BAN_THRESHOLD: int = 3
    # Sliding window for attack counting (seconds)
    SECURITY_BAN_WINDOW_SECONDS: int = 3600
    # How long a ban lasts (seconds)
    SECURITY_BAN_TTL_SECONDS: int = 3600

    # Frontend redirect targets (used by OAuth callbacks)
    FRONTEND_BASE_URL: str = "http://localhost:3000"
    BACKEND_BASE_URL: str = "http://localhost:8000"

    @staticmethod
    def normalize_database_url(raw_url: str, *, is_production: bool = False) -> str:
        url = (raw_url or "").strip().strip('"').strip("'").strip()
        if not url or url.startswith("{{"):
            return "" if is_production else "sqlite:///./sentinel_nexus.db"

        if url.startswith("postgres://"):
            url = "postgresql+psycopg2://" + url[len("postgres://") :]
        elif url.startswith("postgresql://"):
            url = "postgresql+psycopg2://" + url[len("postgresql://") :]

        # Azure Database for PostgreSQL Flexible Server requires TLS/SSL
        if ".postgres.database.azure.com" in url.lower() and "sslmode=" not in url.lower():
            sep = "&" if "?" in url else "?"
            url = f"{url}{sep}sslmode=require"
        return url

    @property
    def active_database_url(self) -> str:
        raw = self.DATABASE_URL or self.AZURE_POSTGRES_URL
        return self.normalize_database_url(raw, is_production=self.is_production)

    @property
    def is_production(self) -> bool:
        return self.ENV.lower() == "production"

    def validate_settings(self) -> None:
        """Perform environment validation for production deployments.

        This method raises RuntimeError if required sensitive settings are
        missing when running in production. In development these checks are
        relaxed.
        """
        if not self.is_production:
            return
        missing = []
        if not self.active_database_url:
            missing.append("DATABASE_URL")
        for name in ("SECRET_KEY", "JWT_SECRET_KEY", "FRONTEND_BASE_URL", "BACKEND_BASE_URL"):
            if not getattr(self, name, None):
                missing.append(name)
        if missing:
            raise RuntimeError(f"Missing required production settings: {', '.join(missing)}")


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    # Validate when loaded so the application fails fast on misconfiguration
    try:
        s.validate_settings()
    except Exception:
        # Re-raise for the caller to handle; fail-fast behavior is desired
        raise
    return s
