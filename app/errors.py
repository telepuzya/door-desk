from dataclasses import dataclass


@dataclass(frozen=True)
class Kind:
    status: int
    retryable: bool
    message: str


CATALOG: dict[str, Kind] = {
    "validation": Kind(422, False, "Перевірте введені дані й спробуйте ще раз."),
    "unauthorized": Kind(401, False, "Потрібен код доступу."),
    "not_found": Kind(404, False, "Запис не знайдено."),
    "conflict": Kind(409, False, "Цю дію зараз виконати не можна."),
    "cancelled": Kind(409, False, "Обробку скасовано."),
    "rate_limited": Kind(429, True, "Забагато запитів. Спробуйте трохи пізніше."),
    "budget": Kind(429, False, "Денний ліміт витрат вичерпано. Спробуйте завтра."),
    "provider_busy": Kind(503, True, "Сервіс моделі перевантажений. Спробуйте за хвилину."),
    "provider_unavailable": Kind(503, True, "Сервіс моделі недоступний. Спробуйте пізніше."),
    "provider_timeout": Kind(504, True, "Модель відповідає надто довго. Спробуйте ще раз."),
    "provider_auth": Kind(502, False, "Застосунок не має доступу до моделі. Це наша помилка налаштування."),
    "provider_rejected": Kind(502, False, "Модель не прийняла запит. Спробуйте скоротити текст."),
    "invalid_output": Kind(502, False, "Модель не дала коректної відповіді. Змініть текст і спробуйте ще раз."),
    "ai_disabled": Kind(503, False, "AI функцію тимчасово вимкнено."),
    "internal": Kind(500, False, "Внутрішня помилка. Назвіть код запиту."),
}

PROVIDER_KIND_MAP = {
    "timeout": "provider_timeout",
    "rate_limit": "provider_busy",
    "unavailable": "provider_unavailable",
    "auth": "provider_auth",
    "bad_request": "provider_rejected",
}


class AppError(Exception):
    def __init__(self, kind: str, message: str | None = None, *, retry_after: float | None = None,
                 fields: list[dict] | None = None, detail: str | None = None) -> None:
        if kind not in CATALOG:
            kind = "internal"
        super().__init__(message or CATALOG[kind].message)
        self.kind = kind
        self.message = message or CATALOG[kind].message
        self.retry_after = retry_after
        self.fields = fields
        self.detail = detail

    @property
    def status(self) -> int:
        return CATALOG[self.kind].status

    @property
    def retryable(self) -> bool:
        return CATALOG[self.kind].retryable

    def body(self, request_id: str) -> dict:
        error = {"kind": self.kind, "message": self.message, "retryable": self.retryable,
                 "request_id": request_id}
        if self.retry_after is not None:
            error["retry_after"] = round(self.retry_after, 1)
        if self.fields:
            error["fields"] = self.fields
        return {"error": error}
