import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.catalog import Catalog
from app.container import Container
from app.gateway import CallContext
from app.settings import load_settings

QUERIES = [
    ("білі двері зі склом на кухню", ["DR-110"]),
    ("темно коричневі класичні двері", ["DR-103", "DR-108", "DR-105"]),
    ("світле дерево для спальні", ["DR-107", "DR-102"]),
    ("сучасні двері під бетон", ["DR-104"]),
    ("чорна матова ручка", ["FT-301"]),
    ("прихована петля", ["FT-303"]),
    ("двері з натурального дуба преміум", ["DR-109"]),
    ("утеплені вхідні двері для приватного будинку", ["EN-202"]),
    ("двері для квартири зі звукоізоляцією", ["EN-203"]),
    ("тихий магнітний замок", ["FT-304"]),
    ("двері лофт мінімалізм", ["DR-101", "DR-106"]),
    ("дверь с матовым стеклом и чёрной рамкой", ["DR-106"]),
    ("ручка хром", ["FT-302"]),
    ("вхідні двері з двома замками захист від злому", ["EN-201"]),
    ("щось тепле коричневе в класичному стилі", ["DR-105", "DR-103", "DR-108"]),
    ("щоб петлі не було видно коли двері закриті", ["FT-303"]),
    ("стеклянные двери в гостиную светлое дерево", ["DR-102"]),
    ("для дачі щоб було тепло і ніхто не зламав", ["EN-202", "EN-201"]),
]


def evaluate(container: Container, use_embeddings: bool) -> dict:
    ctx = CallContext.new("retrieval", 60)
    hit1 = hit3 = 0
    misses = []
    for query, expected in QUERIES:
        if use_embeddings and container.searcher.embedding is not None:
            hits = container.searcher.embedding.search(query, ctx)
        else:
            hits = container.searcher.lexical.search(query)
        top = [item.sku for item, _ in hits[:3]]
        hit1 += int(top[0] in expected)
        ok3 = any(sku in expected for sku in top)
        hit3 += int(ok3)
        if not ok3:
            misses.append({"query": query, "expected": expected, "got": top})
    n = len(QUERIES)
    return {"queries": n, "hit_at_1": round(hit1 / n, 3), "hit_at_3": round(hit3 / n, 3), "misses": misses}


def main() -> None:
    settings = load_settings(log_stdout=False, log_file="", db_path=str(ROOT / "state" / "retrieval.db"))
    container = Container(settings)
    report = {"lexical": evaluate(container, False)}
    if container.searcher.embedding is not None:
        report["embeddings"] = evaluate(container, True)
    print(json.dumps(report, ensure_ascii=False, indent=1))
    out = ROOT / "eval" / "runs" / "retrieval.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    container.shutdown()


if __name__ == "__main__":
    main()
