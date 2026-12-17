import re

from app import create_app
from app.extensions import db
from app.models import ChatSession, SavedBuild


def _extract_csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+type="hidden"\s+value="([^"]+)"', html)
    if not match:
        match = re.search(r'value="([^"]+)"[^>]*name="csrf_token"', html)
    assert match is not None, "CSRF token not found in HTML response"
    return match.group(1)


def test_index_renders_split_workspace_and_mock_banner(client):
    response = client.get("/")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "PC Hardware Advisor" in body
    assert "Offline Demo Mode" in body
    assert "Build a $1200 1440p gaming PC" in body
    assert "Live Recommended Build Panel" in body
    assert 'id="initial-state"' in body


def test_csrf_enforced_on_forms_and_exempt_on_api():
    csrf_app = create_app("testing", config_overrides={"WTF_CSRF_ENABLED": True})
    with csrf_app.app_context():
        db.create_all()
        test_client = csrf_app.test_client()

        missing_csrf = test_client.post(
            "/preferences",
            data={"currency": "EUR", "target_budget": "1500"},
        )
        assert missing_csrf.status_code == 400

        api_resp = test_client.post("/api/v1/sessions", json={"title": "Stateless API"})
        assert api_resp.status_code == 201

        page_html = test_client.get("/").get_data(as_text=True)
        token = _extract_csrf_token(page_html)

        valid_pref = test_client.post(
            "/preferences",
            data={"csrf_token": token, "currency": "EUR", "target_budget": "1500"},
            follow_redirects=True,
        )
        assert valid_pref.status_code == 200
        assert "Advisor preferences updated." in valid_pref.get_data(as_text=True)

        with test_client.session_transaction() as sess:
            assert sess["preferences"] == {"currency": "EUR", "target_budget": 1500}

        db.session.remove()
        db.drop_all()


def test_save_email_reopen_and_delete_build_flows(app, client):
    page = client.get("/")
    assert page.status_code == 200
    session_obj = ChatSession.query.first()
    assert session_obj is not None

    empty_save = client.post(
        "/builds/save",
        data={"name": "Nothing Yet", "session_id": str(session_obj.id)},
        headers={"X-Requested-With": "fetch"},
    )
    assert empty_save.status_code == 400

    chat_resp = client.post(
        f"/api/v1/sessions/{session_obj.id}/chat",
        json={"message": "Build a $1300 1440p gaming PC"},
    )
    assert chat_resp.status_code == 200

    save_resp = client.post(
        "/builds/save",
        data={"name": "Campus Gaming Rig", "session_id": str(session_obj.id)},
        headers={"X-Requested-With": "fetch"},
    )
    assert save_resp.status_code == 201
    saved_data = save_resp.get_json()["build"]
    assert saved_data["name"] == "Campus Gaming Rig"
    assert save_resp.get_json()["saved_builds_count"] == 1

    bad_email = client.post(
        "/builds/email",
        data={"recipient": "not-an-email", "session_id": str(session_obj.id)},
        headers={"X-Requested-With": "fetch"},
    )
    assert bad_email.status_code == 400

    email_resp = client.post(
        "/builds/email",
        data={"recipient": "tunay@university.edu", "build_id": str(saved_data["id"])},
        headers={"X-Requested-With": "fetch"},
    )
    assert email_resp.status_code == 200
    email_json = email_resp.get_json()
    assert email_json["mode"] == "console"
    assert "Campus Gaming Rig" in email_json["preview"]
    assert "Verified Total Price" in email_json["preview"]

    builds_page = client.get("/builds")
    assert builds_page.status_code == 200
    builds_html = builds_page.get_data(as_text=True)
    assert "Campus Gaming Rig" in builds_html
    assert "Reopen in Chat" in builds_html

    client.delete(f"/api/v1/sessions/{session_obj.id}")
    reopen_resp = client.get(f"/?build_id={saved_data['id']}", follow_redirects=True)
    assert reopen_resp.status_code == 200
    assert "Campus Gaming Rig" in reopen_resp.get_data(as_text=True)

    delete_resp = client.post(
        f"/builds/{saved_data['id']}/delete",
        data={},
        follow_redirects=True,
    )
    assert delete_resp.status_code == 200
    assert db.session.get(SavedBuild, saved_data["id"]) is None
    assert "No saved builds yet" in delete_resp.get_data(as_text=True)
