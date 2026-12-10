import json
from pathlib import Path

import pytest

from tests.conftest import GOOD, run_lead, submit, wait_done


def test_health_shape_and_no_secret(make_client):
    client = make_client(llm_api_key="AQ.SECRETKEY1234567890")
    body = client.get("/api/health")
    assert body.status_code == 200
    data = body.json()
    for key in ("status", "ready", "version", "provider", "mode", "storage", "extra", "templates", "budget", "uptime_s"):
        assert key in data
    assert data["mode"] == "mock" and data["storage"] == "ok"
    assert "SECRETKEY" not in body.text


def test_health_does_not_call_model(client):
    for _ in range(3):
        client.get("/api/health")
    from app.providers import mock
    assert mock._calls == 0


def test_ready_endpoint(client):
    response = client.get("/api/ready")
    assert response.status_code == 200 and response.json() == {"ready": True}


def test_ready_reports_unavailable_storage(client, monkeypatch):
    monkeypatch.setattr(type(client.app.state.container.storage), "ping", lambda self: False)
    assert client.get("/api/ready").status_code == 503
    assert client.get("/api/health").json()["ready"] is False


def test_ui_config(client):
    data = client.get("/api/ui-config").json()
    assert data["text_max"] == 1500 and "telegram" in data["channels"] and data["auth_required"] is False


def test_create_and_poll_result_shape(client):
    lead = run_lead(client)
    assert lead["status"] == "awaiting_confirmation"
    result = lead["result"]
    for key in ("extraction", "candidates", "pricing", "next_step", "questions", "reply", "signals"):
        assert key in result
    assert result["signals"]["extract_provider_kind"] == "mock"
    assert result["signals"]["search_mode"] in ("lexical", "embeddings")
    assert result["pricing"]["discount_percent"] == 5
    assert isinstance(result["reply"]["variants"], list)


@pytest.mark.parametrize("payload,field", [
    ({"text": ""}, "text"),
    ({"text": "   "}, "text"),
    ({"text": "x" * 1501}, "text"),
    ({"text": "двері", "channel": "fax"}, "channel"),
    ({"text": "двері", "extra": 1}, "extra"),
    ({}, "text"),
])
def test_422_with_field(client, payload, field):
    response = client.post("/api/leads", json=payload)
    assert response.status_code == 422
    body = response.json()["error"]
    assert body["kind"] == "validation" and body["request_id"]
    assert any(f["field"] == field for f in body["fields"])
    assert response.headers["X-Request-ID"] == body["request_id"]


def test_auth_required(make_client):
    client = make_client(demo_token="open-sesame")
    assert client.post("/api/leads", json={"text": GOOD}).status_code == 401
    assert client.post("/api/leads", json={"text": GOOD}, headers={"X-Demo-Token": "wrong"}).status_code == 401
    assert client.get("/api/leads").status_code == 401
    assert client.get("/api/health").status_code == 200
    assert client.get("/").status_code == 200
    ok = {"X-Demo-Token": "open-sesame"}
    assert run_lead(client, headers=ok)["status"] == "awaiting_confirmation"


def test_other_owner_cannot_touch_lead(make_client):
    client = make_client(demo_token="aaa")
    mine = {"X-Demo-Token": "aaa"}
    lead = run_lead(client, headers=mine)
    app = client.app
    app.state.container.settings.demo_token = type(app.state.container.settings.demo_token)("bbb")
    other = {"X-Demo-Token": "bbb"}
    lead_id = lead["id"]
    assert client.get(f"/api/leads/{lead_id}", headers=other).status_code == 404
    assert client.post(f"/api/leads/{lead_id}/confirm", headers=other).status_code == 404
    assert client.patch(f"/api/leads/{lead_id}", json={"edited_text": "Добрий день"}, headers=other).status_code == 404
    assert client.post(f"/api/leads/{lead_id}/cancel", headers=other).status_code == 404
    assert client.get("/api/leads", headers=other).json() == []


def test_idempotency_key(client):
    headers = {"Idempotency-Key": "k-1"}
    first = client.post("/api/leads", json={"text": GOOD}, headers=headers).json()
    second = client.post("/api/leads", json={"text": GOOD}, headers=headers).json()
    assert first["id"] == second["id"] and first["created"] and not second["created"]
    wait_done(client, first["id"])
    assert len(client.get("/api/leads").json()) == 1


def test_unknown_lead_404(client):
    response = client.get("/api/leads/doesnotexist")
    assert response.status_code == 404 and response.json()["error"]["kind"] == "not_found"


def test_confirm_flow_and_idempotent(client):
    lead = run_lead(client)
    first = client.post(f"/api/leads/{lead['id']}/confirm")
    again = client.post(f"/api/leads/{lead['id']}/confirm")
    assert first.status_code == 200 and again.status_code == 200
    assert first.json()["status"] == "confirmed"
    assert again.json()["result"]["reply"]["final_text"] == first.json()["result"]["reply"]["final_text"]
    assert client.patch(f"/api/leads/{lead['id']}", json={"edited_text": "Добрий день"}).status_code == 409


def test_confirm_not_ready_conflict(make_client):
    client = make_client(mock_delay_ms=400)
    lead_id = submit(client)
    response = client.post(f"/api/leads/{lead_id}/confirm")
    assert response.status_code == 409 and response.json()["error"]["kind"] == "conflict"
    client.post(f"/api/leads/{lead_id}/cancel")


def test_edit_validated_by_server(client):
    lead = run_lead(client)
    bad = client.patch(f"/api/leads/{lead['id']}", json={"edited_text": "Добрий день! Знижка 90% і ціна 100 грн."})
    assert bad.status_code == 422
    assert bad.json()["error"]["fields"][0]["field"] == "edited_text"
    good_text = lead["result"]["reply"]["model_text"] + " Дякуємо."
    ok = client.patch(f"/api/leads/{lead['id']}", json={"edited_text": good_text})
    assert ok.status_code == 200
    reply = ok.json()["result"]["reply"]
    assert reply["edited"] is True and reply["edited_text"] == good_text and reply["model_text"] != good_text
    confirmed = client.post(f"/api/leads/{lead['id']}/confirm").json()
    assert confirmed["result"]["reply"]["final_text"] == good_text


def test_regenerate_adds_variant_and_keeps_edit(client):
    lead = run_lead(client)
    good_text = lead["result"]["reply"]["model_text"] + " Дякуємо."
    client.patch(f"/api/leads/{lead['id']}", json={"edited_text": good_text})
    response = client.post(f"/api/leads/{lead['id']}/regenerate")
    assert response.status_code == 200
    reply = response.json()["result"]["reply"]
    assert len(reply["variants"]) == 2 and reply["edited_text"] == good_text


def test_cancel_running(make_client):
    client = make_client(mock_delay_ms=600)
    lead_id = submit(client)
    response = client.post(f"/api/leads/{lead_id}/cancel")
    assert response.status_code == 200
    data = wait_done(client, lead_id)
    assert data["status"] == "cancelled" and data["error"]["kind"] == "cancelled"
    assert client.post(f"/api/leads/{lead_id}/cancel").status_code == 200


def test_openapi_snapshot_matches(client):
    saved = json.loads(Path("docs/openapi.json").read_text(encoding="utf-8"))
    current = json.loads(json.dumps(client.app.openapi()))
    saved["info"].pop("version", None)
    current["info"].pop("version", None)
    assert saved == current


def test_index_page_served(client):
    response = client.get("/")
    assert response.status_code == 200 and "Door Desk" in response.text
