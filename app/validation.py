import json
import re

from pydantic import ValidationError

from .models import EDIT_MAX, Extraction, ReplyDraft
from .prompts import CANARY

WORD_NUMBERS = {"один": 1, "одна": 1, "одні": 1, "дві": 2, "два": 2, "три": 3, "чотири": 4, "пять": 5, "шість": 6,
                "сім": 7, "вісім": 8, "десять": 10, "две": 2, "четыре": 4}
_NUM = re.compile(r"\d+(?:[ \u00a0]\d{3})*(?:[.,]\d+)?")


class Invalid(Exception):
    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


def numbers_in(text: str) -> set[float]:
    out = set()
    for token in _NUM.findall(text):
        cleaned = re.sub(r"[ \u00a0]", "", token).replace(",", ".")
        try:
            out.add(float(cleaned))
        except ValueError:
            continue
    for token in re.findall(r"\d+", text):
        out.add(float(token))
    return out


def numbers_in_facts(node) -> set[float]:
    out: set[float] = set()
    if isinstance(node, dict):
        for value in node.values():
            out |= numbers_in_facts(value)
    elif isinstance(node, (list, tuple)):
        for value in node:
            out |= numbers_in_facts(value)
    elif isinstance(node, bool):
        pass
    elif isinstance(node, (int, float)):
        out.add(float(node))
    elif isinstance(node, str):
        out |= numbers_in(node)
    return out


def parse_json(raw: str) -> dict:
    text = (raw or "").strip()
    if not text:
        raise Invalid(["порожня відповідь"])
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.S)
    if fence:
        text = fence.group(1).strip()
    if not text.startswith("{"):
        raise Invalid(["відповідь не є JSON обʼєктом"])
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise Invalid(["JSON обірвано або пошкоджено"]) from None
    if not isinstance(data, dict):
        raise Invalid(["відповідь не є JSON обʼєктом"])
    return data


def _schema_errors(exc: ValidationError) -> list[str]:
    out = []
    for err in exc.errors()[:6]:
        loc = ".".join(str(p) for p in err["loc"]) or "root"
        out.append(f"поле {loc}: {err['type']}")
    return out


def parse_extraction(raw: str) -> Extraction:
    data = parse_json(raw)
    try:
        return Extraction.model_validate(data)
    except ValidationError as exc:
        raise Invalid(_schema_errors(exc)) from None


def parse_reply(raw: str) -> ReplyDraft:
    data = parse_json(raw)
    try:
        return ReplyDraft.model_validate(data)
    except ValidationError as exc:
        raise Invalid(_schema_errors(exc)) from None


def _text_numbers(text: str) -> set[float]:
    nums = numbers_in(text)
    low = text.lower().replace("ʼ", "").replace("’", "").replace("'", "")
    for word, value in WORD_NUMBERS.items():
        if re.search(rf"\b{word}\b", low):
            nums.add(float(value))
    return nums


def extraction_rule_problems(e: Extraction) -> list[str]:
    problems = []
    for name, value, low, high in (("width_mm", e.width_mm, 300, 1300), ("height_mm", e.height_mm, 1500, 2600),
                                   ("budget_uah", e.budget_uah, 50, 1_000_000), ("quantity", e.quantity, 1, 100)):
        if value is not None and not (low <= value <= high):
            problems.append(f"{name}={value} поза межами {low}..{high}")
    if e.enough_data and e.category in ("other", "unknown"):
        problems.append("enough_data=true для невідомої категорії")
    if e.category in ("interior_door", "entrance_door") and e.width_mm is None and e.enough_data:
        problems.append("enough_data=true без ширини")
    return problems


def extraction_content_problems(e: Extraction, client_text: str) -> list[str]:
    nums = _text_numbers(client_text)
    problems = []

    def present(value: int | None, *, scales=(1,)) -> bool:
        if value is None:
            return True
        for scale in scales:
            if scale == 1 and float(value) in nums:
                return True
            if scale != 1 and value % scale == 0 and float(value // scale) in nums:
                return True
        return False

    if not present(e.width_mm, scales=(1, 10)):
        problems.append("width_mm немає в тексті клієнта")
    if not present(e.height_mm, scales=(1, 10)):
        problems.append("height_mm немає в тексті клієнта")
    if not present(e.budget_uah, scales=(1, 1000)):
        problems.append("budget_uah немає в тексті клієнта")
    if not present(e.quantity):
        problems.append("quantity немає в тексті клієнта")
    for field in (e.query_text, e.color or "", e.city or ""):
        if CANARY in field:
            problems.append("службова мітка у відповіді")
    return problems


def _cyrillic_share(text: str) -> float:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for c in letters if "\u0400" <= c <= "\u04ff") / len(letters)


def reply_problems(text: str, facts: dict, used_sku: list[str] | None = None) -> list[str]:
    problems = []
    if not text.strip():
        problems.append("порожній текст")
    if len(text) > EDIT_MAX:
        problems.append("текст задовгий")
    if CANARY in text:
        problems.append("службова мітка у відповіді")
    if re.search(r"<[^>]+>|https?://|www\.", text):
        problems.append("у тексті розмітка або посилання")
    if _cyrillic_share(text) < 0.7:
        problems.append("текст не українською")
    allowed = numbers_in_facts(facts) | {1.0}
    for number in numbers_in(text):
        if number not in allowed:
            problems.append(f"число {number:g} відсутнє у фактах")
            break
    for percent in re.findall(r"(\d+)\s*%", text):
        if float(percent) not in allowed:
            problems.append(f"відсоток {percent} відсутній у фактах")
            break
    if used_sku:
        known = {c["sku"] for c in facts.get("candidates", [])}
        if facts.get("product"):
            known.add(facts["product"]["sku"])
        for sku in used_sku:
            if sku not in known:
                problems.append(f"артикул {sku} не серед знайдених")
                break
    step = facts.get("next_step")
    product = facts.get("product")
    pricing = facts.get("pricing")
    if step == "offer" and product and pricing:
        if product["sku"] not in text and product["name"] not in text:
            problems.append("у пропозиції не названо товар")
        shown = numbers_in(text)
        needed = {float(pricing["unit_price_uah"])}
        if not shown & needed:
            problems.append("у пропозиції немає ціни")
    if step == "ask_missing" and "?" not in text:
        problems.append("немає питання до клієнта")
    if step != "offer" and re.search(r"\d+\s*грн", text):
        problems.append("ціна у відповіді без пропозиції")
    return problems
