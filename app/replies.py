QUESTIONS = {
    "size": "Яка потрібна ширина дверного полотна (у мм або см)?",
    "opening": "Двері мають відкриватися ліворуч чи праворуч?",
    "budget": "На який бюджет ви орієнтуєтеся?",
    "city": "У яке місто потрібна доставка?",
    "color": "Який колір вам до вподоби?",
    "quantity": "Скільки дверей вам потрібно?",
    "category": "Які двері вас цікавлять: міжкімнатні чи вхідні?",
    "size_unavailable": "Такої ширини зараз немає в каталозі. Підійде інший розмір?",
}


def question_for(code: str) -> str:
    return QUESTIONS[code]


def plain_reply(facts: dict) -> str:
    step = facts["next_step"]
    if step == "handoff":
        return "Дякуємо, що написали. Передаю ваше звернення менеджеру, він звʼяжеться з вами найближчим часом."
    if step == "out_of_scope":
        return "Дякуємо за звернення. Ми продаємо двері та фурнітуру, з цим питанням допомогти не зможемо."
    parts = ["Добрий день!"]
    product = facts.get("product")
    pricing = facts.get("pricing")
    if step == "offer" and product and pricing:
        parts.append(f"Для вас підійде {product['name']} ({product['sku']}).")
        parts.append(f"Ціна {pricing['unit_price_uah']} грн за 1 шт.")
        if pricing["discount_percent"] > 0:
            parts.append(f"Знижка за кількість {pricing['discount_percent']}%.")
        if pricing["quantity"] > 1 or pricing["discount_percent"] > 0:
            parts.append(f"Разом {pricing['total_uah']} грн за {pricing['quantity']} шт.")
        status = pricing["stock_status"]
        if status == "in_stock":
            parts.append("Є в наявності.")
        elif status == "partial":
            parts.append("Потрібної кількості зараз немає, частина під замовлення.")
        elif status == "out_of_stock":
            parts.append("Цього розміру зараз немає, можемо привезти під замовлення.")
    else:
        parts.append("Щоб підібрати двері, уточніть, будь ласка:")
    questions = facts.get("questions", [])
    if questions:
        parts.append(" ".join(questions))
    return " ".join(parts)
