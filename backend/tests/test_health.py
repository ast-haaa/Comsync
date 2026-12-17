"""Phase 1 backend foundation tests for /health and configuration."""

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import app


def test_health_endpoint_initializes_sqlite_schema(tmp_path: Path, monkeypatch) -> None:
    """Verify startup creates all SQLite tables and /health reports them accurately."""
    db_file = tmp_path / "test_shiftrelay.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("APP_TIMEZONE", "Asia/Kolkata")
    get_settings.cache_clear()

    try:
        with TestClient(app) as client:
            response = client.get("/health")
        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "ok"
        assert payload["service"] == "shiftrelay-backend"
        assert payload["phase"] == "1-foundation"
        assert payload["database"] == "connected"
        assert payload["schema_ready"] is True
        assert set(["tasks", "handovers", "sessions", "pending_actions"]).issubset(
            set(payload["tables"])
        )
        assert payload["voice_provider_configured"] is False
        assert payload["timezone"] == "Asia/Kolkata"
        assert db_file.exists()
    finally:
        get_settings.cache_clear()


def test_settings_rejects_invalid_timezone() -> None:
    """Verify invalid IANA timezone names fail validation loudly."""
    try:
        Settings(app_timezone="Invalid/Timezone")
        assert False, "Expected ValueError for invalid timezone"
    except ValueError as exc:
        assert "Invalid APP_TIMEZONE" in str(exc)


def test_health_returns_503_when_database_fails(tmp_path: Path, monkeypatch) -> None:
    """Verify /health does not report false success when SQLite check fails."""
    db_file = tmp_path / "fail_test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    get_settings.cache_clear()

    def fail_db(_: Path) -> tuple[bool, bool, list[str]]:
        raise RuntimeError("Simulated SQLite error")

    monkeypatch.setattr("app.main.check_database_health", fail_db)
    try:
        with TestClient(app) as client:
            response = client.get("/health")
        assert response.status_code == 503
        payload = response.json()
        assert payload["status"] == "error"
        assert payload["database"] == "error"
        assert payload["schema_ready"] is False
    finally:
        get_settings.cache_clear()
