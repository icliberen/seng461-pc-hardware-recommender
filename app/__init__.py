import os
from typing import Any

import click
from flask import Flask, jsonify, request
from flask_wtf.csrf import CSRFError
from werkzeug.exceptions import HTTPException

from app.blueprints import api_bp, main_bp
from app.config import CONFIG_MAP, load_env_config
from app.extensions import csrf, db, mail


def create_app(
    config_name: str | None = None,
    config_overrides: dict[str, Any] | None = None,
) -> Flask:
    """Create and configure a Flask application instance."""
    resolved_name = (config_name or os.getenv("FLASK_ENV") or "development").lower()
    if resolved_name not in CONFIG_MAP:
        raise ValueError(f"Unknown config name: {resolved_name!r}")

    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(CONFIG_MAP[resolved_name])
    app.config.update(load_env_config(resolved_name))
    if config_overrides:
        app.config.update(config_overrides)

    if resolved_name == "production" and not str(app.config.get("SECRET_KEY") or "").strip():
        raise RuntimeError("SECRET_KEY must be set in production.")

    os.makedirs(app.instance_path, exist_ok=True)

    db.init_app(app)
    csrf.init_app(app)
    mail.init_app(app)
    from app import models  # noqa: F401 - register models with SQLAlchemy metadata

    csrf.exempt(api_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(api_bp)
    _register_api_error_handlers(app)
    _register_cli_commands(app)
    return app


def _wants_json_error() -> bool:
    """Return True when the caller expects a JSON error payload."""
    return (
        request.path.startswith("/api/")
        or request.headers.get("X-Requested-With") == "fetch"
    )


def _register_api_error_handlers(app: Flask) -> None:
    """Return JSON error payloads for /api/ HTTP errors and fetch CSRF errors."""

    def handle_http_error(err: HTTPException):
        if request.path.startswith("/api/") or (
            isinstance(err, CSRFError) and _wants_json_error()
        ):
            return jsonify(
                {
                    "error": err.name,
                    "message": err.description,
                    "status": err.code,
                }
            ), err.code
        return err

    def handle_server_error(err: Exception):
        if _wants_json_error():
            if isinstance(err, HTTPException):
                return jsonify(
                    {
                        "error": err.name,
                        "message": err.description,
                        "status": err.code,
                    }
                ), err.code
            return jsonify(
                {
                    "error": "Internal Server Error",
                    "message": "An unexpected error occurred.",
                    "status": 500,
                }
            ), 500
        return err

    app.register_error_handler(HTTPException, handle_http_error)
    app.register_error_handler(500, handle_server_error)


def _register_cli_commands(app: Flask) -> None:
    """Register application CLI management commands."""

    @app.cli.command("init-db")
    def init_db_command() -> None:
        """Create all database tables."""
        db.create_all()
        click.echo("Initialized the database.")
