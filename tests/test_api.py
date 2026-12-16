from app import create_app
from app.extensions import db
from app.services import AdvisorError, HardwareAdvisorService


def _sample_parts() -> list[dict]:
    return [
        {"category": "CPU", "name": "Ryzen 5 7600", "price": 189.0, "specs": "AM5"},
        {"category": "Motherboard", "name": "MSI B650", "price": 159.0, "specs": "DDR5"},
        {"category": "RAM", "name": "32GB DDR5-6000", "price": 98.0, "specs": "CL30"},
        {"category": "Storage", "name": "1TB NVMe Gen4", "price": 74.0, "specs": "M.2"},
        {"category": "GPU", "name": "RTX 4070 Super", "price": 589.0, "specs": "12GB"},
        {"category": "Case", "name": "Montech Air 903", "price": 65.0, "specs": "ATX"},
        {"category": "PSU", "name": "Corsair RM750e 750W", "price": 99.0, "specs": "Gold"},
    ]


def test_session_crud_lifecycle(client):
    create_resp = client.post("/api/v1/sessions", json={})
    assert create_resp.status_code == 201
    default_session = create_resp.get_json()["session"]
    assert default_session["title"] == "New Hardware Chat"

    custom_resp = client.post("/api/v1/sessions", json={"title": "1440p Gaming Rig"})
    assert custom_resp.status_code == 201
    custom_session = custom_resp.get_json()["session"]
    assert custom_session["title"] == "1440p Gaming Rig"

    bad_resp = client.post("/api/v1/sessions", json={"title": "   "})
    assert bad_resp.status_code == 400

    list_resp = client.get("/api/v1/sessions")
    assert list_resp.status_code == 200
    assert len(list_resp.get_json()["sessions"]) == 2

    get_resp = client.get(f"/api/v1/sessions/{custom_session['id']}")
    assert get_resp.status_code == 200
    assert get_resp.get_json()["session"]["messages"] == []

    del_resp = client.delete(f"/api/v1/sessions/{default_session['id']}")
    assert del_resp.status_code == 200
    assert del_resp.get_json() == {"deleted": True, "id": default_session["id"]}

    missing_resp = client.get(f"/api/v1/sessions/{default_session['id']}")
    assert missing_resp.status_code == 404


def test_chat_turn_persists_messages_sources_and_build(client):
    session_id = client.post("/api/v1/sessions", json={}).get_json()["session"]["id"]

    turn1 = client.post(
        f"/api/v1/sessions/{session_id}/chat",
        json={
            "message": "Build a $1200 1440p gaming PC",
            "preferences": {"currency": "EUR"},
        },
    )
    assert turn1.status_code == 200
    data1 = turn1.get_json()
    assert data1["ai_mode"] == "mock"
    assert data1["build_updated"] is True
    assert data1["current_build"]["currency"] == "EUR"
    assert data1["grounding_sources"]
    assert data1["session"]["title"] == "Build a $1200 1440p gaming PC"
    first_total = data1["current_build"]["total_price"]

    turn2 = client.post(
        f"/api/v1/sessions/{session_id}/chat",
        json={"message": "Compare RTX 4070 Super vs RX 7800 XT"},
    )
    assert turn2.status_code == 200
    data2 = turn2.get_json()
    assert data2["build_updated"] is False
    assert data2["current_build"]["total_price"] == first_total

    turn3 = client.post(
        f"/api/v1/sessions/{session_id}/chat",
        json={"message": "Lower the budget by 15%"},
    )
    assert turn3.status_code == 200
    data3 = turn3.get_json()
    assert data3["build_updated"] is True
    assert data3["current_build"]["total_price"] < first_total

    history_resp = client.get(f"/api/v1/sessions/{session_id}/messages")
    assert history_resp.status_code == 200
    history_data = history_resp.get_json()
    assert len(history_data["messages"]) == 6
    assert history_data["current_build"]["total_price"] == data3["current_build"]["total_price"]


def test_chat_validation_errors(client):
    session_id = client.post("/api/v1/sessions", json={}).get_json()["session"]["id"]

    assert client.post(f"/api/v1/sessions/{session_id}/chat", json={}).status_code == 400
    assert (
        client.post(f"/api/v1/sessions/{session_id}/chat", json={"message": "   "}).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/v1/sessions/{session_id}/chat",
            json={"message": "x" * 4001},
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/v1/sessions/{session_id}/chat",
            json={"message": "Hi", "preferences": {"currency": "XYZ"}},
        ).status_code
        == 400
    )
    assert client.post("/api/v1/sessions/9999/chat", json={"message": "Hi"}).status_code == 404


def test_chat_upstream_error_does_not_persist_partial_messages(app, client):
    class FailingProvider:
        ai_mode = "live"
        model_name = "gemini-2.5-flash"

        def generate(self, **_kwargs):
            raise AdvisorError("Upstream timeout", status_code=502)

    session_id = client.post("/api/v1/sessions", json={}).get_json()["session"]["id"]
    app.extensions["advisor_service"] = HardwareAdvisorService(FailingProvider())

    resp = client.post(
        f"/api/v1/sessions/{session_id}/chat",
        json={"message": "Build a PC"},
    )
    assert resp.status_code == 502
    assert resp.get_json()["error"] == "Upstream AI Error"

    msgs = client.get(f"/api/v1/sessions/{session_id}/messages").get_json()["messages"]
    assert msgs == []


def test_chat_rate_limiting():
    limited_app = create_app("testing", config_overrides={"CHAT_RATE_LIMIT_PER_MINUTE": 2})
    with limited_app.app_context():
        db.create_all()
        test_client = limited_app.test_client()
        session_id = test_client.post("/api/v1/sessions", json={}).get_json()["session"]["id"]

        assert (
            test_client.post(
                f"/api/v1/sessions/{session_id}/chat",
                json={"message": "First"},
            ).status_code
            == 200
        )
        assert (
            test_client.post(
                f"/api/v1/sessions/{session_id}/chat",
                json={"message": "Second"},
            ).status_code
            == 200
        )
        third = test_client.post(
            f"/api/v1/sessions/{session_id}/chat",
            json={"message": "Third"},
        )
        assert third.status_code == 429
        assert third.get_json()["error"] == "Rate Limit Exceeded"

        db.session.remove()
        db.drop_all()


def test_saved_builds_lifecycle_and_session_snapshot(client):
    session_id = client.post("/api/v1/sessions", json={}).get_json()["session"]["id"]

    no_draft = client.post(
        "/api/v1/builds",
        json={"name": "Empty Draft", "session_id": session_id},
    )
    assert no_draft.status_code == 400

    client.post(
        f"/api/v1/sessions/{session_id}/chat",
        json={"message": "Build a $1300 gaming PC"},
    )

    from_session = client.post(
        "/api/v1/builds",
        json={"name": "Saved Gaming Rig", "session_id": session_id},
    )
    assert from_session.status_code == 201
    saved = from_session.get_json()["build"]
    assert saved["name"] == "Saved Gaming Rig"
    assert saved["session_id"] == session_id
    assert len(saved["parts"]) == 8

    explicit_resp = client.post(
        "/api/v1/builds",
        json={
            "name": "Manual Build",
            "currency": "USD",
            "estimated_wattage": 450,
            "parts": _sample_parts(),
        },
    )
    assert explicit_resp.status_code == 201
    explicit_build = explicit_resp.get_json()["build"]
    assert explicit_build["total_price"] == 1273.0
    assert explicit_build["compatibility_status"] == "compatible"

    client.delete(f"/api/v1/sessions/{session_id}")
    fetched_after_session_delete = client.get(f"/api/v1/builds/{saved['id']}")
    assert fetched_after_session_delete.status_code == 200
    assert fetched_after_session_delete.get_json()["build"]["session_id"] is None

    list_resp = client.get("/api/v1/builds")
    assert list_resp.status_code == 200
    assert len(list_resp.get_json()["builds"]) == 2

    del_resp = client.delete(f"/api/v1/builds/{explicit_build['id']}")
    assert del_resp.status_code == 200
    assert client.get(f"/api/v1/builds/{explicit_build['id']}").status_code == 404


def test_saved_build_validation_errors(client):
    assert client.post("/api/v1/builds", json={"parts": _sample_parts()}).status_code == 400
    assert (
        client.post("/api/v1/builds", json={"name": "Bad", "parts": []}).status_code == 400
    )
    assert (
        client.post(
            "/api/v1/builds",
            json={"name": "Missing Session", "session_id": 9999},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/v1/builds",
            json={
                "name": "Bad Price",
                "parts": [{"category": "CPU", "name": "Ryzen 5", "price": -10}],
            },
        ).status_code
        == 400
    )
