# Перелік ланок

| Ланка | Версія | Джерело | Ліцензія або умови |
|---|---|---|---|
| Модель Gemini Flash (LLM_MODEL) | назва в `.env`, перевіряю при кожному прогоні | Google AI API через OpenAI сумісний режим | умови Gemini API Additional Terms of Service, безкоштовний рівень може використовувати запити для покращення продуктів, тому лише синтетичні дані |
| Модель ембедінгів (EMBED_MODEL) | gemini-embedding-001 за замовчуванням | той самий API | ті самі умови |
| FastAPI | 0.165.2 | PyPI | MIT |
| Uvicorn | 0.56.0 | PyPI | BSD 3 |
| Pydantic | 2.14.4 | PyPI | MIT |
| pydantic-settings | 2.16.4 | PyPI | MIT |
| OpenAI Python SDK | 3.66.0 | PyPI | Apache 2.0 |
| HTTPX | 0.29.0 | PyPI | BSD 3 |
| pytest, pytest-cov | 9.2.0, 7.1.0 | PyPI, лише для розробки | MIT |
| Каталог товарів data/catalog.json | | написаний мною, синтетичний | мій |
| MCP серверів і файлів моделей у форматі pickle немає | | | |

Залежності перевірено `pip-audit` (9 грудня 2026, вразливостей не знайдено).
