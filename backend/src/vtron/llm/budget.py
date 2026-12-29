"""Atomic SQLite BEGIN IMMEDIATE TokenBudgetMeter for per-run & global daily LLM caps."""

from __future__ import annotations

import math
import sqlite3
import uuid
from dataclasses import dataclass

from sqlalchemy import Engine

from vtron.clock import Clock
from vtron.errors import ErrorCode, VtronError
from vtron.llm.pricing import ModelPricing, compute_cost_usd, get_model_pricing

_DEFAULT_THOUGHT_HEADROOM_TOKENS = 512


def _require_finite_nonneg(value: float, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise VtronError(
            ErrorCode.SCHEMA_VALIDATION_FAILED,
            f"{label} must be a finite non-negative number.",
            retryable=False,
        )
    fval = float(value)
    if not math.isfinite(fval) or fval < 0.0:
        raise VtronError(
            ErrorCode.SCHEMA_VALIDATION_FAILED,
            f"{label} must be finite and >= 0 (got {value!r}).",
            retryable=False,
        )
    return fval


@dataclass(frozen=True, slots=True)
class BudgetReservation:
    reservation_id: str
    run_id: str | None
    model_id: str
    day_utc: str
    reserved_usd: float


class TokenBudgetMeter:
    """Thread-safe atomic reservation ledger preventing concurrent LLM budget overruns."""

    def __init__(
        self,
        engine: Engine,
        clock: Clock,
        *,
        pricing_registry: dict[str, ModelPricing],
        max_run_cost_usd: float,
        max_daily_cost_usd: float,
    ) -> None:
        self._engine = engine
        self._clock = clock
        self._pricing = pricing_registry
        self._max_run_cost_usd = _require_finite_nonneg(max_run_cost_usd, "max_run_cost_usd")
        self._max_daily_cost_usd = _require_finite_nonneg(max_daily_cost_usd, "max_daily_cost_usd")

    def estimate_worst_case_cost_usd(
        self,
        *,
        model_id: str,
        system_instruction: str,
        user_input: str,
        max_output_tokens: int,
        thought_token_headroom: int = _DEFAULT_THOUGHT_HEADROOM_TOKENS,
    ) -> float:
        """Estimate worst-case cost (UTF-8 bytes + thought headroom); fails closed if unknown."""
        get_model_pricing(model_id, registry=self._pricing)
        sys_bytes = len(system_instruction.encode("utf-8", errors="replace"))
        usr_bytes = len(user_input.encode("utf-8", errors="replace"))
        # Conservative upper bound: 1 token per UTF-8 byte + baseline overhead
        est_in = max(256, sys_bytes + usr_bytes)
        est_out = max(1, int(max_output_tokens)) + max(0, int(thought_token_headroom))
        return compute_cost_usd(
            model_id,
            input_tokens=est_in,
            output_tokens=est_out,
            registry=self._pricing,
        )

    def expire_stale_reservations(self) -> int:
        """Startup recovery: release orphaned 'reserved' rows left by a prior crash."""
        now_iso = self._clock.now_iso()
        raw_conn = self._engine.raw_connection()
        try:
            dbapi_conn: sqlite3.Connection = raw_conn.driver_connection  # type: ignore[assignment]
            cur = dbapi_conn.cursor()
            try:
                cur.execute("BEGIN IMMEDIATE")
                cur.execute(
                    """
                    UPDATE llm_budget_reservations
                    SET status = 'released', actual_usd = 0.0, updated_at = ?
                    WHERE status = 'reserved'
                    """,
                    (now_iso,),
                )
                count = int(cur.rowcount or 0)
                cur.execute("COMMIT")
                return count
            except Exception:
                if dbapi_conn.in_transaction:
                    cur.execute("ROLLBACK")
                raise
            finally:
                cur.close()
        finally:
            raw_conn.close()

    def reserve(
        self,
        *,
        project_id: str | None,
        run_id: str | None,
        model_id: str,
        estimated_cost_usd: float,
        requested_run_cap_usd: float | None = None,
    ) -> BudgetReservation:
        """Atomically reserve worst-case USD under SQLite BEGIN IMMEDIATE."""
        get_model_pricing(model_id, registry=self._pricing)
        est = _require_finite_nonneg(estimated_cost_usd, "estimated_cost_usd")

        effective_run_cap = self._max_run_cost_usd
        if requested_run_cap_usd is not None:
            req_cap = _require_finite_nonneg(requested_run_cap_usd, "requested_run_cap_usd")
            effective_run_cap = min(req_cap, self._max_run_cost_usd)

        now_iso = self._clock.now_iso()
        day_utc = now_iso[:10]
        res_id = str(uuid.uuid4())

        raw_conn = self._engine.raw_connection()
        try:
            dbapi_conn: sqlite3.Connection = raw_conn.driver_connection  # type: ignore[assignment]
            cur = dbapi_conn.cursor()
            try:
                cur.execute("BEGIN IMMEDIATE")
                day_res_row = cur.execute(
                    """
                    SELECT
                        COALESCE(SUM(CASE WHEN status = 'reserved'
                            THEN reserved_usd ELSE 0.0 END), 0.0),
                        COALESCE(SUM(CASE WHEN status = 'reconciled'
                            THEN COALESCE(actual_usd, 0.0) ELSE 0.0 END), 0.0)
                    FROM llm_budget_reservations
                    WHERE day_utc = ?
                    """,
                    (day_utc,),
                ).fetchone()
                day_reserved = float(day_res_row[0]) if day_res_row else 0.0
                day_reconciled = float(day_res_row[1]) if day_res_row else 0.0

                day_trace_row = cur.execute(
                    """
                    SELECT COALESCE(SUM(cost_usd), 0.0)
                    FROM trace_spans
                    WHERE started_at LIKE ?
                    """,
                    (f"{day_utc}%",),
                ).fetchone()
                day_trace = float(day_trace_row[0]) if day_trace_row else 0.0
                day_committed = max(day_reconciled, day_trace) + day_reserved

                if day_committed + est > self._max_daily_cost_usd + 1e-9:
                    cur.execute("ROLLBACK")
                    raise VtronError(
                        ErrorCode.BUDGET_EXHAUSTED,
                        f"Daily LLM budget cap (${self._max_daily_cost_usd:.2f}) would be exceeded "
                        f"(committed=${day_committed:.4f}, est=${est:.4f}).",
                        "Wait until the next UTC day or adjust VTRON_MAX_DAILY_COST_USD.",
                    )

                if run_id is not None:
                    run_row = cur.execute(
                        """
                        SELECT
                            COALESCE(SUM(CASE WHEN status = 'reserved'
                                THEN reserved_usd ELSE 0.0 END), 0.0),
                            COALESCE(SUM(CASE WHEN status = 'reconciled'
                                THEN COALESCE(actual_usd, 0.0) ELSE 0.0 END), 0.0)
                        FROM llm_budget_reservations
                        WHERE run_id = ?
                        """,
                        (run_id,),
                    ).fetchone()
                    run_committed = (float(run_row[0]) + float(run_row[1])) if run_row else 0.0
                    if run_committed + est > effective_run_cap + 1e-9:
                        cur.execute("ROLLBACK")
                        raise VtronError(
                            ErrorCode.BUDGET_EXHAUSTED,
                            f"Run LLM budget cap (${effective_run_cap:.2f}) would be exceeded "
                            f"(committed=${run_committed:.4f}, est=${est:.4f}).",
                            "Save partial results or raise max_run_cost_usd within ceiling.",
                        )

                cur.execute(
                    """
                    INSERT INTO llm_budget_reservations (
                        id, project_id, run_id, model_id, day_utc,
                        reserved_usd, actual_usd, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, NULL, 'reserved', ?, ?)
                    """,
                    (res_id, project_id, run_id, model_id, day_utc, est, now_iso, now_iso),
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

        return BudgetReservation(
            reservation_id=res_id,
            run_id=run_id,
            model_id=model_id,
            day_utc=day_utc,
            reserved_usd=est,
        )

    def reconcile(
        self,
        reservation: BudgetReservation,
        *,
        actual_cost_usd: float,
        project_id: str | None = None,
        agent_id: str | None = None,
        prompt_version: str | None = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
        latency_ms: int = 0,
        requested_run_cap_usd: float | None = None,
    ) -> None:
        """Finalize reservation with actual cost; inserts trace_spans ONLY if rowcount == 1."""
        actual = _require_finite_nonneg(actual_cost_usd, "actual_cost_usd")
        now_iso = self._clock.now_iso()
        span_id = str(uuid.uuid4())
        trace_id = str(uuid.uuid4())
        effective_run_cap = self._max_run_cost_usd
        if requested_run_cap_usd is not None:
            req_cap = _require_finite_nonneg(requested_run_cap_usd, "requested_run_cap_usd")
            effective_run_cap = min(req_cap, self._max_run_cost_usd)

        raw_conn = self._engine.raw_connection()
        try:
            dbapi_conn: sqlite3.Connection = raw_conn.driver_connection  # type: ignore[assignment]
            cur = dbapi_conn.cursor()
            try:
                cur.execute("BEGIN IMMEDIATE")
                cur.execute(
                    """
                    UPDATE llm_budget_reservations
                    SET status = 'reconciled', actual_usd = ?, updated_at = ?
                    WHERE id = ? AND status = 'reserved'
                    """,
                    (actual, now_iso, reservation.reservation_id),
                )
                if cur.rowcount != 1:
                    cur.execute("ROLLBACK")
                    return
                cur.execute(
                    """
                    INSERT INTO trace_spans (
                        id, project_id, trace_id, span_id, parent_span_id,
                        name, agent_id, model_name, prompt_version,
                        input_tokens, output_tokens, cost_usd, latency_ms,
                        status, error_code, attributes_redacted_json, started_at
                    ) VALUES (?, ?, ?, ?, NULL, 'llm.call', ?, ?, ?, ?, ?, ?, ?, 'ok', NULL, ?, ?)
                    """,
                    (
                        span_id,
                        project_id,
                        trace_id,
                        uuid.uuid4().hex[:16],
                        agent_id,
                        reservation.model_id,
                        prompt_version,
                        max(0, input_tokens),
                        max(0, output_tokens),
                        actual,
                        max(0, latency_ms),
                        f'{{"reservation_id":"{reservation.reservation_id}"}}',
                        now_iso,
                    ),
                )
                run_over = False
                if reservation.run_id is not None:
                    rrow = cur.execute(
                        """
                        SELECT COALESCE(SUM(actual_usd), 0.0)
                        FROM llm_budget_reservations
                        WHERE run_id = ? AND status = 'reconciled'
                        """,
                        (reservation.run_id,),
                    ).fetchone()
                    if rrow and float(rrow[0]) > effective_run_cap + 1e-9:
                        run_over = True
                cur.execute("COMMIT")
            except Exception:
                if dbapi_conn.in_transaction:
                    cur.execute("ROLLBACK")
                raise
            finally:
                cur.close()
        finally:
            raw_conn.close()

        if run_over:
            raise VtronError(
                ErrorCode.BUDGET_EXHAUSTED,
                f"Run LLM spend exceeded cap (${effective_run_cap:.2f}) after reconciliation.",
                "Stop further LLM calls for this run and save partial results.",
            )

    def release(self, reservation: BudgetReservation) -> None:
        """Release an unused reservation when the LLM provider call failed without billing."""
        now_iso = self._clock.now_iso()
        raw_conn = self._engine.raw_connection()
        try:
            dbapi_conn: sqlite3.Connection = raw_conn.driver_connection  # type: ignore[assignment]
            cur = dbapi_conn.cursor()
            try:
                cur.execute("BEGIN IMMEDIATE")
                cur.execute(
                    """
                    UPDATE llm_budget_reservations
                    SET status = 'released', actual_usd = 0.0, updated_at = ?
                    WHERE id = ? AND status = 'reserved'
                    """,
                    (now_iso, reservation.reservation_id),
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
