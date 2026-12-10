import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path

from .catalog import Catalog, Item
from .gateway import CallContext, Gateway
from .providers.base import ProviderError
from .telemetry import log_event


def _norm(text: str) -> str:
    text = text.lower().replace("ё", "е").replace("ʼ", "").replace("’", "").replace("'", "")
    return re.sub(r"[^\w\s]", " ", text)


def _grams(text: str, n: int = 3) -> Counter:
    out: Counter = Counter()
    for word in _norm(text).split():
        padded = f" {word} "
        for i in range(max(1, len(padded) - n + 1)):
            out[padded[i:i + n]] += 1
    return out


class LexicalIndex:
    def __init__(self, items: list[Item]) -> None:
        self.items = items
        self.docs = [_grams(f"{i.name} {i.description} {i.color}") for i in items]
        df: Counter = Counter()
        for doc in self.docs:
            df.update(doc.keys())
        n = len(items)
        self.idf = {g: math.log((1 + n) / (1 + c)) + 1 for g, c in df.items()}
        self.vectors = [self._vec(doc) for doc in self.docs]

    def _vec(self, grams: Counter) -> dict:
        vec = {g: c * self.idf.get(g, 1.0) for g, c in grams.items()}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        return {g: v / norm for g, v in vec.items()}

    def search(self, query: str) -> list[tuple[Item, float]]:
        q = self._vec(_grams(query))
        scored = []
        for item, vec in zip(self.items, self.vectors):
            scored.append((item, sum(w * vec.get(g, 0.0) for g, w in q.items())))
        scored.sort(key=lambda p: p[1], reverse=True)
        return scored


class EmbeddingIndex:
    def __init__(self, items: list[Item], gateway: Gateway, model_name: str, cache_path: str) -> None:
        self.items = items
        self.gateway = gateway
        self.model_name = model_name
        self.cache_path = Path(cache_path)
        self.vectors: list[list[float]] | None = None

    def _digest(self) -> str:
        payload = json.dumps([self.model_name] + [f"{i.sku}|{i.description}" for i in self.items], ensure_ascii=False)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def load(self, ctx: CallContext) -> None:
        if self.vectors is not None:
            return
        digest = self._digest()
        if self.cache_path.exists():
            try:
                data = json.loads(self.cache_path.read_text(encoding="utf-8"))
                if data.get("digest") == digest:
                    self.vectors = data["vectors"]
                    return
            except Exception:
                pass
        vectors = self.gateway.embed([f"{i.name}. {i.description}" for i in self.items], ctx)
        self.vectors = vectors
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(json.dumps({"digest": digest, "vectors": vectors}), encoding="utf-8")
        except Exception:
            pass

    def search(self, query: str, ctx: CallContext) -> list[tuple[Item, float]]:
        self.load(ctx)
        qv = self.gateway.embed([query], ctx)[0]
        scored = [(item, sum(a * b for a, b in zip(qv, vec))) for item, vec in zip(self.items, self.vectors)]
        scored.sort(key=lambda p: p[1], reverse=True)
        return scored


class Searcher:
    def __init__(self, catalog: Catalog, gateway: Gateway, settings) -> None:
        self.catalog = catalog
        self.gateway = gateway
        self.settings = settings
        self.lexical = LexicalIndex(catalog.items)
        self.embedding = None
        if gateway.embedder is not None:
            self.embedding = EmbeddingIndex(catalog.items, gateway, settings.embed_model,
                                            f"{settings.data_dir}/embeddings.json")

    def readiness(self) -> str:
        if self.gateway.embedder is None:
            return "lexical_only"
        if self.embedding and self.embedding.vectors is not None:
            return "embeddings_ready"
        return "embeddings_not_loaded"

    def search(self, query: str, ctx: CallContext) -> tuple[list[tuple[Item, float]], str]:
        if self.embedding is not None:
            try:
                return self.embedding.search(query, ctx), "embeddings"
            except ProviderError as exc:
                log_event("search_degraded", "WARNING", stage="search", kind=exc.kind, reason="embeddings_failed")
        return self.lexical.search(query), "lexical"
