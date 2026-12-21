from datetime import datetime, timezone
from typing import Any

from flask import (
    Blueprint,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session as flask_session,
    url_for,
)

from app.extensions import db
from app.forms import DeleteBuildForm, EmailBuildForm, PreferencesForm, SaveBuildForm
from app.models import BuildPart, ChatMessage, ChatSession, SavedBuild
from app.services import (
    EmailDeliveryError,
    evaluate_build_compatibility,
    send_build_summary_email,
)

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


def _get_preferences() -> dict[str, Any]:
    """Read normalized user preferences from the signed Flask session."""
    raw = flask_session.get("preferences")
    if not isinstance(raw, dict):
        return {"currency": "USD", "target_budget": None}
    return {
        "currency": str(raw.get("currency") or "USD").upper(),
        "target_budget": raw.get("target_budget"),
    }


def _wants_json_response() -> bool:
    """Detect async fetch form submissions expecting JSON payloads."""
    return request.headers.get("X-Requested-With") == "fetch"


def _first_form_error(form) -> str:
    """Extract a readable single validation message from a WTForms instance."""
    for errors in form.errors.values():
        if errors:
            return str(errors[0])
    return "Please check the submitted form fields."


def _saved_build_to_draft(saved: SavedBuild) -> dict[str, Any]:
    """Convert a SavedBuild row into a chat session current_build snapshot."""
    return {
        "build_name": saved.name,
        "currency": saved.currency,
        "use_case": saved.use_case or "General / Gaming",
        "total_price": round(saved.total_price or 0.0, 2),
        "estimated_wattage": saved.estimated_wattage,
        "compatibility_status": saved.compatibility_status,
        "compatibility_notes": saved.compatibility_notes or "",
        "parts": [
            {
                "category": part.category,
                "name": part.name,
                "price": round(part.price or 0.0, 2),
                "specs": part.specs or "",
                "note": part.note or "",
            }
            for part in saved.parts
        ],
    }


def _reopen_build_in_session(saved: SavedBuild) -> ChatSession:
    """Return an existing or newly seeded ChatSession loaded with a saved build."""
    if saved.session_id:
        existing = db.session.get(ChatSession, saved.session_id)
        if existing is not None:
            existing.current_build = _saved_build_to_draft(saved)
            existing.updated_at = datetime.now(timezone.utc)
            db.session.commit()
            return existing

    draft = _saved_build_to_draft(saved)
    reopened = ChatSession(title=saved.name[:160])
    reopened.current_build = draft
    db.session.add(reopened)
    db.session.flush()

    intro = ChatMessage(
        session_id=reopened.id,
        role="assistant",
        content=(
            f"Reopened **{saved.name}** ({saved.currency} {saved.total_price:.2f}). "
            "Ask me to lower the budget, swap any component, or check bottlenecks."
        ),
    )
    db.session.add(intro)
    db.session.commit()
    return reopened


@main_bp.get("/")
def index():
    """Render the Chat-First Split Workspace."""
    reopen_build_id = request.args.get("build_id", type=int)
    if reopen_build_id:
        saved = db.session.get(SavedBuild, reopen_build_id)
        if saved is not None:
            target = _reopen_build_in_session(saved)
            return redirect(url_for("main.index", session_id=target.id))
        flash("Requested saved build was not found.", "warning")

    requested_session_id = request.args.get("session_id", type=int)
    active_session = (
        db.session.get(ChatSession, requested_session_id)
        if requested_session_id
        else None
    )

    sessions = ChatSession.query.order_by(
        ChatSession.updated_at.desc(),
        ChatSession.id.desc(),
    ).all()

    if active_session is None:
        if sessions:
            active_session = sessions[0]
        else:
            active_session = ChatSession(title="New Hardware Chat")
            db.session.add(active_session)
            db.session.commit()
            sessions = [active_session]

    preferences = _get_preferences()
    preferences_form = PreferencesForm(
        currency=preferences["currency"],
        target_budget=preferences["target_budget"],
    )
    save_build_form = SaveBuildForm(session_id=str(active_session.id))
    email_build_form = EmailBuildForm(session_id=str(active_session.id))

    return render_template(
        "index.html",
        ai_mode=get_ai_mode(),
        sessions=[item.to_dict() for item in sessions],
        active_session=active_session.to_dict(include_messages=True),
        preferences=preferences,
        preferences_form=preferences_form,
        save_build_form=save_build_form,
        email_build_form=email_build_form,
        saved_builds_count=SavedBuild.query.count(),
    )


@main_bp.post("/preferences")
def update_preferences():
    """Persist user currency and target budget preferences in signed session."""
    form = PreferencesForm()
    if form.validate_on_submit():
        flask_session["preferences"] = {
            "currency": form.currency.data,
            "target_budget": form.target_budget.data,
        }
        flash("Advisor preferences updated.", "success")
    else:
        flash(_first_form_error(form), "danger")

    next_view = request.form.get("next", "")
    if next_view == "builds":
        return redirect(url_for("main.builds_page"))
    session_id = request.form.get("session_id", type=int)
    return redirect(
        url_for("main.index", session_id=session_id) if session_id else url_for("main.index")
    )


@main_bp.post("/builds/save")
def save_build_from_form():
    """Save the active session build snapshot using a CSRF-protected WTForm."""
    form = SaveBuildForm()
    if not form.validate_on_submit():
        message = _first_form_error(form)
        if _wants_json_response():
            return jsonify({"error": "Validation Error", "message": message}), 400
        flash(message, "danger")
        return redirect(url_for("main.index"))

    try:
        session_id = int(form.session_id.data or 0)
    except ValueError:
        session_id = 0

    chat_session = db.session.get(ChatSession, session_id) if session_id > 0 else None
    draft = chat_session.current_build if chat_session else None
    if not chat_session or not draft or not draft.get("parts"):
        message = "No active build in this chat yet. Ask the AI for a PC build first."
        if _wants_json_response():
            return jsonify({"error": "Bad Request", "message": message}), 400
        flash(message, "warning")
        return redirect(
            url_for("main.index", session_id=chat_session.id)
            if chat_session
            else url_for("main.index")
        )

    evaluated = evaluate_build_compatibility(
        {
            **draft,
            "build_name": form.name.data.strip(),
        }
    )

    saved = SavedBuild(
        session_id=chat_session.id,
        name=form.name.data.strip(),
        use_case=evaluated.get("use_case") or None,
        currency=evaluated.get("currency") or "USD",
        total_price=evaluated["total_price"],
        estimated_wattage=evaluated["estimated_wattage"],
        compatibility_status=evaluated["compatibility_status"],
        compatibility_notes=evaluated.get("compatibility_notes") or None,
    )
    saved.parts = [
        BuildPart(
            category=part["category"],
            name=part["name"],
            price=part["price"],
            specs=part.get("specs") or None,
            note=part.get("note") or None,
        )
        for part in evaluated["parts"]
    ]
    db.session.add(saved)
    db.session.commit()

    if _wants_json_response():
        return jsonify(
            {
                "build": saved.to_dict(include_parts=True),
                "saved_builds_count": SavedBuild.query.count(),
            }
        ), 201

    flash(f"Saved build '{saved.name}'.", "success")
    return redirect(url_for("main.builds_page"))


@main_bp.post("/builds/email")
def email_build_summary():
    """Send or preview an email summary for a session draft or saved build."""
    form = EmailBuildForm()
    if not form.validate_on_submit():
        message = _first_form_error(form)
        if _wants_json_response():
            return jsonify({"error": "Validation Error", "message": message}), 400
        flash(message, "danger")
        return redirect(
            url_for("main.builds_page")
            if request.form.get("build_id")
            else url_for("main.index")
        )

    build_data: dict[str, Any] | None = None
    try:
        build_id = int(form.build_id.data or 0)
    except ValueError:
        build_id = 0
    try:
        session_id = int(form.session_id.data or 0)
    except ValueError:
        session_id = 0

    if build_id > 0:
        saved = db.session.get(SavedBuild, build_id)
        if saved is not None:
            build_data = saved.to_dict(include_parts=True)
    elif session_id > 0:
        chat_session = db.session.get(ChatSession, session_id)
        if chat_session is not None:
            build_data = chat_session.current_build

    if not build_data or not build_data.get("parts"):
        message = "No build found to email."
        if _wants_json_response():
            return jsonify({"error": "Not Found", "message": message}), 404
        flash(message, "warning")
        return redirect(url_for("main.builds_page" if build_id else "main.index"))

    try:
        result = send_build_summary_email(form.recipient.data.strip(), build_data)
    except EmailDeliveryError as exc:
        if _wants_json_response():
            return jsonify({"error": "Email Delivery Error", "message": str(exc)}), 502
        flash(str(exc), "danger")
        if build_id:
            return redirect(url_for("main.builds_page"))
        return redirect(
            url_for("main.index", session_id=session_id)
            if session_id
            else url_for("main.index")
        )

    if _wants_json_response():
        return jsonify(result), 200

    flash(f"Build summary prepared for {result['recipient']} ({result['mode']} mode).", "success")
    if build_id:
        return redirect(url_for("main.builds_page"))
    return redirect(
        url_for("main.index", session_id=session_id)
        if session_id
        else url_for("main.index")
    )


@main_bp.get("/builds")
def builds_page():
    """Render all saved PC builds."""
    builds = SavedBuild.query.order_by(
        SavedBuild.created_at.desc(),
        SavedBuild.id.desc(),
    ).all()
    preferences = _get_preferences()
    return render_template(
        "builds.html",
        ai_mode=get_ai_mode(),
        builds=[build.to_dict(include_parts=True) for build in builds],
        delete_form=DeleteBuildForm(),
        email_build_form=EmailBuildForm(),
        preferences=preferences,
        preferences_form=PreferencesForm(
            currency=preferences["currency"],
            target_budget=preferences["target_budget"],
        ),
        saved_builds_count=len(builds),
    )


@main_bp.post("/builds/<int:build_id>/delete")
def delete_saved_build(build_id: int):
    """Delete a saved build from /builds using a CSRF-protected form."""
    form = DeleteBuildForm()
    if not form.validate_on_submit():
        flash("Invalid delete request.", "danger")
        return redirect(url_for("main.builds_page"))

    build = db.session.get(SavedBuild, build_id)
    if build is None:
        flash("Saved build not found.", "warning")
        return redirect(url_for("main.builds_page"))

    name = build.name
    db.session.delete(build)
    db.session.commit()
    flash(f"Deleted build '{name}'.", "success")
    return redirect(url_for("main.builds_page"))


@main_bp.get("/health")
def health():
    """Return application health status as JSON."""
    return jsonify(build_health_payload()), 200
