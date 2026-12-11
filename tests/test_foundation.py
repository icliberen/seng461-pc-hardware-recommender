import pytest

from app import create_app
from app.config import _normalize_database_url


def test_testing_config_defaults(app):
    assert app.config["TESTING"] is True
    assert app.config["DEBUG"] is False
    assert app.config["USE_MOCK_AI"] is True
    assert app.config["SQLALCHEMY_DATABASE_URI"] == "sqlite:///:memory:"
    assert app.config["WTF_CSRF_ENABLED"] is False


def test_development_config_defaults():
    dev_app = create_app("development")
    assert dev_app.config["DEBUG"] is True
    assert dev_app.config["TESTING"] is False


def test_production_config_requires_secret_key(monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app("production", config_overrides={"SECRET_KEY": ""})

    prod_app = create_app(
        "production",
        config_overrides={"SECRET_KEY": "prod-secret-value"},
    )
    assert prod_app.config["DEBUG"] is False
    assert prod_app.config["TESTING"] is False


def test_invalid_config_name_raises_value_error():
    with pytest.raises(ValueError, match="Unknown config name"):
        create_app("invalid")


def test_normalize_database_url():
    assert _normalize_database_url(None) == "sqlite:///app.db"
    assert _normalize_database_url("") == "sqlite:///app.db"
    assert _normalize_database_url("sqlite:///app.db") == "sqlite:///app.db"
    assert (
        _normalize_database_url("postgres://user:pass@host:5432/db")
        == "postgresql://user:pass@host:5432/db"
    )


def test_index_route_returns_html(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"AI PC Hardware Advisor" in response.data


def test_health_endpoint_defaults_to_mock_mode(client):
    response = client.get("/health")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload == {
        "status": "ok",
        "service": "pc-hardware-advisor",
        "version": "0.1.0",
        "ai_mode": "mock",
    }


def test_health_endpoint_reports_live_mode_when_key_present():
    live_app = create_app(
        "testing",
        config_overrides={
            "GEMINI_API_KEY": "test-api-key",
            "USE_MOCK_AI": False,
        },
    )
    response = live_app.test_client().get("/health")
    assert response.status_code == 200
    assert response.get_json()["ai_mode"] == "live"


def test_api_v1_health_endpoint(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["status"] == "ok"
    assert payload["api_version"] == "v1"


def test_api_v1_unknown_route_returns_json_404(client):
    response = client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    assert response.is_json
    payload = response.get_json()
    assert payload["status"] == 404
    assert payload["error"] == "Not Found"
