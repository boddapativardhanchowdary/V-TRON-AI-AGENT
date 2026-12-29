"""Immutable BEGIN IMMEDIATE SHA-256 hash-chained audit trail writer & verifier."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine

from vtron.clock import Clock
from vtron.schemas.enums import AuditDecision
from vtron.security.sanitizer import scrub_url_for_audit

GENESIS_PREV_HASH = "0" * 64


def compute_event_hash(
    *,
    seq: int,
    prev_hash: str,
    created_at: str,
    project_id: str | None,
    actor: str,
    event_type: str,
    target_ref: str | None,
    decision: str,
    metadata_redacted_json: str,
) -> str:
    """Compute SHA-256 over canonical JSON array matching docs/architecture.md §7.5."""
    canonical = json.dumps(
        [
            seq,
            prev_hash,
            created_at,
            project_id,
            actor,
            event_type,
            target_ref,
            decision,
            metadata_redacted_json,
        ],
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


@dataclass(frozen=True, slots=True)
class AuditVerification:
    valid: bool
    total_events: int
    checked_events: int
    first_bad_seq: int | None
    reason: str | None
    tip_hash: str


@dataclass(frozen=True, slots=True)
class AuditAnchor:
    tip_seq: int
    tip_hash: str
    total_events: int
    exported_at: str


class AuditLogger:
    """Thread-safe serialized append-only audit logger using SQLite BEGIN IMMEDIATE."""

    def __init__(
        self,
        engine: Engine,
        clock: Clock,
        *,
        redactor: Callable[[str], str] | None = None,
    ) -> None:
        self._engine = engine
        self._clock = clock
        self._redactor = redactor

    def set_redactor(self, redactor: Callable[[str], str] | None) -> None:
        self._redactor = redactor

    def _scrub_str(self, value: str | None) -> str | None:
        if value is None:
            return None
        return self._redactor(value) if self._redactor is not None else value

    def _scrub_metadata(self, metadata: dict[str, Any] | None) -> str:
        raw_json = json.dumps(metadata or {}, separators=(",", ":"), sort_keys=True)
        return self._redactor(raw_json) if self._redactor is not None else raw_json

    def append(
        self,
        *,
        project_id: str | None,
        actor: str,
        event_type: str,
        decision: AuditDecision,
        target_ref: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        event_id = str(uuid.uuid4())
        created_at = self._clock.now_iso()
        safe_target = self._scrub_str(scrub_url_for_audit(target_ref))
        meta_json = self._scrub_metadata(metadata)

        raw_conn = self._engine.raw_connection()
        try:
            dbapi_conn: sqlite3.Connection = raw_conn.driver_connection  # type: ignore[assignment]
            cur = dbapi_conn.cursor()
            try:
                cur.execute("BEGIN IMMEDIATE")
                row = cur.execute(
                    "SELECT seq, event_hash FROM audit_events ORDER BY seq DESC LIMIT 1"
                ).fetchone()
                if row is None:
                    next_seq = 1
                    prev_hash = GENESIS_PREV_HASH
                else:
                    next_seq = int(row[0]) + 1
                    prev_hash = str(row[1])

                # Also account for sqlite_sequence if higher (e.g., future gaps)
                seq_row = cur.execute(
                    "SELECT seq FROM sqlite_sequence WHERE name = 'audit_events'"
                ).fetchone()
                if seq_row is not None and int(seq_row[0]) + 1 > next_seq:
                    next_seq = int(seq_row[0]) + 1

                ev_hash = compute_event_hash(
                    seq=next_seq,
                    prev_hash=prev_hash,
                    created_at=created_at,
                    project_id=project_id,
                    actor=actor,
                    event_type=event_type,
                    target_ref=safe_target,
                    decision=decision.value,
                    metadata_redacted_json=meta_json,
                )
                cur.execute(
                    """
                    INSERT INTO audit_events (
                        seq, id, project_id, actor, event_type, target_ref,
                        decision, metadata_redacted_json, created_at, prev_hash, event_hash
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        next_seq,
                        event_id,
                        project_id,
                        actor,
                        event_type,
                        safe_target,
                        decision.value,
                        meta_json,
                        created_at,
                        prev_hash,
                        ev_hash,
                    ),
                )
                cur.execute("COMMIT")
            except Exception:
                if dbapi_conn.in_transaction:
                    cur.execute("ROLLBACK")
                raise
            finally:
                cur.close()
        finally:
            raw_conn.close()
        return event_id

    def verify_chain(self) -> AuditVerification:
        """Recompute and verify every link in audit_events from genesis to tip."""
        raw_conn = self._engine.raw_connection()
        try:
            dbapi_conn: sqlite3.Connection = raw_conn.driver_connection  # type: ignore[assignment]
            rows = dbapi_conn.execute(
                """
                SELECT seq, prev_hash, created_at, project_id, actor, event_type,
                       target_ref, decision, metadata_redacted_json, event_hash
                FROM audit_events
                ORDER BY seq ASC
                """
            ).fetchall()
        finally:
            raw_conn.close()

        expected_prev = GENESIS_PREV_HASH
        checked = 0
        tip_hash = GENESIS_PREV_HASH
        for row in rows:
            (
                seq,
                prev_hash,
                created_at,
                project_id,
                actor,
                event_type,
                target_ref,
                decision,
                meta_json,
                stored_hash,
            ) = row
            if prev_hash != expected_prev:
                return AuditVerification(
                    valid=False,
                    total_events=len(rows),
                    checked_events=checked,
                    first_bad_seq=int(seq),
                    reason="prev_hash chain mismatch",
                    tip_hash=expected_prev,
                )
            recomputed = compute_event_hash(
                seq=int(seq),
                prev_hash=str(prev_hash),
                created_at=str(created_at),
                project_id=str(project_id) if project_id is not None else None,
                actor=str(actor),
                event_type=str(event_type),
                target_ref=str(target_ref) if target_ref is not None else None,
                decision=str(decision),
                metadata_redacted_json=str(meta_json),
            )
            if stored_hash != recomputed:
                return AuditVerification(
                    valid=False,
                    total_events=len(rows),
                    checked_events=checked,
                    first_bad_seq=int(seq),
                    reason="event_hash tamper detected",
                    tip_hash=expected_prev,
                )
            expected_prev = str(stored_hash)
            tip_hash = expected_prev
            checked += 1

        return AuditVerification(
            valid=True,
            total_events=len(rows),
            checked_events=checked,
            first_bad_seq=None,
            reason=None,
            tip_hash=tip_hash,
        )

    def export_anchor(self) -> AuditAnchor:
        raw_conn = self._engine.raw_connection()
        try:
            dbapi_conn: sqlite3.Connection = raw_conn.driver_connection  # type: ignore[assignment]
            row = dbapi_conn.execute(
                "SELECT seq, event_hash FROM audit_events ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            total_row = dbapi_conn.execute("SELECT COUNT(*) FROM audit_events").fetchone()
        finally:
            raw_conn.close()
        total = int(total_row[0]) if total_row else 0
        if row is None:
            return AuditAnchor(
                tip_seq=0,
                tip_hash=GENESIS_PREV_HASH,
                total_events=0,
                exported_at=self._clock.now_iso(),
            )
        return AuditAnchor(
            tip_seq=int(row[0]),
            tip_hash=str(row[1]),
            total_events=total,
            exported_at=self._clock.now_iso(),
        )
