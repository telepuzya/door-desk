# Door Desk

Помічник менеджера інтернет-магазину дверей. Менеджер вставляє повідомлення клієнта з Telegram, Instagram чи Viber, а система розбирає його в картку заявки, знаходить двері або фурнітуру в каталозі, рахує ціну, знижку й наявність і готує чернетку відповіді. Модель лише розуміє текст і складає чернетку. Ціну, знижку, наявність і рішення про наступний крок рахує програма. Відповідь клієнту надсилає людина.

Це індивідуальний проєкт з дисципліни «Розробка застосунків зі штучним інтелектом». Дані каталогу синтетичні. Знімок екрана: `docs/screens/main.png` (додам після першого запуску).

Адреса розгорнутої версії: додам після розгортання (див. docs/deployment.md). Доступ за кодом, який я дам окремо.

## Швидкий запуск без ключа (режим підставного провайдера)

Потрібні Python 3.12 і Git.

Linux або macOS:
```
git clone <адреса репозиторію> door-desk
cd door-desk
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
python scripts/init_data.py
python -m uvicorn app.main:create_app --factory --port 8000
```

Windows (PowerShell):
```
git clone <адреса репозиторію> door-desk
cd door-desk
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
copy .env.example .env
python scripts\init_data.py
python -m uvicorn app.main:create_app --factory --port 8000
```

Відкрийте http://127.0.0.1:8000. Після `init_data` має зʼявитися рядок «каталог: 17 позицій». У інтерфейсі стоїть позначка «підставний провайдер»: відповіді формує тестова програма, ключ не потрібен. Перевірка: http://127.0.0.1:8000/api/health показує `"mode": "mock"`.

Приклад повідомлення: `Добрий день, потрібні 4 білі міжкімнатні двері 800 мм, ліві, до 20 тис, Київ`.

## Запуск зі справжньою моделлю

У файлі `.env` змініть два рядки і вставте свій ключ (файл `.env` не потрапляє в репозиторій):
```
LLM_PROVIDER=openai
LLM_API_KEY=ваш_ключ
```
Назву моделі й адресу провайдера задають `LLM_MODEL` і `LLM_BASE_URL`. Для локальної моделі через Ollama: `LLM_BASE_URL=http://localhost:11434/v1`, `LLM_API_KEY=ollama`, `LLM_MODEL=назва_моделі`. Пошук за ембедінгами вмикає `EMBED_PROVIDER=openai`.

## Змінні середовища

| Змінна | За замовчуванням | Призначення | Секрет |
|---|---|---|---|
| APP_ENV | development | development, production, test. У production обовʼязковий DEMO_TOKEN, документація API вимкнена | ні |
| APP_VERSION | порожньо | версія. Якщо порожньо, береться з платформи або `git rev-parse --short HEAD` | ні |
| AI_ENABLED | true | вимикач AI функції | ні |
| DEMO_TOKEN | порожньо | код доступу до маршрутів заявок | так |
| CORS_ORIGINS | порожньо | дозволені адреси інтерфейсу через кому, якщо він на іншому домені | ні |
| DOCS_ENABLED | порожньо | примусово увімкнути або вимкнути /docs, порожньо означає залежить від APP_ENV | ні |
| LLM_PROVIDER | mock | mock, openai, recorded | ні |
| LLM_BASE_URL | адреса Gemini | OpenAI сумісна адреса провайдера | ні |
| LLM_API_KEY | порожньо | ключ провайдера | так |
| LLM_MODEL | gemini-3.8-flash | назва моделі | ні |
| LLM_FALLBACK_MODEL | порожньо | запасна модель того самого провайдера | ні |
| LLM_STRUCTURED | json_schema | json_schema або json_object | ні |
| LLM_ATTEMPT_TIMEOUT_S | 20 | таймаут однієї спроби | ні |
| LLM_TOTAL_DEADLINE_S | 45 | дедлайн на всю заявку | ні |
| LLM_MAX_ATTEMPTS | 3 | спроб на одну ціль | ні |
| EMBED_PROVIDER | lexical | lexical (без моделі), mock, openai | ні |
| EMBED_MODEL | gemini-embedding-001 | модель ембедінгів | ні |
| BUDGET_DAILY_USD | 1.0 | денний бюджет | ні |
| RATE_LIMIT_PER_MINUTE | 10 | запитів на хвилину від одного користувача | ні |
| DATA_DIR | state | тека бази й векторів | ні |
| LOG_FILE | logs/app.jsonl | файл журналу, порожньо означає лише stdout | ні |
| RECORD_MODE | replay | для LLM_PROVIDER=recorded: replay, record, passthrough | ні |

Усі налаштування для налагодження підставного провайдера (MOCK_FAILURE_PLAN, MOCK_DELAY_MS, MOCK_BEHAVIOR, MOCK_EMBED_FAIL) описані в docs/reliability.md. Решту параметрів (ціни, ліміти шлюзу, запобіжник, кеш) видно в `app/settings.py`.

## Команди

| Дія | Команда |
|---|---|
| Запуск | `python -m uvicorn app.main:create_app --factory --port 8000` |
| Ініціалізація даних | `python scripts/init_data.py` (безпечно повторювати) |
| Усі тести без мережі | `pytest` |
| Один тест зі справжнім провайдером | `pytest -m live` (потрібен ключ) |
| Прогін набору | `python eval/run.py --label base --k 3` |
| Відкладені приклади | `python eval/run.py --label deferred --cases eval/deferred.json --k 3` |
| Оцінка пошуку | `python eval/retrieval.py` |
| Збої навмисно | `python eval/failures.py` |
| Аналіз журналу | `python eval/analyze.py logs/app.jsonl` |
| Кеш з порівнянням | `python eval/replay.py` |
| Димова перевірка адреси | `DEMO_TOKEN=... python scripts/smoke.py https://адреса` |
| Оновити знімок OpenAPI | `python scripts/snapshot_openapi.py` |
| Перевірка сторінки (потрібен Node.js) | `npm i jsdom@24`, потім `node scripts/ui_check.js http://127.0.0.1:8000` |

## Розгортання
Render, безкоштовний web service з Docker образом: файл `render.yaml`, кроки, перевірка й відкат у docs/deployment.md. Docker локально: `docker build -t door-desk .`, потім `docker run --env-file .env -p 7860:7860 door-desk`.

## Документація
- docs/passport.md: паспорт проєкту
- docs/backlog.md: що зроблено, що лишилося
- docs/architecture.md, docs/api.md, docs/adr/: архітектура, контракти, рішення
- docs/evaluation.md: оцінювання, тести, безпека
- docs/reliability.md: надійність, кеш, журнал
- docs/ui-states.md: стани екрана
- docs/deployment.md, docs/components.md, docs/measurements.md
- AI_USAGE.md: як я використовував моделі в роботі

## Відомі обмеження
Якість справжньої моделі ще не виміряно, усі числа в docs/evaluation.md отримано на підставному провайдері. На безкоштовній платформі заявки й лічильник бюджету зникають після перезапуску. Справжнього браузерного тесту немає, сторінку перевіряє скрипт на jsdom. Детальніше в docs/evaluation.md.
