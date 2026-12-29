"""Per-project and global asyncio SSE hub with 500-event ring buffer and replay."""

from __future__ import annotations

import asyncio
import json
import time
from collections import deque
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass

from vtron.clock import Clock
from vtron.errors import ErrorCode, VtronError
from vtron.schemas.enums import SseEventType
from vtron.schemas.events import LiveEvent

RING_BUFFER_SIZE = 500
MAX_SSE_EVENT_BYTES = 16 * 1024
PING_INTERVAL_S = 15.0
SUBSCRIBER_QUEUE_MAX = 256
MAX_CONCURRENT_SUBSCRIBERS = 16
GLOBAL_SCOPE = "__global__"


@dataclass(eq=False, slots=True)
class _Subscriber:
    scope: str
    queue: asyncio.Queue[LiveEvent]


def format_sse_frame(event: LiveEvent) -> str:
    """Format a LiveEvent into canonical SSE text frame with id + event + data lines."""
    data_str = event.model_dump_json()
    return f"id: {event.event_id}\nevent: {event.event_type.value}\ndata: {data_str}\n\n"


class SseHub:
    """In-memory project-isolated SSE pub/sub hub supporting Last-Event-ID replay."""

    def __init__(
        self,
        clock: Clock,
        *,
        ring_size: int = RING_BUFFER_SIZE,
        ping_interval_s: float = PING_INTERVAL_S,
        max_subscribers: int = MAX_CONCURRENT_SUBSCRIBERS,
        redactor: Callable[[str], str] | None = None,
    ) -> None:
        self._clock = clock
        self._ring_size = max(10, ring_size)
        self._ping_interval_s = max(0.5, ping_interval_s)
        self._max_subscribers = max(1, max_subscribers)
        self._redactor = redactor
        self._seq = 0
        self._rings: dict[str, deque[LiveEvent]] = {}
        self._subscribers: dict[str, set[_Subscriber]] = {}

    def drop_scope(self, project_id: str) -> None:
        """Evict buffered events and active subscriber references for a deleted project."""
        self._rings.pop(project_id, None)
        self._subscribers.pop(project_id, None)

    def active_subscriber_count(self) -> int:
        return sum(len(s) for s in self._subscribers.values())

    def check_subscriber_capacity(self) -> None:
        if self.active_subscriber_count() >= self._max_subscribers:
            raise VtronError(
                ErrorCode.RATE_LIMIT_EXCEEDED,
                f"SSE subscriber limit ({self._max_subscribers}) reached.",
                "Close idle browser tabs before opening another live stream.",
            )

    def _next_event_id(self) -> str:
        self._seq += 1
        return f"{int(time.time() * 1000)}-{self._seq}"

    def _sanitize_payload(self, payload: dict[str, object]) -> dict[str, object]:
        raw = json.dumps(payload, separators=(",", ":"), default=str)
        scrubbed = self._redactor(raw) if self._redactor is not None else raw
        if len(scrubbed.encode("utf-8")) > MAX_SSE_EVENT_BYTES:
            return {
                "truncated": True,
                "preview": scrubbed[:2000],
            }
        parsed = json.loads(scrubbed)
        return parsed if isinstance(parsed, dict) else {"value": str(parsed)}

    def publish(
        self,
        *,
        event_type: SseEventType,
        project_id: str | None,
        payload: dict[str, object],
        execution_run_id: str | None = None,
        crawl_session_id: str | None = None,
    ) -> LiveEvent:
        event = LiveEvent(
            event_id=self._next_event_id(),
            event_type=event_type,
            project_id=project_id,
            execution_run_id=execution_run_id,
            crawl_session_id=crawl_session_id,
            timestamp=self._clock.now_iso(),
            payload=self._sanitize_payload(payload),
        )
        scopes = [GLOBAL_SCOPE]
        if project_id is not None:
            scopes.append(project_id)

        for scope in scopes:
            ring = self._rings.get(scope)
            if ring is None:
                ring = deque(maxlen=self._ring_size)
                self._rings[scope] = ring
            ring.append(event)

            subs = list(self._subscribers.get(scope, ()))
            for sub in subs:
                if sub.queue.full():
                    try:
                        sub.queue.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                try:
                    sub.queue.put_nowait(event)
                except asyncio.QueueFull:
                    pass
        return event

    def replay_since(self, scope: str, last_event_id: str | None) -> list[LiveEvent]:
        """Return buffered events strictly after last_event_id within the authorized scope."""
        ring = self._rings.get(scope)
        if not ring or not last_event_id:
            return []
        events = list(ring)
        for idx, ev in enumerate(events):
            if ev.event_id == last_event_id:
                return events[idx + 1 :]
        # If ID is older than ring retention or unknown, return empty or most recent?
        # Returning nothing prevents replaying wrong-scope IDs!
        return []

    async def subscribe(
        self,
        *,
        project_id: str | None,
        last_event_id: str | None = None,
        max_events: int | None = None,
    ) -> AsyncIterator[str]:
        """Async generator yielding SSE frames with Last-Event-ID replay and periodic pings."""
        scope = project_id if project_id is not None else GLOBAL_SCOPE
        sub = _Subscriber(scope=scope, queue=asyncio.Queue(maxsize=SUBSCRIBER_QUEUE_MAX))
        self._subscribers.setdefault(scope, set()).add(sub)
        emitted = 0
        try:
            for ev in self.replay_since(scope, last_event_id):
                yield format_sse_frame(ev)
                emitted += 1
                if max_events is not None and emitted >= max_events:
                    return

            while True:
                try:
                    ev = await asyncio.wait_for(sub.queue.get(), timeout=self._ping_interval_s)
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                yield format_sse_frame(ev)
                emitted += 1
                if max_events is not None and emitted >= max_events:
                    return
        finally:
            subs = self._subscribers.get(scope)
            if subs is not None:
                subs.discard(sub)
                if not subs:
                    self._subscribers.pop(scope, None)
