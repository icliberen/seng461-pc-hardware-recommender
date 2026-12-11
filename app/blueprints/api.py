from flask import Blueprint, jsonify

from app.blueprints.main import build_health_payload

api_bp = Blueprint("api", __name__, url_prefix="/api/v1")


@api_bp.get("/health")
def api_health():
    """Return versioned API health status as JSON."""
    return jsonify({**build_health_payload(), "api_version": "v1"}), 200
