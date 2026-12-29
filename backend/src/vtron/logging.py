"""Structured JSON logging with mandatory secret redaction."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Mapping, MutableMapping
from typing import Any

import structlog

_SENSITIVE_KEY_PARTS = (
    "authorization",
    "cookie",
    "set-cookie",
    "proxy-authorization",
    "password",
    "secret",
    "token",
    "api_key",
    "apikey",
    "master_key",
    "csrf",
    "credential",
    "private_key",
)

_BEARER_RE = re.compile(r"(?i)(bearer|basic)\s+[A-Za-z0-9._~+/=-]{6,}")
_SK_RE = re.compile(r"(?i)(AIza[0-9A-Za-z_-]{20,}|vtron_[A-Za-z0-9_-]{16,})")

_runtime_redactor: Callable[[str], str] | None = None


def set_runtime_redactor(fn: Callable[[str], str] | None) -> None:
    """Register an active-secret scrubbing callback (wired from DataSanitizer)."""
    global _runtime_redactor
    _runtime_redactor = fn


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(part in lowered for part in _SENSITIVE_KEY_PARTS)


def _scrub_value(value: Any) -> Any:
    if isinstance(value, str):
        out = _BEARER_RE.sub(r"\1 [REDACTED]", value)
        out = _SK_RE.sub("[REDACTED]", out)
        if _runtime_redactor is not None:
            out = _runtime_redactor(out)
        return out
    if isinstance(value, Mapping):
        return {
            str(k): "[REDACTED]" if _is_sensitive_key(str(k)) else _scrub_value(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_scrub_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_scrub_value(item) for item in value)
    return value


def redact_secrets_processor(
    _logger: Any,
    _method_name: str,
    event_dict: MutableMapping[str, Any],
) -> MutableMapping[str, Any]:
    """structlog processor redacting sensitive keys and bearer/API-key patterns."""
    cleaned: dict[str, Any] = {}
    for key, val in event_dict.items():
        if key in {"event", "level", "timestamp", "logger"}:
            cleaned[key] = _scrub_value(val) if key == "event" else val
        elif _is_sensitive_key(key):
            cleaned[key] = "[REDACTED]"
        else:
            cleaned[key] = _scrub_value(val)
    return cleaned


def configure_logging(level: str = "INFO") -> None:
    """Configure structlog to emit redacted single-line JSON logs."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(level=numeric_level, format="%(message)s")
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            redact_secrets_processor,
            structlog.processors.JSONRenderer(),
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> Any:
    return structlog.get_logger(name)
