"""SSE Live Execution Event contracts."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from vtron.schemas.enums import SseEventType


class LiveEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str
    event_type: SseEventType
    project_id: str | None
    execution_run_id: str | None = None
    crawl_session_id: str | None = None
    timestamp: str
    payload: dict[str, object]
