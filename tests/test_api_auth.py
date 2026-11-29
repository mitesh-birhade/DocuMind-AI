import pytest
from fastapi.testclient import TestClient
import pymupdf as fitz

from backend.documind import database, main


@pytest.fixture
def api_client(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DATA_DIR", tmp_path)
    monkeypatch.setattr(database, "DATABASE_PATH", tmp_path / "test.sqlite3")
    with TestClient(main.app) as client:
        yield client


def register_and_login(client, email):
    registered = client.post(
        "/auth/register",
        json={"email": email, "password": "valid-password-123"},
    )
    assert registered.status_code == 201
    response = client.post(
        "/auth/login",
        json={"email": email, "password": "valid-password-123"},
    )
    assert response.status_code == 200
    return response.json()["access_token"]


def test_registration_login_and_authentication(api_client):
    token = register_and_login(api_client, "reader@example.com")

    profile = api_client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert profile.status_code == 200
    assert profile.json()["email"] == "reader@example.com"
    assert api_client.get("/auth/me").status_code == 401


def test_accounts_cannot_read_each_others_chat_history(api_client, monkeypatch):
    monkeypatch.setattr(main, "search_documents", lambda user_id, question: [])
    first_token = register_and_login(api_client, "first@example.com")
    second_token = register_and_login(api_client, "second@example.com")

    response = api_client.post(
        "/chat",
        headers={"Authorization": f"Bearer {first_token}"},
        json={"question": "What does my document say?"},
    )
    conversation_id = response.json()["conversation_id"]
    first_history = api_client.get(
        f"/chat/{conversation_id}",
        headers={"Authorization": f"Bearer {first_token}"},
    )
    second_history = api_client.get(
        f"/chat/{conversation_id}",
        headers={"Authorization": f"Bearer {second_token}"},
    )

    assert first_history.status_code == 200
    assert len(first_history.json()) == 2
    assert second_history.status_code == 200
    assert second_history.json() == []


def test_document_upload_and_delete_are_limited_to_owner(
    api_client, tmp_path, monkeypatch
):
    monkeypatch.setattr(main, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(main, "index_document", lambda *args: None)
    monkeypatch.setattr(main, "delete_document_chunks", lambda *args: None)
    first_token = register_and_login(api_client, "owner@example.com")
    second_token = register_and_login(api_client, "other@example.com")
    pdf = fitz.open()
    pdf.new_page().insert_text((72, 72), "A private document passage.")
    content = pdf.tobytes()
    pdf.close()

    upload = api_client.post(
        "/documents",
        headers={"Authorization": f"Bearer {first_token}"},
        files={"file": ("private.pdf", content, "application/pdf")},
    )
    document = upload.json()

    assert upload.status_code == 201
    assert len(
        api_client.get(
            "/documents", headers={"Authorization": f"Bearer {first_token}"}
        ).json()
    ) == 1
    assert api_client.get(
        "/documents", headers={"Authorization": f"Bearer {second_token}"}
    ).json() == []
    assert api_client.delete(
        f"/documents/{document['id']}",
        headers={"Authorization": f"Bearer {second_token}"},
    ).status_code == 404
    stored_file = next(main.UPLOAD_DIR.rglob(f"{document['id']}.pdf"))
    assert stored_file.exists()
    assert api_client.delete(
        f"/documents/{document['id']}",
        headers={"Authorization": f"Bearer {first_token}"},
    ).status_code == 204
    assert not stored_file.exists()
