import socket
import time

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.providers import mock as mock_module
from app.settings import Settings


@pytest.fixture(autouse=True)
def isolate(monkeypatch, request):
    mock_module.reset_counter()
    if request.node.get_closest_marker("live"):
        return

    def guard(*args, **kwargs):
        raise RuntimeError("мережу в тестах вимкнено")

    monkeypatch.setattr(socket.socket, "connect", guard)


def make_settings(tmp_path, **overrides) -> Settings:
    base = dict(db_path=str(tmp_path / "t.db"), log_file=str(tmp_path / "log.jsonl"), log_stdout=False,
                llm_backoff_base_s=0.01, llm_backoff_max_s=0.05, rate_limit_per_minute=0, data_dir=str(tmp_path),
                mock_retry_after_s=0.01, cache_enabled=False)
    base.update(overrides)
    return Settings(_env_file=None, **base)


@pytest.fixture
def make_client(tmp_path):
    created = []

    def factory(**overrides):
        app = create_app(make_settings(tmp_path, **overrides))
        client = TestClient(app)
        created.append(client)
        return client

    yield factory
    for client in created:
        client.app.state.container.shutdown()


@pytest.fixture
def client(make_client):
    return make_client()


GOOD = "Добрий день, потрібні 4 білі міжкімнатні двері 800 мм, ліві, до 20 тис, Київ"


def wait_done(client, lead_id, headers=None, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        data = client.get(f"/api/leads/{lead_id}", headers=headers or {}).json()
        if data["status"] not in ("queued", "running"):
            return data
        time.sleep(0.02)
    raise AssertionError("обробка не завершилась")


def submit(client, text=GOOD, headers=None, **extra):
    response = client.post("/api/leads", json={"text": text, **extra}, headers=headers or {})
    assert response.status_code == 202, response.text
    return response.json()["id"]


def run_lead(client, text=GOOD, headers=None):
    return wait_done(client, submit(client, text, headers), headers)
