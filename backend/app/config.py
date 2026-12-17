"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    """Runtime configuration for the ShiftRelay backend."""

    model_config = SettingsConfigDict(
        env_file=(
            str(PROJECT_ROOT / ".env"),
            str(BACKEND_ROOT / ".env"),
        ),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    gemini_api_key: str = ""
    gemini_live_model: str = "gemini-2.5-flash-native-audio-preview-12-2025"
    gemini_api_version: str = "v1beta"
    gemini_voice_name: str = "Kore"
    database_url: str = "sqlite:///./shiftrelay.db"
    app_timezone: str = "Asia/Kolkata"
    allowed_origins: str = "http://localhost:3000"
    log_level: str = "INFO"

    @field_validator("app_timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        """Ensure the configured timezone exists in the IANA database."""
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Invalid APP_TIMEZONE: {value}") from exc
        return value

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, value: str) -> str:
        """Normalize log level names."""
        normalized = value.strip().upper()
        valid = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if normalized not in valid:
            raise ValueError(f"Invalid LOG_LEVEL: {value}")
        return normalized

    @property
    def allowed_origins_list(self) -> list[str]:
        """Parse comma-separated CORS origins."""
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]

    @property
    def voice_provider_configured(self) -> bool:
        """Return whether a Gemini API key is configured without exposing it."""
        return bool(self.gemini_api_key.strip())

    @property
    def sqlite_path(self) -> Path:
        """Resolve a SQLite filesystem path from DATABASE_URL."""
        url = self.database_url.strip()
        if not url.startswith("sqlite:///"):
            raise ValueError("Only sqlite:/// database URLs are supported in ShiftRelay MVP.")

        raw_path = url.removeprefix("sqlite:///")
        if raw_path == ":memory:":
            return Path(":memory:")

        candidate = Path(raw_path)
        if not candidate.is_absolute():
            candidate = (BACKEND_ROOT / candidate).resolve()
        return candidate


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
