import pytest

from app import create_app
from app.extensions import db


@pytest.fixture()
def app():
    """Provide a deterministic Flask application with an initialized in-memory DB."""
    test_app = create_app("testing")
    with test_app.app_context():
        db.create_all()
        yield test_app
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    """Provide a Flask test client."""
    return app.test_client()


@pytest.fixture()
def runner(app):
    """Provide a Flask CLI test runner."""
    return app.test_cli_runner()
