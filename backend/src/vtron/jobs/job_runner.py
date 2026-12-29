"""Persistent SQLite job runner with atomic queue cap, kill-switch latch, and crash recovery."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from sqlalchemy import Engine, update
from sqlalchemy.orm import Session, sessionmaker

from vtron.browser.url_normalizer import strip_url_secrets
from vtron.clock import Clock
from vtron.db import repos
from vtron.db.models import Job
from vtron.errors import ErrorCode, VtronError
from vtron.logging import get_logger

logger = get_logger(__name__)

_CANCEL_AWAIT_TIMEOUT_S = 5.0


@dataclass(slots=True)
class JobControl:
    """Cooperative Pause/Cancel handle injected into background job coroutines."""

    job_id: str
    project_id: str
    pause_event: asyncio.Event = field(default_factory=asyncio.Event)
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    resume_gate: asyncio.Event = field(default_factory=asyncio.Event)

    def __post_init__(self) -> None:
        self.resume_gate.set()

    def request_pause(self) -> None:
        self.pause_event.set()
        self.resume_gate.clear()

    def request_resume(self) -> None:
        self.pause_event.clear()
        self.resume_gate.set()

    def request_cancel(self) -> None:
        self.cancel_event.set()
        self.resume_gate.set()


JobCoroutineFactory = Callable[[JobControl], Awaitable[None]]


def _scrub_json_urls(obj: object, redactor: Callable[[str], str] | None = None) -> object:
    if isinstance(obj, dict):
        return {
            str(k): _scrub_json_urls(v, redactor=redactor)
            for k, v in obj.items()
        }
    if isinstance(obj, list | tuple):
        return [_scrub_json_urls(item, redactor=redactor) for item in obj]
    if isinstance(obj, str):
        val = (
            strip_url_secrets(obj, scrubber=redactor)
            if obj.startswith(("http://", "https://"))
            else obj
        )
        return redactor(val) if redactor is not None else val
    return obj


class JobRunner:
    """Manages persistent SQLite jobs with BEGIN IMMEDIATE depth cap & kill-switch latch."""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        clock: Clock,
        engine: Engine | None = None,
        max_pending_jobs: int = 20,
        redactor: Callable[[str], str] | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._engine = engine
        self._clock = clock
        self._max_pending_jobs = max(1, max_pending_jobs)
        self._redactor = redactor
        self._controls: dict[str, JobControl] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._kill_switch_latched = False

    @property
    def kill_switch_latched(self) -> bool:
        return self._kill_switch_latched

    def assert_not_killed(self) -> None:
        if self._kill_switch_latched:
            raise VtronError(
                ErrorCode.BUDGET_EXHAUSTED,
                "Global kill switch is engaged; new exploration/probe runs are blocked.",
                "Call POST /api/system/kill-switch/reset once ready to resume operations.",
            )

    def reset_kill_switch(self) -> None:
        self._kill_switch_latched = False

    def _safe_err(self, text: str | None) -> str | None:
        if text is None:
            return None
        scrubbed = self._redactor(text) if self._redactor is not None else text
        return scrubbed[:500]

    def recover_orphaned(self) -> tuple[int, int]:
        """Startup crash recovery marking orphaned running/queued jobs & crawls cleanly."""
        now_iso = self._clock.now_iso()
        with self._session_factory() as session:
            jobs_n, crawls_n = repos.recover_orphaned_runs(session, now_iso)
            session.commit()
        if jobs_n or crawls_n:
            logger.warning(
                "crash_recovery_completed",
                interrupted_jobs=jobs_n,
                failed_crawls=crawls_n,
            )
        return jobs_n, crawls_n

    def enqueue(
        self,
        *,
        project_id: str,
        job_type: str,
        orchestrator_state: str,
        payload: dict[str, object],
        coro_factory: JobCoroutineFactory | None = None,
        job_id: str | None = None,
    ) -> str:
        """Persist a queued job atomically under BEGIN IMMEDIATE (counts queued + running)."""
        self.assert_not_killed()
        now_iso = self._clock.now_iso()
        jid = job_id if job_id is not None else str(uuid.uuid4())
        safe_payload_json = json.dumps(
            _scrub_json_urls(payload, redactor=self._redactor), separators=(",", ":")
        )

        if self._engine is not None:
            raw_conn = self._engine.raw_connection()
            try:
                dbapi_conn: sqlite3.Connection = raw_conn.driver_connection  # type: ignore[assignment]
                cur = dbapi_conn.cursor()
                try:
                    cur.execute("BEGIN IMMEDIATE")
                    row = cur.execute(
                        "SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running')"
                    ).fetchone()
                    active_count = int(row[0]) if row else 0
                    if active_count >= self._max_pending_jobs:
                        cur.execute("ROLLBACK")
                        raise VtronError(
                            ErrorCode.RATE_LIMIT_EXCEEDED,
                            f"Active/queued job limit reached "
                            f"({active_count}/{self._max_pending_jobs}).",
                            "Wait for active jobs to complete or cancel queued jobs.",
                        )
                    cur.execute(
                        """
                        INSERT INTO jobs (
                            id, project_id, job_type, orchestrator_state, status,
                            payload_json, checkpoint_json, heartbeat_at, attempts,
                            max_attempts, error_summary, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, 'queued', ?, '{}', ?, 0, 3, NULL, ?, ?)
                        """,
                        (
                            jid,
                            project_id,
                            job_type,
                            orchestrator_state,
                            safe_payload_json,
                            now_iso,
                            now_iso,
                            now_iso,
                        ),
                    )
                    cur.execute("COMMIT")
                except VtronError:
                    raise
                except Exception:
                    if dbapi_conn.in_transaction:
                        cur.execute("ROLLBACK")
                    raise
                finally:
                    cur.close()
            finally:
                raw_conn.close()
        else:
            with self._session_factory() as session:
                active_count = repos.count_active_runs(session)
                if active_count >= self._max_pending_jobs:
                    raise VtronError(
                        ErrorCode.RATE_LIMIT_EXCEEDED,
                        f"Active/queued job limit reached "
                        f"({active_count}/{self._max_pending_jobs}).",
                        "Wait for active jobs to complete or cancel queued jobs.",
                    )
                session.add(
                    Job(
                        id=jid,
                        project_id=project_id,
                        job_type=job_type,
                        orchestrator_state=orchestrator_state,
                        status="queued",
                        payload_json=safe_payload_json,
                        checkpoint_json="{}",
                        heartbeat_at=now_iso,
                        attempts=0,
                        max_attempts=3,
                        created_at=now_iso,
                        updated_at=now_iso,
                    )
                )
                session.commit()

        if coro_factory is not None:
            self.spawn(project_id=project_id, job_id=jid, coro_factory=coro_factory)
        return jid

    def spawn(
        self,
        *,
        project_id: str,
        job_id: str,
        coro_factory: JobCoroutineFactory,
    ) -> asyncio.Task[None]:
        ctrl = JobControl(job_id=job_id, project_id=project_id)
        self._controls[job_id] = ctrl

        async def _runner() -> None:
            now_iso = self._clock.now_iso()
            claimed = False
            with self._session_factory() as session:
                # Conditional atomic transition so duplicate spawns never race!
                res = session.execute(
                    update(Job)
                    .where(
                        Job.project_id == project_id,
                        Job.id == job_id,
                        Job.status.in_(("queued", "paused")),
                    )
                    .values(
                        status="running",
                        attempts=Job.attempts + 1,
                        heartbeat_at=now_iso,
                        updated_at=now_iso,
                    )
                )
                session.commit()
                claimed = int(res.rowcount or 0) == 1  # type: ignore[attr-defined]
            if not claimed:
                # Allow direct test/resume flows when caller pre-flipped status to running
                with self._session_factory() as session:
                    job = repos.get_job(session, project_id, job_id)
                    if job is None or job.status in {"cancelled", "completed", "failed"}:
                        return
            try:
                await coro_factory(ctrl)
            except asyncio.CancelledError:
                self.heartbeat(
                    project_id,
                    job_id,
                    status="cancelled",
                    error_summary="Cancelled.",
                )
                raise
            except Exception as exc:
                logger.warning("job_failed", job_id=job_id, error_type=type(exc).__name__)
                with self._session_factory() as session:
                    job = repos.get_job(session, project_id, job_id)
                    if job is not None and job.status in {"queued", "running", "paused"}:
                        job.status = "failed"
                        job.updated_at = self._clock.now_iso()
                        job.error_summary = self._safe_err(f"{type(exc).__name__}: {exc}")
                        session.commit()
            finally:
                self._controls.pop(job_id, None)
                self._tasks.pop(job_id, None)

        task = asyncio.create_task(_runner(), name=f"vtron-job-{job_id[:8]}")
        self._tasks[job_id] = task
        return task

    def heartbeat(
        self,
        project_id: str,
        job_id: str,
        *,
        status: str | None = None,
        orchestrator_state: str | None = None,
        checkpoint: dict[str, object] | None = None,
        error_summary: str | None = None,
    ) -> None:
        now_iso = self._clock.now_iso()
        with self._session_factory() as session:
            job = repos.get_job(session, project_id, job_id)
            if job is None:
                return
            job.heartbeat_at = now_iso
            job.updated_at = now_iso
            if status is not None:
                job.status = status
            if orchestrator_state is not None:
                job.orchestrator_state = orchestrator_state
            if checkpoint is not None:
                safe_cp = _scrub_json_urls(checkpoint, redactor=self._redactor)
                job.checkpoint_json = json.dumps(safe_cp, separators=(",", ":"))
            if error_summary is not None:
                job.error_summary = self._safe_err(error_summary)
            session.commit()

    def pause(self, project_id: str, job_id: str) -> bool:
        ctrl = self._controls.get(job_id)
        if ctrl is not None and ctrl.project_id == project_id:
            ctrl.request_pause()
        self.heartbeat(project_id, job_id, status="paused")
        return ctrl is not None

    def resume(self, project_id: str, job_id: str) -> bool:
        self.assert_not_killed()
        ctrl = self._controls.get(job_id)
        if ctrl is not None and ctrl.project_id == project_id:
            ctrl.request_resume()
            self.heartbeat(project_id, job_id, status="running")
            return True
        return False

    def cancel(self, project_id: str, job_id: str) -> bool:
        ctrl = self._controls.get(job_id)
        if ctrl is not None and ctrl.project_id == project_id:
            ctrl.request_cancel()
        task = self._tasks.get(job_id)
        if task is not None and not task.done():
            task.cancel()
        self.heartbeat(project_id, job_id, status="cancelled", error_summary="Cancelled by user.")
        return task is not None

    async def cancel_project(self, project_id: str) -> int:
        to_await: list[asyncio.Task[None]] = []
        for jid, ctrl in list(self._controls.items()):
            if ctrl.project_id == project_id:
                ctrl.request_cancel()
                task = self._tasks.get(jid)
                if task is not None and not task.done():
                    task.cancel()
                    to_await.append(task)
        if to_await:
            try:
                async with asyncio.timeout(_CANCEL_AWAIT_TIMEOUT_S):
                    await asyncio.gather(*to_await, return_exceptions=True)
            except TimeoutError:
                logger.warning("cancel_project_timeout", project_id=project_id)
        now_iso = self._clock.now_iso()
        with self._session_factory() as session:
            db_cancelled = repos.cancel_active_jobs_for_project(session, project_id, now_iso)
            repos.cancel_active_crawls_for_project(session, project_id, now_iso)
            session.commit()
        return max(len(to_await), db_cancelled)

    async def abort_all(self, *, latch: bool = False) -> int:
        """Kill switch hook: optionally latch, cancel & await active tasks, mark DB cancelled."""
        if latch:
            self._kill_switch_latched = True
        tasks = [t for t in self._tasks.values() if not t.done()]
        for ctrl in list(self._controls.values()):
            ctrl.request_cancel()
        for t in tasks:
            t.cancel()
        if tasks:
            try:
                async with asyncio.timeout(_CANCEL_AWAIT_TIMEOUT_S):
                    await asyncio.gather(*tasks, return_exceptions=True)
            except TimeoutError:
                logger.warning("abort_all_timeout", pending=len(tasks))
        now_iso = self._clock.now_iso()
        with self._session_factory() as session:
            db_cancelled = repos.cancel_all_active_jobs(session, now_iso)
            repos.cancel_all_active_crawls(session, now_iso)
            session.commit()
        return db_cancelled
