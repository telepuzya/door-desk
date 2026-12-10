import httpx
import openai

from .base import ProviderError, Request, Result, Usage


def translate(exc: Exception) -> ProviderError:
    if isinstance(exc, openai.APITimeoutError):
        return ProviderError("timeout", "провайдер не відповів вчасно")
    if isinstance(exc, openai.RateLimitError):
        retry_after = None
        try:
            header = exc.response.headers.get("retry-after")
            retry_after = float(header) if header else None
        except Exception:
            retry_after = None
        return ProviderError("rate_limit", "провайдер обмежив кількість запитів", retry_after=retry_after)
    if isinstance(exc, (openai.AuthenticationError, openai.PermissionDeniedError)):
        return ProviderError("auth", "провайдер відхилив ключ доступу")
    if isinstance(exc, (openai.BadRequestError, openai.UnprocessableEntityError, openai.NotFoundError)):
        return ProviderError("bad_request", "провайдер не прийняв запит")
    if isinstance(exc, (openai.APIConnectionError, openai.InternalServerError)):
        return ProviderError("unavailable", "провайдер недоступний")
    if isinstance(exc, openai.APIStatusError):
        return ProviderError("unavailable" if exc.status_code >= 500 else "bad_request", "провайдер повернув помилку")
    return ProviderError("unavailable", "невідома помилка звертання до провайдера")


class OpenAICompatProvider:
    name = "openai"

    def __init__(self, settings, model: str | None = None) -> None:
        self.settings = settings
        self.model = model or settings.llm_model
        self.client = openai.OpenAI(
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key.get_secret_value() or "none",
            max_retries=0,
            timeout=httpx.Timeout(settings.llm_attempt_timeout_s, connect=settings.llm_connect_timeout_s),
        )

    def complete(self, request: Request, timeout: float) -> Result:
        kwargs = {
            "model": request.model or self.model,
            "messages": request.messages,
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
        }
        if request.json_schema and self.settings.llm_structured == "json_schema":
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": request.schema_name, "schema": request.json_schema, "strict": True},
            }
        else:
            kwargs["response_format"] = {"type": "json_object"}
        client = self.client.with_options(timeout=httpx.Timeout(timeout, connect=min(self.settings.llm_connect_timeout_s, timeout)))
        try:
            response = client.chat.completions.create(**kwargs)
        except Exception as exc:
            raise translate(exc) from None
        choice = response.choices[0]
        text = choice.message.content or ""
        usage = None
        if response.usage is not None:
            usage = Usage(prompt_tokens=response.usage.prompt_tokens or 0,
                          completion_tokens=response.usage.completion_tokens or 0)
        else:
            prompt_chars = sum(len(str(m.get("content", ""))) for m in request.messages)
            usage = Usage(prompt_tokens=prompt_chars // self.settings.token_chars_estimate,
                          completion_tokens=len(text) // self.settings.token_chars_estimate, estimated=True)
        return Result(text=text, provider=self.name, model=getattr(response, "model", None) or kwargs["model"],
                      usage=usage, finish_reason=choice.finish_reason, provider_kind="main")
