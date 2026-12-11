from flask import Blueprint, current_app, jsonify

main_bp = Blueprint("main", __name__)


def get_ai_mode() -> str:
    """Return 'live' when Gemini is configured without mock override, else 'mock'."""
    has_key = bool(current_app.config.get("GEMINI_API_KEY"))
    use_mock = bool(current_app.config.get("USE_MOCK_AI"))
    return "live" if has_key and not use_mock else "mock"


def build_health_payload() -> dict[str, str]:
    """Build the canonical service health payload."""
    return {
        "status": "ok",
        "service": "pc-hardware-advisor",
        "version": current_app.config.get("APP_VERSION", "0.1.0"),
        "ai_mode": get_ai_mode(),
    }


@main_bp.get("/")
def index():
    """Render a minimal foundation landing page."""
    return (
        "<!doctype html>"
        "<html lang=\"en\">"
        "<head><meta charset=\"utf-8\"><title>AI PC Hardware Advisor</title></head>"
        "<body>"
        "<h1>AI PC Hardware Advisor</h1>"
        "<p>Application foundation is running.</p>"
        "<ul>"
        "<li><a href=\"/health\">/health</a></li>"
        "<li><a href=\"/api/v1/health\">/api/v1/health</a></li>"
        "</ul>"
        "</body>"
        "</html>",
        200,
    )


@main_bp.get("/health")
def health():
    """Return application health status as JSON."""
    return jsonify(build_health_payload()), 200
