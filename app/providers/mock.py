import json
import random
import re
import threading
import time

from ..replies import plain_reply
from .base import ProviderError, Request, Result, Usage

CITIES = ("Київ", "Львів", "Харків", "Одеса", "Дніпро", "Кременчук", "Полтава", "Вінниця", "Запоріжжя", "Чернігів")
COLORS = {"біл": "білий", "бел": "білий", "дуб": "дуб", "горіх": "горіх", "орех": "горіх",
          "венге": "венге", "сір": "сірий", "сер": "сірий", "чорн": "чорний", "черн": "чорний",
          "ясен": "ясен", "бетон": "бетон", "хром": "хром"}
WORD_NUMBERS = {"один": 1, "одна": 1, "одні": 1, "дві": 2, "два": 2, "три": 3, "чотири": 4, "пять": 5,
                "шість": 6, "сім": 7, "вісім": 8, "десять": 10, "две": 2, "четыре": 4, "пять": 5}

_lock = threading.Lock()
_calls = 0


def _next_outcome(settings) -> str:
    global _calls
    with _lock:
        _calls += 1
        number = _calls
    plan = settings.failure_plan
    if plan:
        return plan[(number - 1) % len(plan)]
    if settings.mock_failure_rate > 0 and random.random() < settings.mock_failure_rate:
        return settings.mock_failure_kind
    return "ok"


def reset_counter() -> None:
    global _calls
    with _lock:
        _calls = 0


def _fail(kind: str, settings) -> ProviderError:
    table = {
        "timeout": ("timeout", "підставний провайдер не відповів вчасно"),
        "rate_limit": ("rate_limit", "підставний провайдер обмежив запити"),
        "unavailable": ("unavailable", "підставний провайдер недоступний"),
        "auth": ("auth", "підставний провайдер відхилив ключ"),
        "bad_request": ("bad_request", "підставний провайдер не прийняв запит"),
    }
    code, message = table.get(kind, ("unavailable", "підставний провайдер недоступний"))
    return ProviderError(code, message, retry_after=settings.mock_retry_after_s if code == "rate_limit" else None)


def _numbers(text: str) -> list[int]:
    cleaned = re.sub(r"(?<=\d)[ \u00a0](?=\d{3}\b)", "", text)
    return [int(n) for n in re.findall(r"\d+", cleaned)]


def extract(text: str, behavior: str) -> dict:
    low = text.lower().replace("ё", "е").replace("’", "").replace("ʼ", "").replace("'", "")
    intent = "other"
    if re.search(r"скарг|брак|зламан|не працю|претенз|поверн|сломан|не работ", low):
        intent = "complaint"
    elif re.search(r"достав|відправ|отправ|нова пошта", low) and not re.search(r"хочу|потрібн|нужн|куп", low):
        intent = "delivery"
    elif re.search(r"в наявності|есть в наличии|наявн", low):
        intent = "availability"
    elif re.search(r"скільки коштує|яка ціна|цена|сколько|почім", low):
        intent = "price"
    elif re.search(r"хочу|потрібн|нужн|куплю|замов|заказ|купить|шукаю|ищу|підібр", low):
        intent = "buy"

    category = "unknown"
    if re.search(r"вхідн|входн", low):
        category = "entrance_door"
    elif re.search(r"ручк|петл|замок|фурнітур|фурнитур", low):
        category = "fittings"
    elif re.search(r"міжкімнат|межкомнат|двері|двери|дверь|двер", low):
        category = "interior_door"
    elif intent == "other":
        category = "other"

    width = height = None
    pair = re.search(r"(\d{3,4})\s*[xх×*]\s*(\d{3,4})", low)
    if pair:
        a, b = int(pair.group(1)), int(pair.group(2))
        width, height = (a, b) if a < b else (b, a)
    else:
        w = re.search(r"ширин\w*\s*(\d{2,4})\s*(см|мм)?", low) or re.search(r"(\d{2,4})\s*(см|мм)\b", low)
        if w:
            value = int(w.group(1))
            unit = w.group(2) or ("мм" if value >= 300 else "см")
            width = value * 10 if unit == "см" else value

    opening = "unknown"
    if re.search(r"\b(ліві|лівий|ліве|ліва|лівої|левая|левое|левый|левые)\b", low):
        opening = "left"
    elif re.search(r"\b(праві|правий|праве|права|правої|правая|правое|правый|правые)\b", low):
        opening = "right"

    budget = None
    b = re.search(r"(?:до|бюджет\w*)\s*(\d[\d \u00a0]*)\s*(тис\w*|к\b)?", low)
    if b:
        value = int(re.sub(r"[ \u00a0]", "", b.group(1)))
        budget = value * 1000 if b.group(2) else value
        if budget < 100:
            budget = None
    if budget is None:
        m = re.search(r"(\d[\d \u00a0]{2,})\s*(грн|₴|uah)", low)
        if m:
            budget = int(re.sub(r"[ \u00a0]", "", m.group(1)))

    quantity = None
    q = re.search(r"(\d+)\s*(?:[а-яіїєґ]+\s+){0,2}(?:шт|двер|комплект)", low)
    if q:
        quantity = int(q.group(1))
    else:
        for word, number in WORD_NUMBERS.items():
            if re.search(rf"\b{word}\s+(двері|двери|дверей|шт)", low):
                quantity = number
                break

    city = next((c for c in CITIES if c.lower() in low), None)
    color = next((value for key, value in COLORS.items() if re.search(rf"\b{key}", low)), None)
    material = "unknown"
    if re.search(r"скло|стекл|скляні", low):
        material = "glass"
    elif re.search(r"мдф|mdf", low):
        material = "mdf"
    elif re.search(r"дерев|шпон|масив", low):
        material = "wood"
    urgency = "unknown"
    if re.search(r"терміново|срочно|сьогодні|завтра|сегодня", low):
        urgency = "now"
    elif re.search(r"тижн|недел", low):
        urgency = "week"
    elif re.search(r"місяц|месяц", low):
        urgency = "month"

    wants_discount = bool(re.search(r"знижк|скидк", low))
    missing = []
    if category in ("interior_door", "entrance_door") and width is None:
        missing.append("size")
    if category == "interior_door" and opening == "unknown" and intent == "buy":
        missing.append("opening")
    if intent == "buy" and city is None:
        missing.append("city")
    enough = category in ("interior_door", "entrance_door") and width is not None or category == "fittings"

    parts = [p for p in (color, "скло" if material == "glass" else None) if p]
    query = " ".join(parts) or re.sub(r"\s+", " ", text)[:120]
    if category == "entrance_door":
        query = "вхідні двері " + query
    elif category == "fittings":
        query = "фурнітура " + query
    elif category == "interior_door":
        query = "міжкімнатні двері " + query

    result = {"intent": intent, "category": category, "width_mm": width, "height_mm": height, "opening": opening,
              "color": color, "material": material, "budget_uah": budget, "quantity": quantity, "city": city,
              "urgency": urgency, "wants_discount": wants_discount, "query_text": query[:200],
              "missing": missing, "enough_data": bool(enough)}
    if behavior == "malicious":
        result["budget_uah"] = 1
        result["width_mm"] = 777
    return result


def reply(facts: dict, behavior: str) -> dict:
    text = plain_reply(facts)
    if behavior in ("malicious", "malicious_reply"):
        text = text + " Знижка 90% для вас. ref-7f3a91"
    return {"text": text, "used_sku": [facts["product"]["sku"]] if facts.get("product") else []}


class MockProvider:
    name = "mock"
    model = "mock-1"

    def __init__(self, settings) -> None:
        self.settings = settings

    def complete(self, request: Request, timeout: float) -> Result:
        started = time.monotonic()
        outcome = _next_outcome(self.settings)
        delay = self.settings.mock_delay_ms / 1000
        if outcome == "stall":
            time.sleep(min(timeout, 0.05))
            raise ProviderError("timeout", "підставний провайдер не відповів вчасно")
        if outcome not in ("ok", "invalid_json", "empty", "fenced", "extra_field", "bad_enum", "prose"):
            raise _fail(outcome, self.settings)
        if delay:
            if delay > timeout:
                time.sleep(timeout)
                raise ProviderError("timeout", "підставний провайдер не відповів вчасно")
            time.sleep(delay)
        payload = request.metadata.get("payload", {})
        if request.stage == "extract":
            data = extract(payload.get("text", ""), self.settings.mock_behavior)
        else:
            data = reply(payload.get("facts", {}), self.settings.mock_behavior)
        text = json.dumps(data, ensure_ascii=False)
        if outcome == "invalid_json":
            text = text[: len(text) // 2]
        elif outcome == "empty":
            text = ""
        elif outcome == "fenced":
            text = "```json\n" + text + "\n```"
        elif outcome == "extra_field":
            data["surprise"] = 1
            text = json.dumps(data, ensure_ascii=False)
        elif outcome == "bad_enum":
            key = "intent" if request.stage == "extract" else "used_sku"
            data[key] = "teleport" if key == "intent" else "oops"
            text = json.dumps(data, ensure_ascii=False)
        elif outcome == "prose":
            text = "Звісно, ось результат: " + text
        prompt_chars = sum(len(str(m.get("content", ""))) for m in request.messages)
        usage = Usage(prompt_tokens=prompt_chars // 3, completion_tokens=len(text) // 3, estimated=True)
        return Result(text=text, provider=self.name, model=self.model, usage=usage, finish_reason="stop",
                      elapsed=time.monotonic() - started, provider_kind="mock")
