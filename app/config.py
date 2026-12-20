"""Application configuration loaded from environment variables.

Production safety rules enforced here:
- APP_ENV=production requires a strong, non-default SECRET_KEY (startup fails otherwise).
- Demo accounts and the public demo-login endpoint are only available when DEMO_MODE is on,
  and DEMO_MODE is off by default in production.
"""

import os
from functools import lru_cache
from dotenv import load_dotenv

load_dotenv()

# The old development fallback key. It is public (it was committed to the repo), so it is
# never accepted, even in development: a random per-process key is used instead.
_PUBLIC_DEV_SECRET = "open-doors-rvce-dtl-sdg4-dev-secret-change-in-prod"


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    raw = (os.getenv(name) or "").strip()
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


def _csv(name: str) -> list[str]:
    return [p.strip() for p in (os.getenv(name) or "").split(",") if p.strip()]


class ConfigError(RuntimeError):
    pass


def _load_or_create_dev_secret() -> str:
    import secrets as _secrets
    from pathlib import Path

    path = Path(os.getenv("DEV_SECRET_FILE", ".dev_secret_key"))
    try:
        existing = path.read_text(encoding="utf-8").strip()
        if len(existing) >= 32:
            return existing
    except OSError:
        pass
    secret = _secrets.token_urlsafe(48)
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(secret, encoding="utf-8")
        os.replace(tmp, path)  # atomic write
    except OSError:
        pass  # read-only checkout: fall back to a per-process key
    return secret


class Settings:
    def __init__(self) -> None:
        self.APP_NAME: str = os.getenv("APP_NAME", "Open Doors")
        self.APP_ENV: str = (os.getenv("APP_ENV", "development").strip().lower() or "development")
        self.IS_PRODUCTION: bool = self.APP_ENV == "production"
        self.DEMO_MODE: bool = _bool("DEMO_MODE", default=not self.IS_PRODUCTION)

        secret = (os.getenv("SECRET_KEY") or "").strip()
        if secret == _PUBLIC_DEV_SECRET:
            secret = ""
        if self.IS_PRODUCTION and len(secret) < 32:
            raise ConfigError(
                "SECRET_KEY must be set to a random value of at least 32 characters when "
                "APP_ENV=production. Generate one with: python -c \"import secrets; print(secrets.token_urlsafe(48))\""
            )
        if not secret:
            # Development only: a random key stored in a git-ignored local file, so tokens can
            # never be forged with a publicly known key and survive `--reload` restarts.
            secret = _load_or_create_dev_secret()
        self.SECRET_KEY: str = secret
        self.ALGORITHM: str = "HS256"
        self.ACCESS_TOKEN_EXPIRE_MINUTES: int = _int("ACCESS_TOKEN_EXPIRE_MINUTES", 60 * 24 * 7)

        db_url = os.getenv("DATABASE_URL", "sqlite:///./open_doors.db").strip()
        if db_url.startswith("postgres://"):
            db_url = "postgresql+psycopg://" + db_url[len("postgres://"):]
        elif db_url.startswith("postgresql://"):
            db_url = "postgresql+psycopg://" + db_url[len("postgresql://"):]
        self.DATABASE_URL: str = db_url
        self.GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "").strip()
        self.GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()

        self.CORS_ORIGINS: list[str] = _csv("CORS_ORIGINS")
        self.ALLOWED_EMAIL_DOMAINS: list[str] = [d.lower().lstrip("@") for d in _csv("ALLOWED_EMAIL_DOMAINS")]
        self.ENABLE_API_DOCS: bool = _bool("ENABLE_API_DOCS", default=not self.IS_PRODUCTION)
        self.MAX_UPLOAD_MB: int = _int("MAX_UPLOAD_MB", 5)
        self.RATE_LIMIT_ENABLED: bool = _bool("RATE_LIMIT_ENABLED", default=True)
        self.GUEST_CHAT_RETENTION_DAYS: int = _int("GUEST_CHAT_RETENTION_DAYS", 7)

        self.ADMIN_EMAIL: str = (os.getenv("ADMIN_EMAIL") or "").strip().lower()
        self.ADMIN_PASSWORD: str = os.getenv("ADMIN_PASSWORD") or ""
        self.ADMIN_NAME: str = (os.getenv("ADMIN_NAME") or "Platform Admin").strip()

        # Importing listings from outside sources (see app/ingest).
        self.INGEST_ENABLED: bool = _bool("INGEST_ENABLED", default=True)
        self.INGEST_CHECK_MINUTES: int = max(1, _int("INGEST_CHECK_MINUTES", 15))
        self.INGEST_USER_AGENT: str = os.getenv("INGEST_USER_AGENT", "OpenDoorsBot/1.0 (student opportunity listings)").strip()
        self.CLIST_USERNAME: str = os.getenv("CLIST_USERNAME", "").strip()
        self.CLIST_API_KEY: str = os.getenv("CLIST_API_KEY", "").strip()
        self.KAGGLE_USERNAME: str = os.getenv("KAGGLE_USERNAME", "").strip()
        self.KAGGLE_KEY: str = os.getenv("KAGGLE_KEY", "").strip()
        self.IMAP_HOST: str = os.getenv("IMAP_HOST", "").strip()
        self.IMAP_PORT: int = _int("IMAP_PORT", 993)
        self.IMAP_USER: str = os.getenv("IMAP_USER", "").strip()
        self.IMAP_PASSWORD: str = os.getenv("IMAP_PASSWORD", "")
        self.IMAP_FOLDER: str = os.getenv("IMAP_FOLDER", "INBOX").strip() or "INBOX"


@lru_cache
def get_settings() -> Settings:
    return Settings()
