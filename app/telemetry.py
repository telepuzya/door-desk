import contextvars
import json
import logging
import re
import sys
import time
import uuid
from logging.handlers import RotatingFileHandler
from pathlib import Path

request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")

ALLOWED = frozenset({
    "ts", "level", "event", "request_id", "lead_id", "stage", "provider", "model", "template", "schema",
    "attempt", "duration_ms", "status", "kind", "cached", "provider_kind", "tokens_in", "tokens_out",
    "cost_usd", "retryable", "breaker", "target", "search_mode", "candidates", "checks", "problems",
    "retry_after", "path", "method", "http_status", "calls", "reason", "mode", "version", "wait_ms",
    "usage_estimated",
})

SECRET_PATTERNS = [re.compile(r"AIza[0-9A-Za-z_\-]{10,}"), re.compile(r"sk-[0-9A-Za-z_\-]{10,}"),
                   re.compile(r"AQ\.[0-9A-Za-z_\-]{10,}"), re.compile(r"ghp_[0-9A-Za-z]{10,}")]


def new_request_id() -> str:
    return uuid.uuid4().hex[:12]


def mask(value):
    if isinstance(value, str):
        for pattern in SECRET_PATTERNS:
            value = pattern.sub("***", value)
    return value


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)),
                "level": record.levelname, "event": record.getMessage(), "request_id": request_id_var.get()}
        extra = getattr(record, "fields", {})
        for key, value in extra.items():
            if key in ALLOWED:
                data[key] = mask(value)
        return json.dumps(data, ensure_ascii=False, default=str)


_logger = logging.getLogger("door")


def setup_logging(level: str, log_file: str, to_stdout: bool) -> None:
    _logger.handlers.clear()
    _logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    _logger.propagate = False
    formatter = JsonFormatter()
    if to_stdout:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(formatter)
        _logger.addHandler(handler)
    if log_file:
        Path(log_file).parent.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(log_file, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        file_handler.setFormatter(formatter)
        _logger.addHandler(file_handler)


def log_event(event: str, level: str = "INFO", **fields) -> None:
    _logger.log(getattr(logging, level, logging.INFO), event, extra={"fields": fields})
