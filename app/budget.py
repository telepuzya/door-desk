import time

from .errors import AppError


class Budget:
    def __init__(self, storage, limit_usd: float, utc_offset_hours: int) -> None:
        self.storage = storage
        self.limit = limit_usd
        self.offset = utc_offset_hours

    def _local(self) -> time.struct_time:
        return time.gmtime(time.time() + self.offset * 3600)

    def day(self) -> str:
        return time.strftime("%Y-%m-%d", self._local())

    def seconds_to_reset(self) -> float:
        lt = self._local()
        return float(86400 - (lt.tm_hour * 3600 + lt.tm_min * 60 + lt.tm_sec))

    def spent(self) -> float:
        return self.storage.budget_get(self.day())

    def check(self) -> None:
        if self.limit >= 0 and self.spent() >= self.limit:
            raise AppError("budget", retry_after=self.seconds_to_reset())

    def add(self, usd: float) -> float:
        if usd <= 0:
            return self.spent()
        return self.storage.budget_add(self.day(), usd)
