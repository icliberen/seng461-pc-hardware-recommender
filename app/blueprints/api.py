import math
import time
from datetime import datetime, timezone
from typing import Any

from flask import Blueprint, current_app, jsonify, request, session as flask_session

from app.blueprints.main import build_health_payload
from app.extensions import db
from app.models import BuildPart, ChatMessage, ChatSession, SavedBuild
from app.services import (
    AdvisorError,
    evaluate_build_compatibility,
    get_advisor_service,
    normalize_category,
)

api_bp = Blueprint("api", __name__, url_prefix="/api/v1")

_MAX_MESSAGE_LENGTH = 4000
_MAX_NAME_LENGTH = 160
_VALID_CURRENCIES = {"USD", "EUR", "GBP", "TRY"}


def _json_error(error: str, message: str, status: int):
    """Return a consistent JSON error payload."""
    return jsonify({"error": error, "message": message, "status": status}), status


def _parse_json_body(*, optional: bool = False) -> tuple[dict[str, Any] | None, Any]:
    """Parse a JSON object body, returning (payload, error_response)."""
    raw = request.get_data(as_text=True)
    if optional and not raw.strip():
        return {}, None

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return None, _json_error(
            "Bad Request",
            "Request body must be a valid JSON object.",
            400,
        )
    return payload, None


def _get_or_404(model: Any, entity_id: int, label: str) -> tuple[Any, Any]:
    """Fetch a model row by primary key or return a 404 JSON response."""
    instance = db.session.get(model, entity_id)
    if instance is None:
        return None, _json_error("Not Found", f"{label} {entity_id} not found.", 404)
    return instance, None


def _check_chat_rate_limit():
    """Enforce per-app sliding-window rate limit for chat endpoints."""
    limit = int(current_app.config.get("CHAT_RATE_LIMIT_PER_MINUTE", 0) or 0)
    if limit <= 0:
        return None

    buckets = current_app.extensions.setdefault("chat_rate_buckets", {})
    key = request.remote_addr or "local"
    now = time.monotonic()

    stale_keys = [
        bucket_key
        for bucket_key, timestamps in buckets.items()
        if not any(now - ts < 60.0 for ts in timestamps)
    ]
    for bucket_key in stale_keys:
        del buckets[bucket_key]

    recent = [ts for ts in buckets.get(key, []) if now - ts < 60.0]

    if len(recent) >= limit:
        buckets[key] = recent
        return _json_error(
            "Rate Limit Exceeded",
            f"Rate limit of {limit} chat requests per minute exceeded.",
            429,
        )

    recent.append(now)
    buckets[key] = recent
    return None


def _derive_session_title(message: str) -> str:
    """Create a concise session title from the first user prompt."""
    compact = " ".join(message.split())
    if len(compact) <= 60:
        return compact
    return f"{compact[:57].rstrip()}..."


def _normalize_parts_payload(raw_parts: Any) -> tuple[list[dict[str, Any]] | None, str | None]:
    """Validate and normalize part dictionaries submitted to /api/v1/builds."""
    if not isinstance(raw_parts, list) or not raw_parts:
        return None, "'parts' must be a non-empty list of hardware components."

    normalized: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_parts):
        if not isinstance(item, dict):
            return None, f"Part at index {idx} must be a JSON object."

        name = str(item.get("name") or "").strip()
        if not name or len(name) > 200:
            return None, f"Part at index {idx} must have a non-empty 'name' (<= 200 chars)."

        raw_price = item.get("price", 0.0)
        if isinstance(raw_price, bool) or not isinstance(raw_price, (int, float)):
            return None, f"Part '{name}' must have a numeric 'price'."
        price = float(raw_price)
        if not math.isfinite(price) or price < 0.0:
            return None, f"Part '{name}' must have a non-negative finite 'price'."

        normalized.append(
            {
                "category": normalize_category(item.get("category")),
                "name": name,
                "price": round(price, 2),
                "specs": str(item.get("specs") or "").strip()[:255],
                "note": str(item.get("note") or "").strip(),
            }
        )
    return normalized, None


def _parse_currency(raw: Any) -> tuple[str | None, Any]:
    """Validate an ISO currency code against supported currencies."""
    currency = str(raw).strip().upper()
    if currency not in _VALID_CURRENCIES:
        return None, _json_error(
            "Bad Request",
            f"Unsupported currency '{currency}'. Allowed: {', '.join(sorted(_VALID_CURRENCIES))}.",
            400,
        )
    return currency, None


def _merge_preferences(raw_preferences: Any) -> tuple[dict[str, Any] | None, Any]:
    """Merge session-level user preferences with per-request overrides."""
    merged: dict[str, Any] = {}
    session_prefs = flask_session.get("preferences")
    if isinstance(session_prefs, dict):
        merged.update(session_prefs)

    if raw_preferences is None:
        return merged, None
    if not isinstance(raw_preferences, dict):
        return None, _json_error("Bad Request", "'preferences' must be a JSON object.", 400)

    if "currency" in raw_preferences and raw_preferences["currency"] is not None:
        currency, currency_error = _parse_currency(raw_preferences["currency"])
        if currency_error:
            return None, currency_error
        merged["currency"] = currency

    if "target_budget" in raw_preferences and raw_preferences["target_budget"] is not None:
        raw_budget = raw_preferences["target_budget"]
        if (
            isinstance(raw_budget, bool)
            or not isinstance(raw_budget, (int, float))
            or not math.isfinite(raw_budget)
            or raw_budget <= 0
        ):
            return None, _json_error(
                "Bad Request",
                "'preferences.target_budget' must be a positive finite number.",
                400,
            )
        merged["target_budget"] = round(float(raw_budget), 2)

    return merged, None


@api_bp.get("/health")
def api_health():
    """Return versioned API health status as JSON."""
    return jsonify({**build_health_payload(), "api_version": "v1"}), 200


@api_bp.get("/sessions")
def list_sessions():
    """List all chat sessions ordered by most recently updated."""
    sessions = ChatSession.query.order_by(
        ChatSession.updated_at.desc(),
        ChatSession.id.desc(),
    ).all()
    return jsonify({"sessions": [item.to_dict() for item in sessions]}), 200


@api_bp.post("/sessions")
def create_session():
    """Create a new chat session."""
    payload, error = _parse_json_body(optional=True)
    if error:
        return error

    raw_title = payload.get("title")
    title = "New Hardware Chat"
    if raw_title is not None:
        if not isinstance(raw_title, str):
            return _json_error("Bad Request", "'title' must be a string.", 400)
        cleaned_title = raw_title.strip()
        if not cleaned_title or len(cleaned_title) > _MAX_NAME_LENGTH:
            return _json_error(
                "Bad Request",
                f"'title' must be 1 to {_MAX_NAME_LENGTH} characters.",
                400,
            )
        title = cleaned_title

    chat_session = ChatSession(title=title)
    db.session.add(chat_session)
    db.session.commit()
    return jsonify({"session": chat_session.to_dict()}), 201


@api_bp.get("/sessions/<int:session_id>")
def get_session(session_id: int):
    """Return a single chat session with its messages and current build."""
    chat_session, error = _get_or_404(ChatSession, session_id, "Chat session")
    if error:
        return error
    return jsonify({"session": chat_session.to_dict(include_messages=True)}), 200


@api_bp.delete("/sessions/<int:session_id>")
def delete_session(session_id: int):
    """Delete a chat session and cascade its messages while keeping saved builds."""
    chat_session, error = _get_or_404(ChatSession, session_id, "Chat session")
    if error:
        return error

    db.session.delete(chat_session)
    db.session.commit()
    return jsonify({"deleted": True, "id": session_id}), 200


@api_bp.get("/sessions/<int:session_id>/messages")
def list_session_messages(session_id: int):
    """Return ordered messages and active build snapshot for a chat session."""
    chat_session, error = _get_or_404(ChatSession, session_id, "Chat session")
    if error:
        return error

    return jsonify(
        {
            "session_id": chat_session.id,
            "current_build": chat_session.current_build,
            "messages": [msg.to_dict() for msg in chat_session.messages],
        }
    ), 200


@api_bp.post("/sessions/<int:session_id>/chat")
def post_chat_message(session_id: int):
    """Send a user message to the AI advisor, persist the turn, and return JSON."""
    chat_session, error = _get_or_404(ChatSession, session_id, "Chat session")
    if error:
        return error

    rate_error = _check_chat_rate_limit()
    if rate_error:
        return rate_error

    payload, body_error = _parse_json_body(optional=False)
    if body_error:
        return body_error

    raw_message = payload.get("message")
    if not isinstance(raw_message, str) or not raw_message.strip():
        return _json_error("Bad Request", "'message' must be a non-empty string.", 400)
    message_text = raw_message.strip()
    if len(message_text) > _MAX_MESSAGE_LENGTH:
        return _json_error(
            "Bad Request",
            f"'message' must not exceed {_MAX_MESSAGE_LENGTH} characters.",
            400,
        )

    preferences, pref_error = _merge_preferences(payload.get("preferences"))
    if pref_error:
        return pref_error

    history = [
        {"role": msg.role, "content": msg.content}
        for msg in chat_session.messages
    ]
    advisor = current_app.extensions.get("advisor_service") or get_advisor_service(
        current_app.config
    )

    try:
        result = advisor.advise(
            user_message=message_text,
            history=history,
            current_build=chat_session.current_build,
            preferences=preferences,
        )
    except AdvisorError as exc:
        label = "Rate Limit Exceeded" if exc.status_code == 429 else "Upstream AI Error"
        return _json_error(label, str(exc), exc.status_code)

    user_msg = ChatMessage(
        session_id=chat_session.id,
        role="user",
        content=message_text,
    )
    assistant_msg = ChatMessage(
        session_id=chat_session.id,
        role="assistant",
        content=result.reply_markdown,
    )
    assistant_msg.grounding_sources = result.grounding_sources

    build_updated = result.build is not None
    if build_updated:
        chat_session.current_build = result.build
    if chat_session.title == "New Hardware Chat":
        chat_session.title = _derive_session_title(message_text)
    chat_session.updated_at = datetime.now(timezone.utc)

    db.session.add_all([user_msg, assistant_msg])
    db.session.commit()

    return jsonify(
        {
            "session": chat_session.to_dict(),
            "user_message": user_msg.to_dict(),
            "assistant_message": assistant_msg.to_dict(),
            "reply_markdown": result.reply_markdown,
            "grounding_sources": result.grounding_sources,
            "current_build": chat_session.current_build,
            "build_updated": build_updated,
            "ai_mode": result.ai_mode,
            "model_name": result.model_name,
        }
    ), 200


@api_bp.get("/builds")
def list_builds():
    """List all explicitly saved PC builds ordered newest first."""
    builds = SavedBuild.query.order_by(
        SavedBuild.created_at.desc(),
        SavedBuild.id.desc(),
    ).all()
    return jsonify({"builds": [build.to_dict(include_parts=True) for build in builds]}), 200


@api_bp.post("/builds")
def create_build():
    """Persist a saved PC build from explicit parts or a chat session's active draft."""
    payload, error = _parse_json_body(optional=False)
    if error:
        return error

    raw_name = payload.get("name")
    if not isinstance(raw_name, str) or not raw_name.strip():
        return _json_error("Bad Request", "'name' must be a non-empty string.", 400)
    build_name = raw_name.strip()
    if len(build_name) > _MAX_NAME_LENGTH:
        return _json_error(
            "Bad Request",
            f"'name' must not exceed {_MAX_NAME_LENGTH} characters.",
            400,
        )

    linked_session: ChatSession | None = None
    session_id = payload.get("session_id")
    if session_id is not None:
        if isinstance(session_id, bool) or not isinstance(session_id, int):
            return _json_error("Bad Request", "'session_id' must be an integer.", 400)
        linked_session, session_error = _get_or_404(ChatSession, session_id, "Chat session")
        if session_error:
            return session_error

    draft = linked_session.current_build if linked_session else None
    raw_parts = payload.get("parts")
    has_explicit_parts = raw_parts is not None
    if not has_explicit_parts:
        if not draft or not draft.get("parts"):
            return _json_error(
                "Bad Request",
                "Provide 'parts' or a 'session_id' with an active build draft.",
                400,
            )
        raw_parts = draft["parts"]

    normalized_parts, parts_error = _normalize_parts_payload(raw_parts)
    if parts_error:
        return _json_error("Bad Request", parts_error, 400)

    source_meta = {} if has_explicit_parts else (draft or {})
    currency, currency_error = _parse_currency(
        payload.get("currency") or source_meta.get("currency") or "USD"
    )
    if currency_error:
        return currency_error

    raw_wattage = payload.get("estimated_wattage", source_meta.get("estimated_wattage", 0))
    if (
        isinstance(raw_wattage, bool)
        or not isinstance(raw_wattage, (int, float))
        or not math.isfinite(raw_wattage)
        or raw_wattage < 0
    ):
        return _json_error(
            "Bad Request",
            "'estimated_wattage' must be a non-negative finite integer.",
            400,
        )

    evaluated = evaluate_build_compatibility(
        {
            "build_name": build_name,
            "currency": currency,
            "use_case": str(payload.get("use_case") or source_meta.get("use_case") or "").strip()[:120],
            "estimated_wattage": int(round(raw_wattage)),
            "compatibility_status": str(
                payload.get("compatibility_status")
                or source_meta.get("compatibility_status")
                or "unknown"
            ),
            "compatibility_notes": str(
                payload.get("compatibility_notes")
                or source_meta.get("compatibility_notes")
                or ""
            ),
            "parts": normalized_parts,
        }
    )

    saved_build = SavedBuild(
        session_id=linked_session.id if linked_session else None,
        name=build_name,
        use_case=evaluated["use_case"] or None,
        currency=evaluated["currency"],
        total_price=evaluated["total_price"],
        estimated_wattage=evaluated["estimated_wattage"],
        compatibility_status=evaluated["compatibility_status"],
        compatibility_notes=evaluated["compatibility_notes"] or None,
    )
    saved_build.parts = [
        BuildPart(
            category=part["category"],
            name=part["name"],
            price=part["price"],
            specs=part["specs"] or None,
            note=part["note"] or None,
        )
        for part in evaluated["parts"]
    ]

    db.session.add(saved_build)
    db.session.commit()
    return jsonify({"build": saved_build.to_dict(include_parts=True)}), 201


@api_bp.get("/builds/<int:build_id>")
def get_build(build_id: int):
    """Return a saved PC build and its parts."""
    build, error = _get_or_404(SavedBuild, build_id, "Saved build")
    if error:
        return error
    return jsonify({"build": build.to_dict(include_parts=True)}), 200


@api_bp.delete("/builds/<int:build_id>")
def delete_build(build_id: int):
    """Delete a saved PC build and cascade its parts."""
    build, error = _get_or_404(SavedBuild, build_id, "Saved build")
    if error:
        return error

    db.session.delete(build)
    db.session.commit()
    return jsonify({"deleted": True, "id": build_id}), 200
