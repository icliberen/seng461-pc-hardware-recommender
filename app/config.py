import os
from typing import Any


def _normalize_database_url(url: str | None) -> str:
    """Return a SQLAlchemy-compatible database URL with a SQLite default."""
    if not url:
        return "sqlite:///app.db"
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://"):]
    return url


def _env_bool(name: str, default: bool = False) -> bool:
    """Parse a boolean environment variable."""
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes"}


def _env_int(name: str, default: int) -> int:
    """Parse an integer environment variable, falling back on blank or invalid values."""
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


def load_env_config(config_name: str) -> dict[str, Any]:
    """Read environment-backed settings at app creation time."""
    if config_name == "testing":
        return {}

    default_secret = "dev-insecure-secret-key" if config_name == "development" else ""
    values: dict[str, Any] = {
        "SECRET_KEY": os.getenv("SECRET_KEY", default_secret),
        "SQLALCHEMY_DATABASE_URI": _normalize_database_url(os.getenv("DATABASE_URL")),
        "GEMINI_API_KEY": os.getenv("GEMINI_API_KEY", ""),
        "GEMINI_MODEL": os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
        "CHAT_RATE_LIMIT_PER_MINUTE": _env_int("CHAT_RATE_LIMIT_PER_MINUTE", 30),
        "MAIL_SERVER": os.getenv("MAIL_SERVER", ""),
        "MAIL_PORT": _env_int("MAIL_PORT", 587),
        "MAIL_USE_TLS": _env_bool("MAIL_USE_TLS", default=True),
        "MAIL_USERNAME": os.getenv("MAIL_USERNAME", ""),
        "MAIL_PASSWORD": os.getenv("MAIL_PASSWORD", ""),
        "MAIL_DEFAULT_SENDER": os.getenv(
            "MAIL_DEFAULT_SENDER",
            "noreply@pc-hardware-advisor.local",
        ),
    }
    if config_name == "development":
        values["DEBUG"] = _env_bool("FLASK_DEBUG", default=True)
    return values


class BaseConfig:
    """Shared default Flask configuration."""

    SECRET_KEY = os.getenv("SECRET_KEY", "dev-insecure-secret-key")
    SQLALCHEMY_DATABASE_URI = _normalize_database_url(os.getenv("DATABASE_URL"))
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    USE_MOCK_AI = False
    CHAT_RATE_LIMIT_PER_MINUTE = _env_int("CHAT_RATE_LIMIT_PER_MINUTE", 30)
    MAIL_SERVER = os.getenv("MAIL_SERVER", "")
    MAIL_PORT = _env_int("MAIL_PORT", 587)
    MAIL_USE_TLS = _env_bool("MAIL_USE_TLS", default=True)
    MAIL_USERNAME = os.getenv("MAIL_USERNAME", "")
    MAIL_PASSWORD = os.getenv("MAIL_PASSWORD", "")
    MAIL_DEFAULT_SENDER = os.getenv(
        "MAIL_DEFAULT_SENDER",
        "noreply@pc-hardware-advisor.local",
    )
    APP_VERSION = "0.1.0"


class DevelopmentConfig(BaseConfig):
    """Local development configuration."""

    DEBUG = True


class TestingConfig(BaseConfig):
    """Deterministic configuration for offline automated tests."""

    TESTING = True
    DEBUG = False
    SECRET_KEY = "test-secret-key"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    WTF_CSRF_ENABLED = False
    GEMINI_API_KEY = ""
    USE_MOCK_AI = True
    CHAT_RATE_LIMIT_PER_MINUTE = 0
    MAIL_SUPPRESS_SEND = True


class ProductionConfig(BaseConfig):
    """Production configuration requiring an explicit secret key."""

    DEBUG = False
    TESTING = False
    SECRET_KEY = os.getenv("SECRET_KEY", "")


CONFIG_MAP = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}
