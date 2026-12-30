import dataclasses

import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import Settings
from app.main import create_app


@pytest.fixture
def demo(tmp_path):
    return Settings(app_env="demo", app_password="", app_secret="s", whatsapp_app_secret="w", extractor="recorded",
                    db_path=str(tmp_path / "t.db"), outbox=str(tmp_path / "outbox"), media=str(tmp_path / "media"))


def open_app(settings):
    return TestClient(create_app(settings, start_worker=False), base_url="https://demo")


def waiting(client):
    return client.get("/api/drafts").json()["processing"]


def test_demo_opens_with_a_name_and_ten_messages(demo):
    client = open_app(demo)
    assert client.get("/mode").json() == {"demo": True}
    assert client.get("/api/drafts").status_code == 401
    assert client.post("/api/login", json={"name": "בודק"}).status_code == 200
    assert waiting(client) == 10


def test_password_is_still_required_everywhere_else(demo):
    client = open_app(dataclasses.replace(demo, app_env="production", app_password="pw"))
    assert client.post("/api/login", json={"name": "בודק"}).status_code == 401
    assert client.post("/api/login", json={"name": "בודק", "password": "pw"}).status_code == 200
    assert client.post("/api/demo/reset").status_code == 404
    assert client.post("/api/demo/messages").status_code == 404


def test_reset_and_idle_reset(demo, monkeypatch):
    client = open_app(demo)
    client.post("/api/login", json={"name": "ראשון"})
    client.post("/api/demo/messages?count=10")
    assert waiting(client) == 20
    client.post("/api/login", json={"name": "שני"})
    assert waiting(client) == 20  # מישהו עוד עובד: לא מוחקים לו
    client.post("/api/demo/reset")
    assert waiting(client) == 10 and client.get("/api/stats").json()["audit"] == []
    client.post("/api/demo/messages?count=10")
    monkeypatch.setattr(main, "DEMO_IDLE", -1)
    client.post("/api/login", json={"name": "שלישי"})
    assert waiting(client) == 10


def test_demo_takes_no_uploads_and_no_live_model(demo):
    client = open_app(demo)
    client.post("/api/login", json={"name": "בודק"})
    assert client.post("/api/demo/audio", content=b"x", headers={"content-type": "audio/ogg"}).status_code == 404
    for extractor in ("claude", "offline"):
        with pytest.raises(RuntimeError):
            create_app(dataclasses.replace(demo, extractor=extractor), start_worker=False)
