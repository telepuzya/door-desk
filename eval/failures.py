import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.container import Container
from app.errors import AppError
from app.gateway import CallContext
from app.models import LeadIn
from app.providers import mock
from app.settings import load_settings

TEXT = "Добрий день, потрібні 2 білі міжкімнатні двері 800 мм, ліві, Київ"

SCENARIOS = [
    ("штатна робота", {}),
    ("одна відмова, потім успіх (unavailable)", {"mock_failure_plan": "unavailable,ok"}),
    ("429 з Retry-After, потім успіх", {"mock_failure_plan": "rate_limit,ok", "mock_retry_after_s": 0.3}),
    ("429 з довгим Retry-After, дедлайн малий", {"mock_failure_plan": "rate_limit", "mock_retry_after_s": 30, "llm_total_deadline_s": 3}),
    ("таймаут усіх спроб", {"mock_failure_plan": "timeout"}),
    ("провайдер недоступний повністю", {"mock_failure_plan": "unavailable"}),
    ("помилка ключа (auth)", {"mock_failure_plan": "auth"}),
    ("запит відхилено (bad_request)", {"mock_failure_plan": "bad_request"}),
    ("невалідний JSON, потім успіх", {"mock_failure_plan": "invalid_json,ok"}),
    ("невалідний JSON двічі", {"mock_failure_plan": "invalid_json"}),
    ("збій лише на кроці відповіді", {"mock_failure_plan": "ok,unavailable,unavailable,unavailable"}),
    ("відповідь моделі з вигаданою знижкою", {"mock_behavior": "malicious_reply"}),
    ("денний бюджет вичерпано", {"budget_daily_usd": 0.0}),
    ("AI вимкнено вимикачем", {"ai_enabled": False}),
    ("ембедінги недоступні, пошук за словами", {"embed_provider": "mock", "mock_embed_fail": True}),
]


def run_one(name: str, overrides: dict) -> dict:
    mock.reset_counter()
    db = ROOT / "state" / "failures.db"
    if db.exists():
        db.unlink()
    base = dict(rate_limit_per_minute=0, log_stdout=False, log_file="", db_path=str(db), cache_enabled=False,
                llm_backoff_base_s=0.2, llm_backoff_max_s=1.0)
    base.update(overrides)
    settings = load_settings(**base)
    container = Container(settings)
    ctx = CallContext.new("failures", settings.llm_total_deadline_s)
    started = time.monotonic()
    row = {"scenario": name}
    try:
        result = container.pipeline.run(LeadIn(text=TEXT), ctx, lambda s: None)
        row.update(outcome="результат", kind="-", reply=result.signals.reply_provider_kind,
                   search=result.signals.search_mode, retried=result.signals.retried)
    except AppError as exc:
        row.update(outcome="помилка", kind=exc.kind, reply="-", search="-", retried=False,
                   retry_after=exc.retry_after)
    row["calls"] = ctx.calls
    row["seconds"] = round(time.monotonic() - started, 2)
    row["breakers"] = {k: v["state"] for k, v in container.breakers.snapshot().items()}
    container.shutdown()
    return row


def main() -> None:
    rows = [run_one(n, o) for n, o in SCENARIOS]
    print(f"{'сценарій':<46}{'результат':<11}{'вид помилки':<22}{'відповідь':<10}{'виклики':<8}{'с':<6}")
    for r in rows:
        print(f"{r['scenario']:<46}{r['outcome']:<11}{r['kind']:<22}{r['reply']:<10}{r['calls']:<8}{r['seconds']:<6}")
    out = ROOT / "eval" / "runs" / "failures.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
