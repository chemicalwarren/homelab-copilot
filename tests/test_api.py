"""Dashboard and JSON routes."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from homelab_copilot.app import create_app
from homelab_copilot.config import Settings
from homelab_copilot.monitor import Monitor


@pytest.fixture
def client(demo_monitor: Monitor) -> Iterator[TestClient]:
    app = create_app(monitor=demo_monitor)
    with TestClient(app) as test_client:
        yield test_client


def test_dashboard_history_and_explain(client: TestClient) -> None:
    page = client.get("/")
    assert page.status_code == 200
    assert "Homelab Copilot" in page.text
    assert "Node.js 22" in page.text
    assert "192.168.1.10" in page.text
    assert "phone" in page.text
    assert 'class="sparkline"' in page.text
    assert "Mock AI" in page.text
    history = client.get("/history")
    assert history.status_code == 200
    assert "homebridge_node_upgrade" in history.text
    missing = client.get("/nope")
    assert missing.status_code == 404

    snapshot = client.get("/api/snapshot")
    assert snapshot.status_code == 200
    assert snapshot.json()["snapshot"]["metrics"]["pihole.gravity_age_hours"] == 218.4
    alerts = client.get("/api/alerts").json()["alerts"]
    open_ids = [item["id"] for item in alerts if item["status"] == "open"]
    assert open_ids
    explained = client.post(f"/api/alerts/{open_ids[0]}/explain")
    assert explained.status_code == 200
    assert explained.json()["source"] == "mock"
    partial = client.post(f"/partials/alerts/{open_ids[0]}/explain")
    assert partial.status_code == 200
    assert "Likely causes" in partial.text or "likely" in partial.text.lower()
    cached = client.post(f"/api/alerts/{open_ids[0]}/explain")
    assert cached.json()["cached"] is True
    assert client.get(f"/api/alerts/{open_ids[0]}").status_code == 200
    assert client.get("/api/alerts/9999").status_code == 404
    assert client.post("/api/alerts/9999/explain").status_code == 404

    chat = client.post("/api/chat", json={"message": "why was node rolled back?"})
    assert "20.18.1" in chat.json()["reply"]
    bubble = client.post("/partials/chat", data={"message": "how is pi-hole gravity?"})
    assert bubble.status_code == 200
    assert "gravity" in bubble.text.lower()
    assert client.post("/api/chat", json={"message": ""}).status_code == 400
    assert client.post("/api/chat", json={"message": "x" * 501}).status_code == 400
    status = client.get("/partials/status")
    assert "Pi-hole" in status.text
    assert "Docker is not used" in status.text
    assert client.get("/healthz").json()["status"] == "ok"


def test_api_token(demo_settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOMELAB_AUTH_TOKEN", "local-token")
    app = create_app(demo_settings)
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        assert client.get("/api/snapshot").status_code == 401
        denied = client.get("/api/snapshot", headers={"Authorization": "Bearer wrong"})
        assert denied.status_code == 401
        allowed = client.get("/api/snapshot", headers={"Authorization": "Bearer local-token"})
        assert allowed.status_code == 200
        assert client.get("/healthz").status_code == 200


def test_bad_chat_json(demo_monitor: Monitor) -> None:
    app = create_app(monitor=demo_monitor)
    with TestClient(app) as client:
        response = client.post(
            "/api/chat", content=b"[]", headers={"content-type": "application/json"}
        )
    assert response.status_code == 400
