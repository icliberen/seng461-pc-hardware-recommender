import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import ForeignKey

from app.extensions import db


def _utcnow() -> datetime:
    """Return the current UTC timestamp."""
    return datetime.now(timezone.utc)


def _load_json(raw: str | None, default: Any) -> Any:
    """Deserialize a JSON column safely, returning default when empty or invalid."""
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


def _dump_json(value: Any) -> str | None:
    """Serialize a Python value to JSON text, or return None when unset."""
    if value is None:
        return None
    return json.dumps(value, allow_nan=False)


class ChatSession(db.Model):
    """Represents a hardware advisor conversation and its active build draft."""

    __tablename__ = "chat_sessions"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(160), nullable=False, default="New Hardware Chat")
    current_build_json = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
        onupdate=_utcnow,
    )

    messages = db.relationship(
        "ChatMessage",
        back_populates="session",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ChatMessage.timestamp.asc(), ChatMessage.id.asc()",
    )
    saved_builds = db.relationship("SavedBuild", back_populates="session")

    @property
    def current_build(self) -> dict[str, Any] | None:
        """Return the active build snapshot dictionary, or None."""
        parsed = _load_json(self.current_build_json, None)
        return parsed if isinstance(parsed, dict) else None

    @current_build.setter
    def current_build(self, value: dict[str, Any] | None) -> None:
        """Persist the active build snapshot dictionary as JSON."""
        self.current_build_json = _dump_json(value)

    def to_dict(self, include_messages: bool = False) -> dict[str, Any]:
        """Serialize session metadata and optionally its ordered messages."""
        payload: dict[str, Any] = {
            "id": self.id,
            "title": self.title,
            "current_build": self.current_build,
            "message_count": len(self.messages),
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
        if include_messages:
            payload["messages"] = [message.to_dict() for message in self.messages]
        return payload


class ChatMessage(db.Model):
    """Represents a single user or assistant turn in a chat session."""

    __tablename__ = "chat_messages"

    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(
        db.Integer,
        ForeignKey("chat_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role = db.Column(db.String(20), nullable=False)
    content = db.Column(db.Text, nullable=False)
    grounding_sources_json = db.Column(db.Text, nullable=True)
    timestamp = db.Column(db.DateTime(timezone=True), nullable=False, default=_utcnow)

    session = db.relationship("ChatSession", back_populates="messages")

    @property
    def grounding_sources(self) -> list[dict[str, Any]]:
        """Return attached Google Search grounding source dictionaries."""
        parsed = _load_json(self.grounding_sources_json, [])
        return parsed if isinstance(parsed, list) else []

    @grounding_sources.setter
    def grounding_sources(self, value: list[dict[str, Any]] | None) -> None:
        """Store grounding sources as JSON, or clear when empty."""
        self.grounding_sources_json = _dump_json(value) if value else None

    def to_dict(self) -> dict[str, Any]:
        """Serialize message content and grounding citations."""
        return {
            "id": self.id,
            "session_id": self.session_id,
            "role": self.role,
            "content": self.content,
            "grounding_sources": self.grounding_sources,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
        }


class SavedBuild(db.Model):
    """Represents a PC build explicitly saved by the user."""

    __tablename__ = "saved_builds"

    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(
        db.Integer,
        ForeignKey("chat_sessions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    name = db.Column(db.String(160), nullable=False)
    use_case = db.Column(db.String(120), nullable=True)
    currency = db.Column(db.String(10), nullable=False, default="USD")
    total_price = db.Column(db.Float, nullable=False, default=0.0)
    estimated_wattage = db.Column(db.Integer, nullable=False, default=0)
    compatibility_status = db.Column(db.String(32), nullable=False, default="unknown")
    compatibility_notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_utcnow)

    session = db.relationship("ChatSession", back_populates="saved_builds")
    parts = db.relationship(
        "BuildPart",
        back_populates="build",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="BuildPart.id.asc()",
    )

    def recalculate_total(self) -> float:
        """Recompute and store total_price from all child parts."""
        self.total_price = round(sum(float(part.price or 0.0) for part in self.parts), 2)
        return self.total_price

    def to_dict(self, include_parts: bool = True) -> dict[str, Any]:
        """Serialize saved build metadata and optionally its part list."""
        payload: dict[str, Any] = {
            "id": self.id,
            "session_id": self.session_id,
            "name": self.name,
            "use_case": self.use_case,
            "currency": self.currency,
            "total_price": round(self.total_price or 0.0, 2),
            "estimated_wattage": self.estimated_wattage,
            "compatibility_status": self.compatibility_status,
            "compatibility_notes": self.compatibility_notes,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
        if include_parts:
            payload["parts"] = [part.to_dict() for part in self.parts]
        return payload


class BuildPart(db.Model):
    """Represents an individual hardware component inside a SavedBuild."""

    __tablename__ = "build_parts"

    id = db.Column(db.Integer, primary_key=True)
    build_id = db.Column(
        db.Integer,
        ForeignKey("saved_builds.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    category = db.Column(db.String(40), nullable=False)
    name = db.Column(db.String(200), nullable=False)
    price = db.Column(db.Float, nullable=False, default=0.0)
    specs = db.Column(db.String(255), nullable=True)
    note = db.Column(db.Text, nullable=True)

    build = db.relationship("SavedBuild", back_populates="parts")

    def to_dict(self) -> dict[str, Any]:
        """Serialize part fields."""
        return {
            "id": self.id,
            "build_id": self.build_id,
            "category": self.category,
            "name": self.name,
            "price": round(self.price or 0.0, 2),
            "specs": self.specs,
            "note": self.note,
        }
