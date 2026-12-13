from datetime import datetime, timedelta, timezone

from sqlalchemy import inspect

from app import create_app
from app.extensions import db
from app.models import BuildPart, ChatMessage, ChatSession, SavedBuild


def test_chat_session_current_build_round_trip(app):
    sample_build = {
        "build_name": "1440p Gaming Rig",
        "currency": "USD",
        "total_price": 1249.99,
        "parts": [{"category": "GPU", "name": "RTX 4070 Super", "price": 599.99}],
    }
    session = ChatSession(title="1440p Build")
    session.current_build = sample_build
    db.session.add(session)
    db.session.commit()

    fetched = db.session.get(ChatSession, session.id)
    assert fetched is not None
    assert fetched.title == "1440p Build"
    assert fetched.current_build == sample_build
    payload = fetched.to_dict(include_messages=True)
    assert payload["current_build"] == sample_build
    assert payload["message_count"] == 0
    assert payload["messages"] == []


def test_chat_message_ordering_and_grounding_sources(app):
    session = ChatSession(title="AM5 Inquiry")
    db.session.add(session)
    db.session.flush()

    t0 = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    msg_user = ChatMessage(
        session_id=session.id,
        role="user",
        content="Best AM5 board?",
        timestamp=t0,
    )
    msg_assistant = ChatMessage(
        session_id=session.id,
        role="assistant",
        content="Consider B650 Tomahawk.",
        timestamp=t0 + timedelta(seconds=5),
    )
    msg_assistant.grounding_sources = [
        {"title": "MSI B650 Specs", "url": "https://example.com/b650"}
    ]
    db.session.add_all([msg_assistant, msg_user])
    db.session.commit()

    db.session.refresh(session)
    assert [m.role for m in session.messages] == ["user", "assistant"]
    assert session.messages[0].grounding_sources == []
    assert session.messages[1].grounding_sources == [
        {"title": "MSI B650 Specs", "url": "https://example.com/b650"}
    ]
    serialized = session.to_dict(include_messages=True)
    assert serialized["message_count"] == 2
    assert len(serialized["messages"]) == 2


def test_saved_build_and_parts_recalculate_total(app):
    build = SavedBuild(
        name="Creator Workstation",
        use_case="4K Video Editing",
        currency="USD",
        estimated_wattage=520,
        compatibility_status="compatible",
        compatibility_notes="PSU has comfortable headroom.",
    )
    build.parts = [
        BuildPart(category="CPU", name="Ryzen 9 7900X", price=389.50, specs="12C/24T"),
        BuildPart(category="GPU", name="RTX 4070 Ti Super", price=799.99, note="16GB VRAM"),
    ]
    build.recalculate_total()
    db.session.add(build)
    db.session.commit()

    fetched = db.session.get(SavedBuild, build.id)
    assert fetched is not None
    assert fetched.total_price == 1189.49
    data = fetched.to_dict(include_parts=True)
    assert len(data["parts"]) == 2
    assert data["parts"][0]["category"] == "CPU"
    assert data["parts"][1]["price"] == 799.99


def test_deleting_session_cascades_messages_and_preserves_saved_build(app):
    session = ChatSession(title="Ephemeral Chat")
    db.session.add(session)
    db.session.flush()

    msg = ChatMessage(session_id=session.id, role="user", content="Build a PC")
    saved = SavedBuild(session_id=session.id, name="Preserved Rig", total_price=999.0)
    db.session.add_all([msg, saved])
    db.session.commit()

    msg_id = msg.id
    saved_id = saved.id

    db.session.delete(session)
    db.session.commit()

    assert db.session.get(ChatMessage, msg_id) is None
    preserved = db.session.get(SavedBuild, saved_id)
    assert preserved is not None
    assert preserved.session_id is None


def test_deleting_saved_build_cascades_parts(app):
    build = SavedBuild(name="Temp Rig")
    build.parts = [
        BuildPart(category="RAM", name="32GB DDR5-6000", price=105.0),
        BuildPart(category="Storage", name="2TB NVMe Gen4", price=129.0),
    ]
    db.session.add(build)
    db.session.commit()

    part_ids = [part.id for part in build.parts]
    assert len(part_ids) == 2

    db.session.delete(build)
    db.session.commit()

    for part_id in part_ids:
        assert db.session.get(BuildPart, part_id) is None


def test_init_db_cli_command_creates_all_tables(tmp_path):
    db_file = tmp_path / "cli_test.db"
    cli_app = create_app(
        "testing",
        config_overrides={"SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}"},
    )
    runner = cli_app.test_cli_runner()
    result = runner.invoke(args=["init-db"])

    assert result.exit_code == 0
    assert "Initialized the database." in result.output

    with cli_app.app_context():
        tables = set(inspect(db.engine).get_table_names())
        db.engine.dispose()

    assert tables == {"chat_sessions", "chat_messages", "saved_builds", "build_parts"}
