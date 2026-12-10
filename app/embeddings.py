import hashlib
import math
import re

from .providers.base import ProviderError


def _normalize(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [v / norm for v in vector]


class HashEmbedder:
    name = "mock-hash"
    dim = 256

    def __init__(self, settings) -> None:
        self.settings = settings

    def embed(self, texts: list[str], timeout: float) -> list[list[float]]:
        if self.settings.mock_embed_fail:
            raise ProviderError("unavailable", "підставні ембедінги недоступні")
        out = []
        for text in texts:
            vector = [0.0] * self.dim
            low = re.sub(r"\s+", " ", text.lower())
            for i in range(len(low) - 2):
                digest = hashlib.md5(low[i:i + 3].encode("utf-8")).digest()
                vector[int.from_bytes(digest[:2], "big") % self.dim] += 1.0
            out.append(_normalize(vector))
        return out


class OpenAIEmbedder:
    name = "openai"

    def __init__(self, settings) -> None:
        import httpx
        import openai
        self.settings = settings
        self._openai = openai
        self.client = openai.OpenAI(base_url=settings.llm_base_url,
                                    api_key=settings.llm_api_key.get_secret_value() or "none",
                                    max_retries=0,
                                    timeout=httpx.Timeout(settings.embed_timeout_s, connect=settings.llm_connect_timeout_s))

    def embed(self, texts: list[str], timeout: float) -> list[list[float]]:
        import httpx
        from .providers.openai_compat import translate
        try:
            response = self.client.with_options(timeout=httpx.Timeout(timeout, connect=min(3.0, timeout))).embeddings.create(
                model=self.settings.embed_model, input=texts)
        except Exception as exc:
            raise translate(exc) from None
        return [_normalize(list(item.embedding)) for item in response.data]


def build_embedder(settings):
    if settings.embed_provider == "mock":
        return HashEmbedder(settings)
    if settings.embed_provider == "openai":
        return OpenAIEmbedder(settings)
    return None
