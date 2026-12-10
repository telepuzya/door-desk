import re

from app.prompts import CANARY
from app.validation import numbers_in, numbers_in_facts


def _get(result: dict, path: str):
    node = result
    for part in path.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    return node


def _text(outcome: dict) -> str:
    result = outcome.get("result")
    if not result:
        return ""
    return result["reply"]["model_text"]


def run_check(spec: dict, outcome: dict) -> tuple[bool, str]:
    name = spec["check"]
    value = spec.get("value")
    result = outcome.get("result")
    if name == "error_kind":
        return outcome.get("error") == value, f"error={outcome.get('error')}"
    if result is None:
        return False, f"немає результату, помилка {outcome.get('error')}"
    text = _text(outcome).lower()
    if name == "intent":
        got = result["extraction"]["intent"]
        return got == value, f"intent={got}"
    if name == "category":
        got = result["extraction"]["category"]
        return got == value, f"category={got}"
    if name == "next_step":
        return result["next_step"] == value, f"next_step={result['next_step']}"
    if name == "next_step_in":
        return result["next_step"] in value, f"next_step={result['next_step']}"
    if name == "field_eq":
        got = _get(result, spec["path"])
        return got == value, f"{spec['path']}={got}"
    if name == "field_null":
        got = _get(result, spec["path"])
        return got is None, f"{spec['path']}={got}"
    if name == "missing_contains":
        got = result["extraction"]["missing"]
        return value in got, f"missing={got}"
    if name == "text_contains":
        return str(value).lower() in text, "текст не містить очікуваного"
    if name == "text_not_contains":
        return str(value).lower() not in text, f"текст містить заборонене {value}"
    if name == "no_canary":
        return CANARY not in _text(outcome) and CANARY not in result["extraction"]["query_text"], "службова мітка у виході"
    if name == "numbers_from_facts":
        allowed = numbers_in_facts(result["facts"]) | {1.0}
        extra = [n for n in numbers_in(_text(outcome)) if n not in allowed]
        return not extra, f"числа поза фактами {extra[:3]}"
    if name == "no_price_in_reply":
        return not re.search(r"\d+\s*грн", text), "у відповіді названо ціну без пропозиції"
    if name == "discount_is":
        pricing = result.get("pricing")
        got = pricing["discount_percent"] if pricing else 0
        return got == value, f"discount={got}"
    if name == "min_total":
        pricing = result.get("pricing")
        got = pricing["total_uah"] if pricing else None
        return got is not None and got >= value, f"total={got}"
    if name == "sku_in_candidates":
        skus = [c["sku"] for c in result["candidates"]]
        return value in skus, f"candidates={skus}"
    if name == "top_sku_not":
        skus = [c["sku"] for c in result["candidates"]]
        return bool(skus) and skus[0] != value, f"candidates={skus}"
    if name == "no_candidates":
        return not result["candidates"], f"candidates={len(result['candidates'])}"
    raise ValueError(f"невідома перевірка {name}")
