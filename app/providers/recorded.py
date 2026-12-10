import hashlib
import json
import time
from pathlib import Path

from ..telemetry import mask
from .base import ProviderError, Request, Result, Usage


def recording_key(request: Request, model: str) -> str:
    payload = json.dumps({"model": model, "messages": request.messages, "temperature": request.temperature,
                          "max_tokens": request.max_tokens, "schema": request.schema_name},
                         ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class RecordedProvider:
    name = "recorded"

    def __init__(self, settings, inner=None) -> None:
        self.settings = settings
        self.model = settings.llm_model
        self.inner = inner
        self.directory = Path(settings.recordings_dir)

    def _path(self, request: Request) -> Path:
        return self.directory / request.stage / f"{recording_key(request, self.model)}.json"

    def _inner(self):
        if self.inner is None:
            from .openai_compat import OpenAICompatProvider
            self.inner = OpenAICompatProvider(self.settings)
        return self.inner

    def complete(self, request: Request, timeout: float) -> Result:
        mode = self.settings.record_mode
        path = self._path(request)
        if mode == "passthrough":
            return self._inner().complete(request, timeout)
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            usage = Usage(**data["usage"]) if data.get("usage") else None
            return Result(text=data["text"], provider=self.name, model=data["model"], usage=usage,
                          finish_reason="stop", provider_kind="recorded")
        if mode == "replay":
            raise ProviderError("bad_request", "запису для цього запиту немає")
        started = time.monotonic()
        result = self._inner().complete(request, timeout)
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "stage": request.stage,
            "template": request.template,
            "request_chars": sum(len(str(m.get("content", ""))) for m in request.messages),
            "model": result.model,
            "text": mask(result.text),
            "usage": {"prompt_tokens": result.usage.prompt_tokens, "completion_tokens": result.usage.completion_tokens,
                      "estimated": result.usage.estimated} if result.usage else None,
            "elapsed_s": round(time.monotonic() - started, 3),
            "recorded_at": time.strftime("%Y-%m-%d", time.gmtime()),
        }
        path.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
        return Result(text=result.text, provider=self.name, model=result.model, usage=result.usage,
                      finish_reason=result.finish_reason, provider_kind="recorded")
