"""Injectable UTC Clock seam and strict ISO-8601 UTC normalization."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Protocol


def ensure_utc(dt: datetime) -> datetime:
    """Require timezone-aware datetime and normalize it to UTC."""
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("Timestamp must be timezone-aware (UTC ISO-8601).")
    return dt.astimezone(UTC)


def format_utc_iso(dt: datetime) -> str:
    """Format a timezone-aware datetime as canonical SQLite-safe UTC ISO-8601."""
    utc_dt = ensure_utc(dt)
    millis = utc_dt.microsecond // 1000
    return utc_dt.strftime(f"%Y-%m-%dT%H:%M:%S.{millis:03d}Z")


def parse_utc_iso(raw: str) -> datetime:
    """Parse an ISO-8601 timestamp requiring an explicit UTC/offset suffix."""
    text = raw.strip()
    if not text:
        raise ValueError("Timestamp string cannot be empty.")
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    return ensure_utc(parsed)


def normalize_utc_iso(raw: str) -> str:
    """Parse and re-emit canonical UTC ISO-8601 string for SQLite julianday() safety."""
    return format_utc_iso(parse_utc_iso(raw))


class Clock(Protocol):
    """Clock abstraction allowing deterministic expiry and audit tests."""

    def now(self) -> datetime: ...

    def now_iso(self) -> str: ...


class SystemClock:
    """Real UTC system clock."""

    def now(self) -> datetime:
        return datetime.now(UTC)

    def now_iso(self) -> str:
        return format_utc_iso(self.now())


class FakeClock:
    """Mutable deterministic UTC clock for unit and security tests."""

    def __init__(self, initial: datetime | None = None) -> None:
        self._current = ensure_utc(initial) if initial is not None else datetime(
            2026, 12, 29, 6, 0, 0, tzinfo=UTC
        )

    def now(self) -> datetime:
        return self._current

    def now_iso(self) -> str:
        return format_utc_iso(self._current)

    def advance(self, delta: timedelta) -> datetime:
        self._current = self._current + delta
        return self._current

    def set(self, dt: datetime) -> None:
        self._current = ensure_utc(dt)
