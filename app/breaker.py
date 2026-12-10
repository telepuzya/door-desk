import threading
import time

from .telemetry import log_event


class Breaker:
    def __init__(self, name: str, threshold: int, window_s: float, open_s: float) -> None:
        self.name = name
        self.threshold = threshold
        self.window_s = window_s
        self.open_s = open_s
        self._failures: list[float] = []
        self._opened_at: float | None = None
        self._probing = False
        self._since = time.time()
        self._lock = threading.Lock()

    @property
    def state(self) -> str:
        with self._lock:
            return self._state()

    def _state(self) -> str:
        if self._opened_at is None:
            return "closed"
        if time.monotonic() - self._opened_at >= self.open_s:
            return "half_open"
        return "open"

    def allow(self) -> bool:
        with self._lock:
            state = self._state()
            if state == "closed":
                return True
            if state == "half_open" and not self._probing:
                self._probing = True
                return True
            return False

    def success(self) -> None:
        with self._lock:
            was_open = self._opened_at is not None
            self._failures.clear()
            self._opened_at = None
            self._probing = False
            if was_open:
                self._since = time.time()
        if was_open:
            log_event("breaker_closed", "WARNING", target=self.name, breaker="closed")

    def failure(self) -> None:
        opened = False
        with self._lock:
            now = time.monotonic()
            self._failures = [t for t in self._failures if now - t < self.window_s]
            self._failures.append(now)
            if self._probing or len(self._failures) >= self.threshold:
                if self._opened_at is None or self._probing:
                    opened = True
                self._opened_at = now
                self._probing = False
                self._since = time.time()
        if opened:
            log_event("breaker_opened", "WARNING", target=self.name, breaker="open")

    def snapshot(self) -> dict:
        return {"state": self.state, "since": int(self._since)}


class BreakerRegistry:
    def __init__(self, settings) -> None:
        self.settings = settings
        self._items: dict[str, Breaker] = {}
        self._lock = threading.Lock()

    def get(self, name: str) -> Breaker:
        with self._lock:
            if name not in self._items:
                s = self.settings
                self._items[name] = Breaker(name, s.breaker_threshold, s.breaker_window_s, s.breaker_open_s)
            return self._items[name]

    def snapshot(self) -> dict:
        with self._lock:
            return {name: b.snapshot() for name, b in self._items.items()}
