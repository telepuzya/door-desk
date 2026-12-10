from .catalog import Catalog, Item, discount_for
from .models import Candidate, Extraction, Pricing
from .replies import question_for

DOOR_CATEGORIES = ("interior_door", "entrance_door")


def pick_candidates(e: Extraction, hits: list[tuple[Item, float]], limit: int = 3) -> list[Candidate]:
    if e.category not in ("interior_door", "entrance_door", "fittings"):
        return []
    pool = [(item, score) for item, score in hits if item.category == e.category]
    if e.width_mm is not None and e.category in DOOR_CATEGORIES:
        pool = [(item, score) for item, score in pool if e.width_mm in item.available_widths()]

    def key(pair):
        item, score = pair
        stock = item.stock_for(e.width_mm)
        in_stock = stock is not None and stock > 0
        over_budget = e.budget_uah is not None and item.price_uah > e.budget_uah * 1.2
        return (not in_stock, over_budget, -score)

    pool.sort(key=key)
    return [Candidate(sku=i.sku, name=i.name, category=i.category, price_uah=i.price_uah,
                      sizes_in_stock=i.sizes_in_stock(), stock_for_width=i.stock_for(e.width_mm),
                      score=round(score, 3)) for i, score in pool[:limit]]


def price(e: Extraction, item: Item) -> Pricing:
    quantity = e.quantity or 1
    discount = discount_for(quantity)
    total = round(item.price_uah * quantity * (100 - discount) / 100)
    stock = item.stock_for(e.width_mm)
    if stock is None:
        status = "unknown_size"
    elif stock >= quantity:
        status = "in_stock"
    elif stock > 0:
        status = "partial"
    else:
        status = "out_of_stock"
    return Pricing(sku=item.sku, name=item.name, unit_price_uah=item.price_uah, quantity=quantity,
                   discount_percent=discount, total_uah=total, width_mm=e.width_mm, stock_status=status)


def decide_next_step(e: Extraction, candidates: list[Candidate]) -> str:
    if e.intent == "complaint":
        return "handoff"
    if e.category in ("other", "unknown") and e.intent == "delivery":
        return "handoff"
    if e.category == "other":
        return "out_of_scope"
    if e.enough_data and candidates:
        return "offer"
    return "ask_missing"


def question_codes(e: Extraction, candidates: list[Candidate], step: str) -> list[str]:
    codes: list[str] = []
    if step == "ask_missing":
        if e.category in ("unknown",):
            codes.append("category")
        elif e.category in DOOR_CATEGORIES and e.width_mm is None:
            codes.append("size")
        elif e.category in DOOR_CATEGORIES and not candidates:
            codes.append("size_unavailable")
    for code in e.missing:
        if code in ("opening", "city") and code not in codes and step in ("ask_missing", "offer"):
            if code == "opening" and e.category != "interior_door":
                continue
            codes.append(code)
    if step == "ask_missing" and not codes:
        codes.append("category" if e.category == "unknown" else "size")
    return codes[:2]


def build_facts(e: Extraction, candidates: list[Candidate], catalog: Catalog) -> tuple[dict, Pricing | None, str, list[str]]:
    step = decide_next_step(e, candidates)
    pricing = None
    product = None
    if step == "offer":
        item = catalog.get(candidates[0].sku)
        pricing = price(e, item)
        product = {"sku": item.sku, "name": item.name, "price_uah": item.price_uah}
    codes = question_codes(e, candidates, step)
    questions = [question_for(c) for c in codes]
    facts = {
        "next_step": step,
        "intent": e.intent,
        "product": product,
        "pricing": pricing.model_dump() if pricing else None,
        "questions": questions,
        "candidates": [{"sku": c.sku, "name": c.name} for c in candidates],
    }
    return facts, pricing, step, questions
