# API контракти

Версія 1. Інтерфейс спілкується із сервером лише через ці маршрути. Повний опис схем: docs/openapi.json (порівнюється тестом із поточним).

## Доступ
Якщо задано `DEMO_TOKEN`, усі маршрути `/api/leads*` потребують заголовка `X-Demo-Token`. Health, ready, version, ui-config і сторінка відкриті.

## Маршрути

| Метод і адреса | Призначення | Успіх | Помилки |
|---|---|---|---|
| GET /api/health | стан: версія, провайдер, модель, режим, сховище, пошук, запобіжники, бюджет, час роботи. Модель не викликає | 200 | |
| GET /api/ready | готовність для платформи | 200 або 503 | |
| GET /api/version | версія, модель, версії шаблонів | 200 | |
| GET /api/ui-config | межі введення для інтерфейсу | 200 | |
| POST /api/leads | створити заявку. Тіло: text (1 до 1500), channel. Заголовок Idempotency-Key | 202 з id | 401, 422, 429 |
| GET /api/leads | останні заявки власника | 200 | 401 |
| GET /api/leads/{id} | стан, етап, результат або помилка | 200 | 401, 404 |
| POST /api/leads/{id}/cancel | скасувати | 200 | 401, 404 |
| PATCH /api/leads/{id} | правка чернетки, тіло edited_text | 200 | 401, 404, 409, 422 |
| POST /api/leads/{id}/regenerate | інший варіант чернетки | 200 | 401, 404, 409, 429, 5xx з каталогу |
| POST /api/leads/{id}/confirm | підтвердити, ідемпотентно | 200 | 401, 404, 409 |

## Тривала операція
Приймання: `POST /api/leads` повертає `202 {"id", "status_url", "created"}`. Стан: `GET /api/leads/{id}`, поле `status` (queued, running, awaiting_confirmation, confirmed, failed, cancelled) і `stage` (queued, extract, search, rules, reply, check, done). Скасування: окремий POST. Повторний запит з тим самим Idempotency-Key повертає ту саму заявку з `created: false`.

## Єдиний формат помилки
```json
{"error": {"kind": "provider_busy", "message": "для людини", "retryable": true,
           "request_id": "a1b2c3d4e5f6", "retry_after": 2.0, "fields": [{"field": "text", "message": "..."}]}}
```
`retry_after` і `fields` зʼявляються лише коли доречні. Той самий обʼєкт лежить у полі `error` заявки зі станом failed або cancelled. Заголовок X-Request-ID дорівнює request_id.

| Вид | HTTP | Повторювана | Коли |
|---|---|---|---|
| validation | 422 | ні | порушено схему входу або правку не пройдено перевірку |
| unauthorized | 401 | ні | немає або неправильний код доступу |
| not_found | 404 | ні | заявки немає або вона чужа |
| conflict | 409 | ні | дія недоступна в поточному стані |
| cancelled | 409 | ні | обробку скасовано |
| rate_limited | 429 | так | ліміт на користувача, є Retry-After |
| budget | 429 | ні | денний бюджет вичерпано, retry_after це секунди до оновлення |
| provider_busy | 503 | так | 429 від провайдера |
| provider_unavailable | 503 | так | провайдер недоступний, запобіжник, ліміт звертань на запит |
| provider_timeout | 504 | так | провайдер не відповів вчасно |
| provider_auth | 502 | ні | провайдер відхилив ключ |
| provider_rejected | 502 | ні | провайдер відхилив запит |
| invalid_output | 502 | ні | модель не дала валідної відповіді після одного повтору. Не 422, бо вхід був правильний |
| ai_disabled | 503 | ні | вимкнено вимикачем |
| internal | 500 | ні | непередбачене |

## Контракт провайдера
`complete(request, timeout) -> Result`. Request: messages, max_tokens, temperature, stage, schema_name, json_schema, template, model, metadata. Result: text, provider, model, usage, finish_reason, provider_kind, cost_usd. Помилка одна: `ProviderError(kind, message, retry_after)` з видами timeout, rate_limit, unavailable (повторювані), auth, bad_request (ні). Для ембедінгів `embed(texts, timeout) -> vectors`.

## Структурований вихід
Одна модель даних `Extraction` (app/models.py) породжує схему для провайдера (`app/schemas.py`) і перевіряє відповідь. Усі поля обовʼязкові, зайві заборонені, «невідомо» це null або значення unknown. Чернетка: `ReplyDraft` (text, used_sku). Версії: схема Extraction@1, ReplyDraft@1, шаблони extract/v1 і reply/v1. Модель результату для інтерфейсу `LeadResult` окрема, тож схему виходу можна змінювати без зміни контракту.
