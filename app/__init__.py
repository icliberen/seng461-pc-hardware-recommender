import os
from typing import Any

from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException

from app.blueprints import api_bp, main_bp
from app.config import CONFIG_MAP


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
    if config_overrides:
        app.config.update(config_overrides)

    if resolved_name == "production" and not app.config.get("SECRET_KEY"):
        raise RuntimeError("SECRET_KEY must be set in production.")

    os.makedirs(app.instance_path, exist_ok=True)

    app.register_blueprint(main_bp)
    app.register_blueprint(api_bp)
    _register_api_error_handlers(app)
    return app


def _register_api_error_handlers(app: Flask) -> None:
    """Return JSON error payloads for HTTP errors under /api/."""

    def handle_http_error(err: HTTPException):
        if request.path.startswith("/api/"):
            return jsonify(
                {
                    "error": err.name,
                    "message": err.description,
                    "status": err.code,
                }
            ), err.code
        return err

    for code in (404, 405, 500):
        app.register_error_handler(code, handle_http_error)
