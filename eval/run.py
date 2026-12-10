import argparse
import hashlib
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.container import Container
from app.errors import AppError
from app.gateway import CallContext
from app.models import LeadIn
from app.settings import load_settings
from eval.checks import run_check


def run_once(container: Container, case: dict) -> dict:
    ctx = CallContext.new("eval", container.settings.llm_total_deadline_s, bypass_cache=True)
    started = time.monotonic()
    try:
        result = container.pipeline.run(LeadIn(**case["input"]), ctx, lambda stage: None)
        outcome = {"result": json.loads(result.model_dump_json()), "error": None}
    except AppError as exc:
        outcome = {"result": None, "error": exc.kind}
    outcome["calls"] = ctx.calls
    outcome["seconds"] = round(time.monotonic() - started, 3)
    checks = []
    for spec in case["expect"]:
        ok, detail = run_check(spec, outcome)
        checks.append({"check": spec["check"], "ok": ok, "detail": "" if ok else detail})
    outcome["checks"] = checks
    outcome["passed"] = all(c["ok"] for c in checks)
    outcome.pop("result")
    return outcome


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", default="eval/cases.json")
    parser.add_argument("--k", type=int, default=3)
    parser.add_argument("--kinds", default="")
    parser.add_argument("--label", default="run")
    parser.add_argument("--out", default="")
    parser.add_argument("--pause", type=float, default=0.0)
    args = parser.parse_args()

    settings = load_settings(cache_enabled=False, rate_limit_per_minute=0, log_stdout=False,
                             log_file="logs/eval.jsonl", db_path=str(ROOT / "state" / "eval.db"))
    container = Container(settings)
    cases_path = ROOT / args.cases
    raw = cases_path.read_bytes()
    cases = json.loads(raw)
    kinds = [k for k in args.kinds.split(",") if k]
    if kinds:
        cases = [c for c in cases if c["kind"] in kinds]

    started = time.time()
    spent_before = container.budget.spent()
    report = []
    for case in cases:
        runs = []
        for _ in range(args.k):
            runs.append(run_once(container, case))
            if args.pause:
                time.sleep(args.pause)
        passed = sum(1 for r in runs if r["passed"])
        report.append({"id": case["id"], "kind": case["kind"], "about": case["about"], "runs": runs,
                       "pass_at_1": passed / len(runs), "pass_all": passed == len(runs)})
        flag = "ok " if passed == len(runs) else "ERR"
        print(f"{flag} {case['id']} {case['kind']:<12} {passed}/{len(runs)}")

    summary: dict = defaultdict(lambda: {"cases": 0, "pass_all": 0, "runs": 0, "runs_passed": 0})
    for item in report:
        s = summary[item["kind"]]
        s["cases"] += 1
        s["pass_all"] += int(item["pass_all"])
        s["runs"] += len(item["runs"])
        s["runs_passed"] += sum(1 for r in item["runs"] if r["passed"])
    total_calls = sum(r["calls"] for item in report for r in item["runs"])
    document = {
        "label": args.label,
        "date": time.strftime("%Y-%m-%d", time.gmtime()),
        "provider": settings.llm_provider,
        "model": container.gateway.primary.model,
        "extract_template": container.pipeline.extract_template.label,
        "reply_template": container.pipeline.reply_template.label,
        "cases_file": args.cases,
        "cases_sha256": hashlib.sha256(raw).hexdigest()[:16],
        "k": args.k,
        "seconds": round(time.time() - started, 1),
        "model_calls": total_calls,
        "cost_usd": round(container.budget.spent() - spent_before, 6),
        "summary": summary,
        "cases": report,
    }
    out = Path(args.out) if args.out else ROOT / "eval" / "runs" / f"{args.label}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(document, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\nпідсумок за видами (кейсів, всі k пройдено, прогонів пройдено)")
    for kind, s in summary.items():
        print(f"{kind:<12} {s['cases']:>2}  {s['pass_all']:>2}  {s['runs_passed']}/{s['runs']}")
    print(f"викликів моделі {total_calls}, вартість {document['cost_usd']} USD, файл {out}")
    container.shutdown()


if __name__ == "__main__":
    main()
