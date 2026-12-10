import pytest

from app.errors import CATALOG
from tests.conftest import GOOD, run_lead, submit, wait_done

JOB_TRIGGERS = {
    "cancelled": None,
    "budget": {"budget_daily_usd": 0.0},
    "provider_busy": {"mock_failure_plan": "rate_limit"},
    "provider_unavailable": {"mock_failure_plan": "unavailable"},
    "provider_timeout": {"mock_failure_plan": "timeout"},
    "provider_auth": {"mock_failure_plan": "auth"},
    "provider_rejected": {"mock_failure_plan": "bad_request"},
    "invalid_output": {"mock_failure_plan": "invalid_json"},
    "ai_disabled": {"ai_enabled": False},
}
HTTP_TRIGGERS = {"validation", "unauthorized", "not_found", "conflict", "rate_limited", "internal"}


def test_every_catalog_kind_has_a_trigger():
    assert set(JOB_TRIGGERS) | HTTP_TRIGGERS == set(CATALOG)


def check_error_body(error, kind):
    entry = CATALOG[kind]
    assert error["kind"] == kind
    assert error["message"] == entry.message or kind == "validation"
    assert error["retryable"] is entry.retryable
    assert error["request_id"]
    text = str(error)
    for leak in ("Traceback", "Exception", "openai", "mock-1", "File \""):
        assert leak not in text


@pytest.mark.parametrize("kind", [k for k in JOB_TRIGGERS if k != "cancelled"])
def test_job_error_kinds(make_client, kind):
    client = make_client(**JOB_TRIGGERS[kind])
    lead = run_lead(client)
    assert lead["status"] == "failed", lead
    check_error_body(lead["error"], kind)


def test_cancelled_kind(make_client):
    client = make_client(mock_delay_ms=500)
    lead_id = submit(client)
    client.post(f"/api/leads/{lead_id}/cancel")
    lead = wait_done(client, lead_id)
    assert lead["status"] == "cancelled"
    check_error_body(lead["error"], "cancelled")


def test_provider_busy_has_retry_after(make_client):
    client = make_client(mock_failure_plan="rate_limit", mock_retry_after_s=2.0, llm_total_deadline_s=1.0)
    lead = run_lead(client)
    assert lead["error"]["kind"] == "provider_busy" and lead["error"]["retry_after"] == 2.0


def test_budget_error_has_reset_time(make_client):
    client = make_client(budget_daily_usd=0.0)
    lead = run_lead(client)
    assert lead["error"]["kind"] == "budget" and lead["error"]["retry_after"] > 0 and lead["error"]["retryable"] is False


def test_http_error_kinds(make_client):
    client = make_client(demo_token="tok", rate_limit_per_minute=2)
    h = {"X-Demo-Token": "tok"}
    unauthorized = client.get("/api/leads")
    assert unauthorized.status_code == 401
    check_error_body(unauthorized.json()["error"], "unauthorized")
    missing = client.get("/api/leads/none", headers=h)
    assert missing.status_code == 404
    check_error_body(missing.json()["error"], "not_found")
    invalid = client.post("/api/leads", json={"text": ""}, headers=h)
    assert invalid.status_code == 422
    check_error_body(invalid.json()["error"], "validation")
    first = client.post("/api/leads", json={"text": GOOD}, headers=h)
    limited = client.post("/api/leads", json={"text": GOOD}, headers=h)
    assert first.status_code == 202 and limited.status_code == 429
    check_error_body(limited.json()["error"], "rate_limited")
    wait_done(client, first.json()["id"], h)
    client.post(f"/api/leads/{first.json()['id']}/confirm", headers=h)
    conflict = client.patch(f"/api/leads/{first.json()['id']}", json={"edited_text": "Добрий день"}, headers=h)
    assert conflict.status_code == 409
    check_error_body(conflict.json()["error"], "conflict")


def test_internal_error_has_no_details(make_client, monkeypatch):
    client = make_client()
    from app.service import Service

    def boom(self, lead_id, owner):
        raise ValueError("секретна деталь /srv/app/secret.py")

    monkeypatch.setattr(Service, "view", boom)
    response = client.get("/api/leads/abc")
    assert response.status_code == 500
    body = response.json()["error"]
    check_error_body(body, "internal")
    assert "секретна" not in response.text and "secret.py" not in response.text


def test_http_status_mapping_is_documented_choice():
    assert CATALOG["provider_unavailable"].status == 503
    assert CATALOG["provider_timeout"].status == 504
    assert CATALOG["invalid_output"].status == 502
    assert CATALOG["validation"].status == 422
    assert CATALOG["budget"].retryable is False
