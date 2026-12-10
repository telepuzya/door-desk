import json
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path


def pct(values: list[float], q: int) -> float:
    if not values:
        return 0.0
    if len(values) < 20:
        return max(values) if q >= 95 else statistics.median(values)
    return statistics.quantiles(values, n=20)[q // 5 - 1]


def main() -> None:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "logs/app.jsonl")
    events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    calls = [e for e in events if e["event"] == "model_call"]
    by_stage: dict = defaultdict(list)
    for call in calls:
        if call.get("status") == "ok" and not call.get("cached"):
            by_stage[call.get("stage")].append(call.get("duration_ms", 0))
    print("тривалість успішних звертань, мс (кількість, p50, p95)")
    for stage, values in sorted(by_stage.items()):
        print(f"  {stage:<8} {len(values):>4}  {pct(values, 50):>8.0f}  {pct(values, 95):>8.0f}")
    errors = Counter(c.get("kind") for c in calls if c.get("status") == "error")
    print("збої звертань за видом:", dict(errors) or "немає")
    rescued = sum(1 for c in calls if c.get("status") == "ok" and (c.get("attempt") or 0) > 1)
    wasted = sum(1 for c in calls if c.get("status") == "error")
    print(f"врятовано повтором: {rescued}, невдалих спроб: {wasted}")
    cached = sum(1 for c in calls if c.get("cached"))
    print(f"влучань кешу: {cached} з {len(calls)} звертань")
    cost = sum(c.get("cost_usd") or 0 for c in calls)
    tokens_in = sum(c.get("tokens_in") or 0 for c in calls)
    tokens_out = sum(c.get("tokens_out") or 0 for c in calls)
    print(f"токени: вхід {tokens_in}, вихід {tokens_out}, вартість {cost:.4f} USD")
    failed = Counter(e.get("kind") for e in events if e["event"] == "lead_failed")
    done = sum(1 for e in events if e["event"] == "lead_done")
    print(f"заявок завершено: {done}, з помилкою за видом: {dict(failed) or 'немає'}")
    print("запобіжник:", Counter(e["event"] for e in events if e["event"].startswith("breaker")) or "не спрацьовував")
    print("валідація не пройшла:", sum(1 for e in events if e["event"] == "validation_failed"),
          "| запасний шаблон:", sum(1 for e in events if e["event"] == "reply_degraded"))


if __name__ == "__main__":
    main()
