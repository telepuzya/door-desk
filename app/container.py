import time
from concurrent.futures import ThreadPoolExecutor

from .breaker import BreakerRegistry
from .budget import Budget
from .catalog import Catalog
from .embeddings import build_embedder
from .gateway import Gateway, Target
from .orchestration import Pipeline
from .providers.mock import MockProvider
from .providers.openai_compat import OpenAICompatProvider
from .providers.recorded import RecordedProvider
from .ratelimit import RateLimiter
from .search import Searcher
from .storage import Storage
from .telemetry import setup_logging


def build_targets(settings) -> list[Target]:
    if settings.llm_provider == "mock":
        provider = MockProvider(settings)
        return [Target("main", provider, "mock", provider.model)]
    if settings.llm_provider == "recorded":
        provider = RecordedProvider(settings)
        return [Target("main", provider, "recorded", settings.llm_model)]
    targets = [Target("main", OpenAICompatProvider(settings), "main", settings.llm_model)]
    if settings.llm_fallback_model:
        targets.append(Target("fallback", OpenAICompatProvider(settings, settings.llm_fallback_model), "fallback",
                              settings.llm_fallback_model))
    return targets


class Container:
    def __init__(self, settings) -> None:
        self.settings = settings
        setup_logging(settings.log_level, settings.log_file, settings.log_stdout)
        self.started = time.time()
        self.version = settings.resolved_version()
        self.storage = Storage(settings.database_path)
        self.budget = Budget(self.storage, settings.budget_daily_usd, settings.budget_utc_offset_hours)
        self.breakers = BreakerRegistry(settings)
        self.gateway = Gateway(settings, build_targets(settings), self.budget, self.breakers)
        self.gateway.embedder = build_embedder(settings)
        self.catalog = Catalog.load()
        self.searcher = Searcher(self.catalog, self.gateway, settings)
        self.pipeline = Pipeline.build(self.gateway, self.searcher, self.catalog)
        self.limiter = RateLimiter(settings.rate_limit_per_minute)
        self.executor = ThreadPoolExecutor(max_workers=max(1, settings.jobs_workers))
        self.cancels: dict = {}

    def shutdown(self) -> None:
        self.executor.shutdown(wait=False, cancel_futures=True)
