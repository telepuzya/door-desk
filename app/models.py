import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

TEXT_MAX = 1500
EDIT_MAX = 900
CHANNELS = ("telegram", "instagram", "viber", "other")
SCHEMA_VERSION = 1

Intent = Literal["buy", "price", "availability", "delivery", "complaint", "other"]
Category = Literal["interior_door", "entrance_door", "fittings", "other", "unknown"]
Opening = Literal["left", "right", "unknown"]
Material = Literal["wood", "mdf", "glass", "metal", "unknown"]
Urgency = Literal["now", "week", "month", "unknown"]
MissingField = Literal["size", "opening", "budget", "city", "color", "quantity"]
NextStep = Literal["offer", "ask_missing", "handoff", "out_of_scope"]
ProviderKind = Literal["main", "fallback", "cache", "degraded", "mock", "recorded"]
LeadStatus = Literal["queued", "running", "awaiting_confirmation", "confirmed", "failed", "cancelled"]

_INVISIBLE = re.compile(r"[\u0000-\u0008\u000b\u000c\u000e-\u001f\u200b-\u200f\u202a-\u202e\u2060\ufeff]")


class LeadIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=TEXT_MAX)
    channel: Literal["telegram", "instagram", "viber", "other"] = "telegram"

    @field_validator("text")
    @classmethod
    def clean(cls, value: str) -> str:
        value = _INVISIBLE.sub("", value).strip()
        if not value:
            raise ValueError("повідомлення порожнє")
        if not re.search(r"\w", value):
            raise ValueError("повідомлення не містить тексту")
        return value


class Extraction(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    intent: Intent
    category: Category
    width_mm: int | None
    height_mm: int | None
    opening: Opening
    color: str | None = Field(max_length=40)
    material: Material
    budget_uah: int | None
    quantity: int | None
    city: str | None = Field(max_length=40)
    urgency: Urgency
    wants_discount: bool
    query_text: str = Field(max_length=200)
    missing: list[MissingField]
    enough_data: bool


class ReplyDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    text: str = Field(min_length=1, max_length=EDIT_MAX)
    used_sku: list[str]


class Candidate(BaseModel):
    sku: str
    name: str
    category: str
    price_uah: int
    sizes_in_stock: list[int]
    stock_for_width: int | None
    score: float


class Pricing(BaseModel):
    sku: str
    name: str
    unit_price_uah: int
    quantity: int
    discount_percent: int
    total_uah: int
    width_mm: int | None
    stock_status: Literal["in_stock", "partial", "out_of_stock", "unknown_size"]


class Signals(BaseModel):
    search_mode: Literal["embeddings", "lexical", "none"]
    extract_provider_kind: ProviderKind
    reply_provider_kind: ProviderKind
    checks: list[str]
    retried: bool = False
    extract_template: str
    reply_template: str


class ReplyOut(BaseModel):
    model_text: str
    edited_text: str | None = None
    edited: bool = False
    variants: list[str]
    final_text: str | None = None


class LeadResult(BaseModel):
    extraction: Extraction
    candidates: list[Candidate]
    pricing: Pricing | None
    next_step: NextStep
    questions: list[str]
    facts: dict
    reply: ReplyOut
    signals: Signals


class ErrorOut(BaseModel):
    kind: str
    message: str
    retryable: bool
    request_id: str
    retry_after: float | None = None


class LeadOut(BaseModel):
    id: str
    status: LeadStatus
    stage: str
    channel: str
    text: str
    created_at: str
    updated_at: str
    result: LeadResult | None = None
    error: ErrorOut | None = None


class LeadEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    edited_text: str = Field(min_length=1, max_length=EDIT_MAX)


class UiConfig(BaseModel):
    text_max: int
    edit_max: int
    channels: list[str]
    auth_required: bool
    mode: str
