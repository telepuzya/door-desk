import argparse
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


def stream(cases: list[dict], repeats: int, seed: int) -> list[dict]:
    import random
    rng = random.Random(seed)
    items = [c for c in cases for _ in range(repeats)]
    rng.shuffle(items)
    return items


def run(cache_enabled: bool, items: list[dict]) -> dict:
    mock.reset_counter()
    settings = load_settings(cache_enabled=cache_enabled, rate_limit_per_minute=0, log_stdout=False, log_file="",
                             db_path=str(ROOT / "state" / "replay.db"))
    container = Container(settings)
    started = time.time()
    calls = hits = errors = 0
    for case in items:
        ctx = CallContext.new("replay", settings.llm_total_deadline_s)
        try:
            container.pipeline.run(LeadIn(**case["input"]), ctx, lambda s: None)
        except AppError:
            errors += 1
        calls += ctx.calls
    if container.gateway.cache is not None:
        hits = container.gateway.cache.hits
    cost = container.budget.spent()
    container.shutdown()
    return {"cache": cache_enabled, "requests": len(items), "provider_calls": calls, "cache_hits": hits,
            "errors": errors, "seconds": round(time.time() - started, 2), "cost_usd": round(cost, 6)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out", default="")
    args = parser.parse_args()
    cases = json.loads((ROOT / "eval" / "cases.json").read_text(encoding="utf-8"))
    items = stream(cases, args.repeats, args.seed)
    for name in ("replay.db",):
        path = ROOT / "state" / name
        if path.exists():
            path.unlink()
    without = run(False, items)
    path = ROOT / "state" / "replay.db"
    if path.exists():
        path.unlink()
    with_cache = run(True, items)
    print("без кешу", without)
    print("з кешем ", with_cache)
    saved = without["provider_calls"] - with_cache["provider_calls"]
    print(f"кеш заощадив {saved} з {without['provider_calls']} звертань ({saved * 100 // max(1, without['provider_calls'])}%)")
    if args.out:
        Path(args.out).write_text(json.dumps({"without_cache": without, "with_cache": with_cache}, ensure_ascii=False, indent=1),
                                  encoding="utf-8")


if __name__ == "__main__":
    main()
