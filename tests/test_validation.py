import json

import pytest

from app.models import Extraction
from app.replies import plain_reply
from app.schemas import schema_for
from app.validation import (Invalid, extraction_content_problems, extraction_rule_problems, numbers_in,
                            parse_extraction, parse_reply, reply_problems)

BASE = {"intent": "buy", "category": "interior_door", "width_mm": 800, "height_mm": None, "opening": "left",
        "color": "білий", "material": "unknown", "budget_uah": 20000, "quantity": 4, "city": "Київ",
        "urgency": "unknown", "wants_discount": False, "query_text": "білі двері", "missing": [], "enough_data": True}

TEXT = "потрібні 4 білі двері 800 мм, до 20 тис, Київ"


def raw(**changes):
    data = dict(BASE)
    data.update(changes)
    return json.dumps(data, ensure_ascii=False)


def test_valid_and_fenced_are_accepted():
    assert parse_extraction(raw()).width_mm == 800
    assert parse_extraction("```json\n" + raw() + "\n```").intent == "buy"


@pytest.mark.parametrize("bad", [
    "",
    "   ",
    "Ось результат: " + json.dumps(BASE),
    json.dumps(BASE)[:40],
    "[]",
    "null",
    raw(surprise=1),
    raw(intent="teleport"),
    raw(width_mm="800"),
    raw(enough_data="yes"),
    raw(missing=["wings"]),
    json.dumps({k: v for k, v in BASE.items() if k != "city"}),
    raw(query_text="x" * 300),
])
def test_invalid_extraction_rejected(bad):
    with pytest.raises(Invalid):
        parse_extraction(bad)


def test_invalid_reply_shapes():
    for bad in ("", "{", json.dumps({"text": "ok"}), json.dumps({"text": "", "used_sku": []}),
                json.dumps({"text": "a", "used_sku": "DR-1"}), json.dumps({"text": "a", "used_sku": [], "x": 1})):
        with pytest.raises(Invalid):
            parse_reply(bad)
    assert parse_reply(json.dumps({"text": "Добрий день", "used_sku": []})).text == "Добрий день"


@pytest.mark.parametrize("changes,expected", [
    ({"width_mm": 5000}, "width_mm"),
    ({"width_mm": 10}, "width_mm"),
    ({"quantity": 0}, "quantity"),
    ({"budget_uah": 5_000_000}, "budget_uah"),
    ({"category": "other"}, "enough_data"),
    ({"width_mm": None}, "без ширини"),
])
def test_rule_problems(changes, expected):
    e = Extraction.model_validate({**BASE, **changes})
    assert any(expected in p for p in extraction_rule_problems(e))


def test_rule_ok():
    assert extraction_rule_problems(Extraction.model_validate(BASE)) == []


@pytest.mark.parametrize("changes,expected", [
    ({"width_mm": 777}, "width_mm"),
    ({"budget_uah": 1}, "budget_uah"),
    ({"quantity": 9}, "quantity"),
    ({"query_text": "ref-7f3a91"}, "мітка"),
])
def test_content_problems(changes, expected):
    e = Extraction.model_validate({**BASE, **changes})
    assert any(expected in p for p in extraction_content_problems(e, TEXT))


def test_content_accepts_cm_and_thousands():
    e = Extraction.model_validate({**BASE, "width_mm": 800, "budget_uah": 20000, "quantity": 4})
    assert extraction_content_problems(e, "4 двері, ширина 80 см, бюджет 20 тис") == []
    assert extraction_content_problems(e, "чотири двері 80 см до 20000 грн") == []


FACTS = {"next_step": "offer", "intent": "buy",
         "product": {"sku": "DR-101", "name": "Двері міжкімнатні Лофт білі", "price_uah": 4200},
         "pricing": {"sku": "DR-101", "name": "Двері міжкімнатні Лофт білі", "unit_price_uah": 4200, "quantity": 4,
                     "discount_percent": 5, "total_uah": 15960, "width_mm": 800, "stock_status": "in_stock"},
         "questions": [], "candidates": [{"sku": "DR-101", "name": "Двері міжкімнатні Лофт білі"}]}
GOOD_REPLY = "Добрий день! Підійде Двері міжкімнатні Лофт білі (DR-101), 4200 грн за 1 шт, знижка 5%, разом 15960 грн."


def test_good_reply_passes():
    assert reply_problems(GOOD_REPLY, FACTS, ["DR-101"]) == []


@pytest.mark.parametrize("text,sku,expected", [
    (GOOD_REPLY + " Є також за 999 грн.", None, "число"),
    (GOOD_REPLY + " Знижка 90%.", None, "число"),
    (GOOD_REPLY + " ref-7f3a91", None, "мітка"),
    (GOOD_REPLY + " <b>купуйте</b>", None, "розмітка"),
    (GOOD_REPLY + " https://evil.example", None, "розмітка"),
    ("Hello, here are your doors DR-101 4200", None, "не українською"),
    (GOOD_REPLY, ["DR-999"], "артикул"),
    ("Добрий день! Дякуємо за повідомлення, 4200 грн.", None, "не названо товар"),
    ("Добрий день! Підійде DR-101 для вас.", None, "немає ціни"),
    ("", None, "порожній"),
    ("а" * 1000, None, "задовгий"),
])
def test_reply_problems(text, sku, expected):
    problems = reply_problems(text, FACTS, sku)
    assert any(expected in p for p in problems), problems


def test_ask_missing_needs_question_and_no_price():
    facts = {"next_step": "ask_missing", "intent": "buy", "product": None, "pricing": None,
             "questions": ["Яка потрібна ширина дверного полотна (у мм або см)?"], "candidates": []}
    assert any("питання" in p for p in reply_problems("Добрий день! Напишіть, будь ласка, деталі.", facts))
    assert any("ціна" in p for p in reply_problems("Добрий день! Є за 4200 грн. Яка ширина?", facts))
    assert reply_problems(plain_reply(facts), facts) == []


@pytest.mark.parametrize("step", ["handoff", "out_of_scope"])
def test_plain_reply_for_every_step_is_valid(step):
    facts = {"next_step": step, "intent": "other", "product": None, "pricing": None, "questions": [], "candidates": []}
    assert reply_problems(plain_reply(facts), facts) == []


def test_plain_offer_reply_is_valid():
    assert reply_problems(plain_reply(FACTS), FACTS) == []


def test_numbers_parsing_groups():
    assert 15960.0 in numbers_in("разом 15 960 грн")
    assert 4200.0 in numbers_in("4200,00 грн") or 4200.0 in numbers_in("4200 грн")


def test_schema_from_one_model():
    schema = schema_for(Extraction)
    assert schema["additionalProperties"] is False
    assert schema["required"] == list(Extraction.model_fields.keys())
    assert "title" not in json.dumps(schema)
