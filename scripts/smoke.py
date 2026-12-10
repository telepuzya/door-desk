import os
import re
import sys
import time

import httpx


def fail(message: str) -> None:
    print(f"ПРОВАЛ: {message}")
    sys.exit(1)


def step(message: str) -> None:
    print(f"ok  {message}")


def main() -> None:
    if len(sys.argv) < 2:
        fail("вкажіть адресу: python scripts/smoke.py https://адреса")
    base = sys.argv[1].rstrip("/")
    token = os.environ.get("DEMO_TOKEN", "")
    headers = {"X-Demo-Token": token} if token else {}
    client = httpx.Client(base_url=base, timeout=90.0, follow_redirects=True)

    response = client.get("/api/health")
    if response.status_code != 200:
        fail(f"health відповів {response.status_code}")
    health = response.json()
    if not health.get("ready"):
        fail("застосунок не готовий")
    if re.search(r"AIza|AQ\.|sk-|ghp_", response.text):
        fail("у health схоже на ключ")
    step(f"health: готовий, режим {health['mode']}, модель {health['provider']['model']}")

    version = client.get("/api/version").json()
    step(f"версія {version['version']}, шаблони {version['extract_template']} і {version['reply_template']}")

    config = client.get("/api/ui-config").json()
    if config["auth_required"]:
        denied = client.post("/api/leads", json={"text": "двері"})
        if denied.status_code != 401:
            fail(f"без коду доступу очікувався 401, а не {denied.status_code}")
        step("без коду доступу маршрут моделі закритий")
        if not token:
            fail("потрібен DEMO_TOKEN у змінних середовища")

    bad = client.post("/api/leads", json={"text": ""}, headers=headers)
    body = bad.json().get("error", {})
    if bad.status_code != 422 or body.get("kind") != "validation" or not body.get("request_id"):
        fail("некоректний вхід має давати 422 у форматі контракту")
    step("некоректний вхід дає 422 у єдиному форматі")

    created = client.post("/api/leads", json={"text": "Добрий день, потрібні 2 білі міжкімнатні двері 800 мм, ліві, Київ"},
                          headers=headers)
    if created.status_code != 202:
        fail(f"створення заявки: {created.status_code} {created.text[:200]}")
    lead_id = created.json()["id"]
    started = time.time()
    lead = {}
    while time.time() - started < 120:
        lead = client.get(f"/api/leads/{lead_id}", headers=headers).json()
        if lead["status"] not in ("queued", "running"):
            break
        time.sleep(1)
    if lead.get("status") != "awaiting_confirmation":
        fail(f"заявка завершилась зі станом {lead.get('status')}, помилка {lead.get('error')}")
    result = lead["result"]
    if result["extraction"]["width_mm"] != 800 or not result["pricing"]:
        fail("результат не відповідає очікуваному")
    step(f"сценарій пройдено за {time.time() - started:.1f} с, походження {result['signals']['reply_provider_kind']}")

    page = client.get("/")
    if page.status_code != 200 or "Door Desk" not in page.text:
        fail("інтерфейс не відкривається")
    step("інтерфейс відкривається")
    print("димова перевірка пройдена")


if __name__ == "__main__":
    main()
