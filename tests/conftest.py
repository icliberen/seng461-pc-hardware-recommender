import pytest

from app import create_app


@pytest.fixture()
def app():
    """Provide a deterministic Flask application configured for testing."""
    test_app = create_app("testing")
    yield test_app


@pytest.fixture()
def client(app):
    """Provide a Flask test client."""
    return app.test_client()
