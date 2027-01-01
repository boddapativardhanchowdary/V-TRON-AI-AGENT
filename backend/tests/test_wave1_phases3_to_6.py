"""Comprehensive Wave 1 test suite covering Migration 0003 and Phases 3, 4, 5, and 6."""

from __future__ import annotations

import asyncio
import sqlite3
import sys
import time
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from vtron.agents.test_case_generation import compute_dedup_hash, token_jaccard_similarity
from vtron.agents.test_execution import (
    enforce_pass_assertion_invariant,
    validate_synthetic_upload_fixture,
)
from vtron.browser.engine_pool import resolve_browser_channel
from vtron.clock import FakeClock, format_utc_iso
from vtron.config import Settings
from vtron.db.engine import create_session_factory, create_vtron_engine, run_alembic_upgrade
from vtron.db.models import (
    ApprovalRequest,
    DbConnection,
    Environment,
    KnowledgeMap,
    LlmBudgetReservation,
    Module,
    PageNode,
    Project,
    VcsWebhookConfig,
)
from vtron.db.models import TestApproval as _TestApproval
from vtron.db.models import TestCase as _TestCase
from vtron.db.sql_ast_guard import validate_and_bound_readonly_sql
from vtron.db.sqlite_ro_worker import run_sqlite_worker_subprocess, validate_sqlite_db_path
from vtron.errors import ErrorCode, VtronError
from vtron.llm.mock_replay import MockReplayProvider
from vtron.schemas.enums import ApprovalRequestType, EnvironmentType, ExecutionStatus
from vtron.schemas.wave1 import AssertionSpec
from vtron.schemas.wave1 import TestStepSpec as _TestStepSpec
from vtron.security.action_safety_gate import (
    ActionContext,
    ActionSafetyGate,
    compute_payload_sha256,
    create_bound_approval_request,
    issue_approval_token_on_human_decision,
)
from vtron.security.artifact_store import detect_safe_raster_mime
from vtron.security.ssrf_guard import CanonicalOrigin, SSRFGuard

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


def _has_usable_browser() -> bool:
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            resolve_browser_channel(pw)
        return True
    except Exception:
        return False


_BROWSER_AVAILABLE = _has_usable_browser()


def _wait_for_crawl(
    client: TestClient,
    headers: dict[str, str],
    project_id: str,
    session_id: str,
    targets: set[str],
    *,
    timeout_s: float = 45.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        r = client.get(
            f"/api/projects/{project_id}/crawl-sessions/{session_id}",
            headers=headers,
        )
        assert r.status_code == 200
        last = r.json()
        if last["status"] in targets:
            return last
        time.sleep(0.2)
    raise AssertionError(f"Crawl {session_id} timed out; last={last}")


def _seed_project_env_kmap_mod(
    session_factory: Any,
    now_iso: str,
) -> tuple[str, str, str, str, str]:
    """Create two projects (A and B) to verify composite FK cross-project isolation."""
    pid_a, env_a, km_a, mod_a = (str(uuid.uuid4()) for _ in range(4))
    pid_b, env_b, km_b, mod_b = (str(uuid.uuid4()) for _ in range(4))
    with session_factory() as s:
        for pid, slug, eid, kid, mid in (
            (pid_a, f"pa-{pid_a[:6]}", env_a, km_a, mod_a),
            (pid_b, f"pb-{pid_b[:6]}", env_b, km_b, mod_b),
        ):
            s.add(
                Project(
                    id=pid,
                    slug=slug,
                    name=slug,
                    created_at=now_iso,
                    updated_at=now_iso,
                )
            )
            s.flush()
            s.add(
                Environment(
                    id=eid,
                    project_id=pid,
                    name="local",
                    env_type="local",
                    base_url="http://127.0.0.1:9000",
                    created_at=now_iso,
                    updated_at=now_iso,
                )
            )
            s.flush()
            s.add(
                KnowledgeMap(
                    id=kid,
                    project_id=pid,
                    environment_id=eid,
                    version=1,
                    is_latest=1,
                    created_at=now_iso,
                )
            )
            s.flush()
            s.add(
                Module(
                    id=mid,
                    project_id=pid,
                    knowledge_map_id=kid,
                    module_code="MOD-HOME",
                    name="Home",
                    created_at=now_iso,
                )
            )
            s.flush()
        s.commit()
    return pid_a, env_a, km_a, mod_a, mod_b


# ---------------------------------------------------------------------------
# 1. Migration 0003, composite FKs, CHECK constraints & delete_project cleanup
# ---------------------------------------------------------------------------


def test_migration_0003_constraints_and_composite_fks(tmp_path: Path) -> None:
    db_path = tmp_path / "m0003.db"
    run_alembic_upgrade(db_path)
    engine = create_vtron_engine(db_path)
    sf = create_session_factory(engine)
    now_iso = FakeClock().now_iso()

    pid_a, env_a, _km_a, mod_a, mod_b = _seed_project_env_kmap_mod(sf, now_iso)

    # Cross-project composite FK rejected: project A test_case referencing project B module
    with pytest.raises(IntegrityError):
        with sf() as s:
            s.add(
                _TestCase(
                    id=str(uuid.uuid4()),
                    project_id=pid_a,
                    module_id=mod_b,
                    tc_code="TC-BAD-001",
                    scenario_title="Cross-tenant splice",
                    description="Should fail composite FK",
                    steps_json="[]",
                    expected_result="Fail",
                    dedup_hash="abc",
                    created_at=now_iso,
                    updated_at=now_iso,
                )
            )
            s.commit()

    # Valid test case in project A
    tc_id = str(uuid.uuid4())
    with sf() as s:
        s.add(
            _TestCase(
                id=tc_id,
                project_id=pid_a,
                module_id=mod_a,
                tc_code="TC-OK-001",
                scenario_title="Valid case",
                description="Valid test case",
                steps_json="[]",
                expected_result="OK",
                dedup_hash="def",
                created_at=now_iso,
                updated_at=now_iso,
            )
        )
        s.commit()

    # test_approvals CHECK rejects agent:*, system, and blank reviewers
    for bad_reviewer in ("agent:test_case_generation_agent", "system", "", "   "):
        with pytest.raises(IntegrityError):
            with sf() as s:
                s.add(
                    _TestApproval(
                        id=str(uuid.uuid4()),
                        project_id=pid_a,
                        test_case_id=tc_id,
                        test_case_version=1,
                        decision="approved",
                        reviewer=bad_reviewer,
                        decided_at=now_iso,
                    )
                )
                s.commit()

    # llm_budget_reservations >= 0 CHECK constraint
    with pytest.raises(IntegrityError):
        with sf() as s:
            s.add(
                LlmBudgetReservation(
                    id=str(uuid.uuid4()),
                    project_id=pid_a,
                    model_id="gemini-helium",
                    day_utc="2026-12-29",
                    reserved_usd=-0.01,
                    status="reserved",
                    created_at=now_iso,
                    updated_at=now_iso,
                )
            )
            s.commit()

    with pytest.raises(IntegrityError):
        with sf() as s:
            s.add(
                LlmBudgetReservation(
                    id=str(uuid.uuid4()),
                    project_id=pid_a,
                    model_id="gemini-helium",
                    day_utc="2026-12-29",
                    reserved_usd=0.05,
                    actual_usd=-1.0,
                    status="reconciled",
                    created_at=now_iso,
                    updated_at=now_iso,
                )
            )
            s.commit()

    # db_connections IV/tag/salt length CHECK
    with pytest.raises(IntegrityError):
        with sf() as s:
            s.add(
                DbConnection(
                    id=str(uuid.uuid4()),
                    project_id=pid_a,
                    environment_id=env_a,
                    engine="sqlite",
                    label="bad_iv",
                    connection_blob_ciphertext="00",
                    iv_hex="short",
                    auth_tag_hex="a" * 32,
                    kdf_salt_hex="b" * 64,
                    created_at=now_iso,
                )
            )
            s.commit()

    # vcs_webhook_configs defaults is_enabled = 0 and checks blob lengths
    wh_id = str(uuid.uuid4())
    with sf() as s:
        s.add(
            VcsWebhookConfig(
                id=wh_id,
                project_id=pid_a,
                provider="github",
                direction="inbound",
                webhook_secret_blob_ciphertext="deadbeef",
                iv_hex="0" * 24,
                auth_tag_hex="1" * 32,
                kdf_salt_hex="2" * 64,
                created_at=now_iso,
            )
        )
        s.commit()
    with sf() as s:
        row = s.get(VcsWebhookConfig, wh_id)
        assert row is not None and row.is_enabled == 0

    # Confirm all expected tables exist
    with engine.connect() as conn:
        tbls = {
            r[0]
            for r in conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table'")
            ).fetchall()
        }
    expected_new = {
        "db_connections",
        "modules",
        "workflows",
        "diff_findings",
        "test_plans",
        "test_cases",
        "test_approvals",
        "execution_runs",
        "test_execution_steps",
        "approval_requests",
        "bug_reports",
        "bug_status_history",
        "regression_suites",
        "regression_suite_cases",
        "traceability_links",
        "report_artifacts",
        "vcs_webhook_configs",
    }
    assert expected_new.issubset(tbls)
    engine.dispose()


# ---------------------------------------------------------------------------
# 2. Phase 6: ActionSafetyGate + Payload-Bound Atomic Approval Token Tests
# ---------------------------------------------------------------------------


def test_action_safety_gate_and_atomic_approval_tokens(
    api_env: tuple[TestClient, Settings, FakeClock, MockReplayProvider],
) -> None:
    client, settings, clock, _llm = api_env
    headers = {"Authorization": f"Bearer {settings.admin_token.get_secret_value()}"}
    proj = client.post(
        "/api/projects",
        headers=headers,
        json={
            "name": "Safety Gate Proj",
            "env_type": "local",
            "base_url": "http://127.0.0.1:9001",
            "auto_probe": False,
        },
    ).json()
    pid = proj["id"]
    container = client.app.state.container  # type: ignore[union-attr]
    sf = container.session_factory

    guard = SSRFGuard(
        blocked_self_ports={settings.port},
        registered_origins=[CanonicalOrigin("http", "127.0.0.1", 9001)],
        allow_unregistered_public=False,
    )
    gate = ActionSafetyGate(ssrf_guard=guard, clock=clock, session_factory=sf)

    # Default-deny third-party egress
    with pytest.raises(VtronError) as exc_3p:
        gate.evaluate_and_consume(
            ActionContext(
                project_id=pid,
                execution_run_id=None,
                test_case_id=None,
                action="click",
                target_url="https://api.stripe.com/v1/charges",
                method="POST",
            )
        )
    assert exc_3p.value.error_code == ErrorCode.SSRF_BLOCKED

    # Hard-blocked payment/checkout/outbound/tenant-wipe patterns even on registered origin
    for bad_url, bad_method, bad_intent in (
        ("http://127.0.0.1:9001/checkout/confirm", "POST", "confirm payment"),
        ("http://127.0.0.1:9001/api/notify", "POST", "send email to customers"),
        ("http://127.0.0.1:9001/api/users/42", "DELETE", "remove user"),
        ("http://127.0.0.1:9001/settings", "POST", "delete account"),
    ):
        with pytest.raises(VtronError) as exc_d:
            gate.evaluate_and_consume(
                ActionContext(
                    project_id=pid,
                    execution_run_id=None,
                    test_case_id=None,
                    action="click",
                    target_url=bad_url,
                    method=bad_method,
                    intent_text=bad_intent,
                )
            )
        assert exc_d.value.error_code == ErrorCode.DESTRUCTIVE_ACTION_BLOCKED

    # Prod read-only & expiry enforcement
    future_exp = format_utc_iso(clock.now() + timedelta(hours=1))
    with pytest.raises(VtronError) as exc_prod:
        gate.evaluate_and_consume(
            ActionContext(
                project_id=pid,
                execution_run_id=None,
                test_case_id=None,
                action="api_request",
                target_url="http://127.0.0.1:9001/api/items",
                method="POST",
                env_type=EnvironmentType.PROD,
                prod_expires_at=future_exp,
            )
        )
    assert exc_prod.value.error_code == ErrorCode.PROD_READ_ONLY_BLOCKED

    with pytest.raises(VtronError) as exc_side_get:
        gate.evaluate_and_consume(
            ActionContext(
                project_id=pid,
                execution_run_id=None,
                test_case_id=None,
                action="navigate",
                target_url="http://127.0.0.1:9001/logout",
                method="GET",
                env_type=EnvironmentType.PROD,
                prod_expires_at=future_exp,
            )
        )
    assert exc_side_get.value.error_code == ErrorCode.PROD_READ_ONLY_BLOCKED

    expired_ts = format_utc_iso(clock.now() - timedelta(seconds=1))
    with pytest.raises(VtronError) as exc_exp:
        gate.evaluate_and_consume(
            ActionContext(
                project_id=pid,
                execution_run_id=None,
                test_case_id=None,
                action="navigate",
                target_url="http://127.0.0.1:9001/",
                method="GET",
                env_type=EnvironmentType.PROD,
                prod_expires_at=expired_ts,
            )
        )
    assert exc_exp.value.error_code == ErrorCode.PROD_AUTH_EXPIRED

    # Payload-bound atomic approval token lifecycle: pending -> approved -> tamper fail
    # -> exact single consume -> replay fail!
    req_id = str(uuid.uuid4())
    tc_id = str(uuid.uuid4())
    target_url = "http://127.0.0.1:9001/api/drafts/9"
    p_sha = compute_payload_sha256({"reason": "cleanup"})
    with sf() as s:
        create_bound_approval_request(
            s,
            request_id=req_id,
            project_id=pid,
            execution_run_id=None,
            job_id=None,
            request_type=ApprovalRequestType.MUTATING_API,
            requested_by_agent="test_execution_agent",
            summary="Delete synthetic draft #9",
            action_payload_redacted={
                "test_case_id": tc_id,
                "action": "api_request",
                "canonical_url": target_url,
                "method": "DELETE",
                "payload_sha256": p_sha,
                "form_action": None,
            },
            risk_reason="DELETE mutation requires human approval",
            clock=clock,
        )
        s.commit()

    # Pending unapproved request cannot be consumed
    with pytest.raises(VtronError) as exc_pend:
        gate.evaluate_and_consume(
            ActionContext(
                project_id=pid,
                execution_run_id=None,
                test_case_id=tc_id,
                action="api_request",
                target_url=target_url,
                method="DELETE",
                payload_sha256=p_sha,
                approval_request_id=req_id,
                approval_token="forged",
            )
        )
    assert exc_pend.value.error_code == ErrorCode.APPROVAL_TOKEN_INVALID

    # Human decision via REST issues CSPRNG single_use_token (agent decision rejected w/ 422!)
    bad_dec = client.post(
        f"/api/projects/{pid}/approvals/{req_id}/decide",
        headers=headers,
        json={"decision": "approved", "decided_by": "agent:evil"},
    )
    assert bad_dec.status_code == 422

    ok_dec = client.post(
        f"/api/projects/{pid}/approvals/{req_id}/decide",
        headers=headers,
        json={"decision": "approved", "decided_by": "qa_lead"},
    )
    assert ok_dec.status_code == 200
    token = ok_dec.json()["single_use_token"]
    assert token and len(token) >= 20

    # Tampered URL fails hash check without consuming token
    with pytest.raises(VtronError) as exc_tamp:
        gate.evaluate_and_consume(
            ActionContext(
                project_id=pid,
                execution_run_id=None,
                test_case_id=tc_id,
                action="api_request",
                target_url="http://127.0.0.1:9001/api/drafts/999",
                method="DELETE",
                payload_sha256=p_sha,
                approval_request_id=req_id,
                approval_token=token,
            )
        )
    assert exc_tamp.value.error_code == ErrorCode.APPROVAL_TOKEN_INVALID

    # Exact payload consumes atomically ONCE
    decision = gate.evaluate_and_consume(
        ActionContext(
            project_id=pid,
            execution_run_id=None,
            test_case_id=tc_id,
            action="api_request",
            target_url=target_url,
            method="DELETE",
            payload_sha256=p_sha,
            approval_request_id=req_id,
            approval_token=token,
        )
    )
    assert decision.allowed is True and decision.consumed_approval_id == req_id

    # Replaying the exact same token fails closed
    with pytest.raises(VtronError) as exc_replay:
        gate.evaluate_and_consume(
            ActionContext(
                project_id=pid,
                execution_run_id=None,
                test_case_id=tc_id,
                action="api_request",
                target_url=target_url,
                method="DELETE",
                payload_sha256=p_sha,
                approval_request_id=req_id,
                approval_token=token,
            )
        )
    assert exc_replay.value.error_code == ErrorCode.APPROVAL_TOKEN_INVALID

    # Revoke test
    req_rev = str(uuid.uuid4())
    with sf() as s:
        row_rev = create_bound_approval_request(
            s,
            request_id=req_rev,
            project_id=pid,
            execution_run_id=None,
            job_id=None,
            request_type=ApprovalRequestType.MUTATING_API,
            requested_by_agent="test_execution_agent",
            summary="Revoke test",
            action_payload_redacted={
                "action": "api_request",
                "canonical_url": target_url,
                "method": "DELETE",
            },
            risk_reason="test",
            clock=clock,
        )
        t_rev = issue_approval_token_on_human_decision(
            s, row=row_rev, decision="approved", decided_by="qa_lead", clock=clock
        )
        issue_approval_token_on_human_decision(
            s, row=row_rev, decision="revoked", decided_by="qa_lead", clock=clock
        )
        s.commit()
    assert t_rev
    with sf() as s:
        assert s.get(ApprovalRequest, req_rev).status == "revoked"  # type: ignore[union-attr]


# ---------------------------------------------------------------------------
# 3. PASS Assertion Invariant & Synthetic Upload Fixture Pinning
# ---------------------------------------------------------------------------


def test_pass_assertion_invariant_and_upload_fixture_guard(tmp_path: Path) -> None:
    # 0 assertions -> ASSERTION_REQUIRED_FOR_PASS
    with pytest.raises(VtronError) as e1:
        enforce_pass_assertion_invariant(
            requested_status=ExecutionStatus.PASS,
            assertion_count=0,
            passed_assertion_count=0,
            evidence_artifact_ids=["art-1"],
        )
    assert e1.value.error_code == ErrorCode.ASSERTION_REQUIRED_FOR_PASS

    # Partial pass -> ASSERTION_REQUIRED_FOR_PASS
    with pytest.raises(VtronError) as e2:
        enforce_pass_assertion_invariant(
            requested_status=ExecutionStatus.PASS,
            assertion_count=2,
            passed_assertion_count=1,
            evidence_artifact_ids=["art-1"],
        )
    assert e2.value.error_code == ErrorCode.ASSERTION_REQUIRED_FOR_PASS

    # Missing evidence -> ASSERTION_REQUIRED_FOR_PASS
    with pytest.raises(VtronError) as e3:
        enforce_pass_assertion_invariant(
            requested_status=ExecutionStatus.PASS,
            assertion_count=1,
            passed_assertion_count=1,
            evidence_artifact_ids=[],
        )
    assert e3.value.error_code == ErrorCode.ASSERTION_REQUIRED_FOR_PASS

    # Valid PASS
    assert (
        enforce_pass_assertion_invariant(
            requested_status=ExecutionStatus.PASS,
            assertion_count=2,
            passed_assertion_count=2,
            evidence_artifact_ids=["art-1"],
        )
        == ExecutionStatus.PASS
    )

    # Upload fixture pinning rejects traversal, bad ext, and SHA mismatch
    uploads = tmp_path / "synthetic-uploads"
    uploads.mkdir()
    sample = uploads / "note.txt"
    sample.write_bytes(b"hello synthetic")
    import hashlib

    good_sha = hashlib.sha256(b"hello synthetic").hexdigest()
    assert validate_synthetic_upload_fixture(
        uploads_root=uploads, filename="note.txt", expected_sha256=good_sha
    ).is_file()
    with pytest.raises(VtronError):
        validate_synthetic_upload_fixture(
            uploads_root=uploads, filename="../evil.txt", expected_sha256=good_sha
        )
    with pytest.raises(VtronError):
        validate_synthetic_upload_fixture(
            uploads_root=uploads, filename="note.txt", expected_sha256="0" * 64
        )


# ---------------------------------------------------------------------------
# 4. sqlglot AST Bypass Corpus & sqlite_ro_worker Isolation Tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("dialect", "bad_sql"),
    [
        ("sqlite", "SELECT * INTO hacked FROM users"),
        ("postgres", "SELECT id FROM users FOR UPDATE"),
        ("postgres", "WITH x AS (DELETE FROM users RETURNING *) SELECT * FROM x"),
        ("sqlite", "SELECT load_extension('evil.dll')"),
        ("sqlite", "SELECT randomblob(100000000)"),
        ("sqlite", "SELECT zeroblob(100000000)"),
        ("sqlite", "SELECT 1; DROP TABLE users"),
        ("sqlite", "PRAGMA table_info(users)"),
        ("sqlite", "ATTACH DATABASE '/tmp/pwn.db' AS pwn"),
        ("sqlite", "DELETE FROM users WHERE id = 1"),
        ("sqlite", "INSERT INTO users VALUES (1, 'a')"),
        ("postgres", "SELECT pg_sleep(5)"),
        ("postgres", "SELECT pg_read_file('/etc/passwd')"),
        ("mysql", "SELECT sleep(5)"),
        ("mysql", "SELECT load_file('/etc/passwd')"),
    ],
)
def test_sqlglot_ast_guard_blocks_bypass_corpus(dialect: str, bad_sql: str) -> None:
    with pytest.raises(VtronError) as exc:
        validate_and_bound_readonly_sql(bad_sql, dialect=dialect)
    assert exc.value.error_code == ErrorCode.DB_QUERY_FORBIDDEN


def test_sqlglot_ast_guard_allows_safe_select_and_bounds_limit() -> None:
    res = validate_and_bound_readonly_sql(
        "SELECT COALESCE(LOWER(name), 'anon') AS nm, COUNT(*) AS cnt FROM items GROUP BY name",
        dialect="sqlite",
        max_limit=50,
    )
    assert "LIMIT 50" in res.sql.upper()
    assert res.limit_applied == 50
    assert "items" in res.referenced_tables

    res_clamped = validate_and_bound_readonly_sql(
        "SELECT id FROM items LIMIT 5000", dialect="sqlite", max_limit=50
    )
    assert res_clamped.limit_applied == 50
    assert "LIMIT 50" in res_clamped.sql.upper()


@pytest.mark.asyncio
async def test_sqlite_ro_worker_path_guards_encoding_pii_and_hard_kill(
    tmp_path: Path,
) -> None:
    # Reject UNC, ADS, raw file: URI, NUL, and V-TRON's own repo/data dir
    for bad_path in (
        r"\\server\share\test.db",
        "//server/share/test.db",
        r"C:\tmp\test.db:stream",
        "file:///C:/tmp/test.db?mode=rwc",
        "test\x00.db",
        str(_REPO_ROOT / "data" / "vtron.db"),
        str(_REPO_ROOT / "backend" / "pyproject.toml"),
    ):
        with pytest.raises(VtronError) as exc:
            validate_sqlite_db_path(bad_path)
        assert exc.value.error_code == ErrorCode.DB_PATH_FORBIDDEN

    # Create valid external SQLite DB with '#' in filename to verify percent-encoded RO URI!
    hash_dir = tmp_path / "dir#with_hash"
    hash_dir.mkdir()
    db_file = hash_dir / "target#1.sqlite"
    conn = sqlite3.connect(str(db_file))
    conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT, email TEXT, note TEXT)")
    conn.execute(
        "INSERT INTO users (id, name, email, note) VALUES "
        "(1, 'Alice', 'alice@example.com', 'Contact bob@secret.org or 123-45-6789')"
    )
    conn.commit()
    conn.close()

    # Worker subprocess query runs cleanly with -I + scrubbed env + PII masking!
    res = await asyncio.to_thread(
        run_sqlite_worker_subprocess,
        db_path=str(db_file),
        mode="query",
        sql="SELECT id, name, email, note FROM users",
        limit=10,
    )
    assert res.row_count == 1
    assert "email" in res.pii_masked_columns
    row = res.rows[0]
    assert row[1] == "Alice"
    assert row[2] == "[REDACTED_PII]"
    assert "[REDACTED_EMAIL]" in row[3]
    assert "[REDACTED_SSN]" in row[3]

    # Worker introspection works
    intro = await asyncio.to_thread(
        run_sqlite_worker_subprocess,
        db_path=str(db_file),
        mode="introspect",
    )
    assert any(t["name"] == "users" for t in intro.tables)

    # Hard-kill runaway recursive CTE without freezing the FastAPI/asyncio event loop!
    ticks = 0
    stop_ticks = False

    async def _heartbeat() -> None:
        nonlocal ticks
        while not stop_ticks:
            ticks += 1
            await asyncio.sleep(0.05)

    hb_task = asyncio.create_task(_heartbeat())
    t0 = time.monotonic()
    try:
        with pytest.raises(VtronError) as exc_to:
            await asyncio.to_thread(
                run_sqlite_worker_subprocess,
                db_path=str(db_file),
                mode="query",
                sql=(
                    "WITH RECURSIVE cnt(x) AS ("
                    "SELECT 1 UNION ALL SELECT x + 1 FROM cnt WHERE x < 999999999"
                    ") SELECT COUNT(*) FROM cnt"
                ),
                timeout_s=1.0,
            )
        elapsed = time.monotonic() - t0
    finally:
        stop_ticks = True
        await hb_task

    assert exc_to.value.error_code == ErrorCode.DB_QUERY_FORBIDDEN
    assert "terminated" in exc_to.value.message.lower()
    assert elapsed < 4.5
    assert ticks >= 5, f"Event loop froze during recursive CTE! ticks={ticks}"


# ---------------------------------------------------------------------------
# 5. Dedup Hash, Jaccard Similarity, Phases 3-5 API & Live Chrome Phase 6 E2E
# ---------------------------------------------------------------------------


def test_dedup_hash_and_jaccard_similarity() -> None:
    steps = [
        _TestStepSpec(
            step_no=1,
            action="navigate",
            target_hint="http://127.0.0.1:8080/catalog/",
        ),
        _TestStepSpec(
            step_no=2,
            action="assert",
            target_hint="catalog",
            assertion_spec=AssertionSpec(type="text_contains", expected="Catalog"),
        ),
    ]
    h1 = compute_dedup_hash(
        module_code="MOD-CATALOG",
        scenario_title="Catalog: load primary page cleanly!",
        preconditions="  Target reachable. ",
        steps=steps,
        capability_tags=["ui", "functional"],
    )
    h2 = compute_dedup_hash(
        module_code="mod-catalog",
        scenario_title="catalog load primary page cleanly",
        preconditions="target reachable",
        steps=steps,
        capability_tags=["functional", "ui"],
    )
    assert h1 == h2
    assert (
        token_jaccard_similarity(
            "Catalog: load primary page cleanly without errors",
            "Catalog: load primary page cleanly without errors now",
        )
        >= 0.85
    )


@pytest.mark.skipif(not _BROWSER_AVAILABLE, reason="No Chromium/Chrome/Edge binary available")
def test_wave1_phases3_to_6_full_pipeline_live_chrome(
    api_env: tuple[TestClient, Settings, FakeClock, MockReplayProvider],
) -> None:
    from evals.fixtures.synthetic_app import run_fixture_server

    client, settings, clock, _llm = api_env
    headers = {"Authorization": f"Bearer {settings.admin_token.get_secret_value()}"}

    with run_fixture_server(vtron_port=settings.port, version="v1") as fixture_url:
        # Register local project
        p_res = client.post(
            "/api/projects",
            headers=headers,
            json={
                "name": "Wave1 Live Shop",
                "env_type": "local",
                "base_url": fixture_url,
                "login_url": f"{fixture_url}/login",
                "auto_probe": False,
            },
        )
        assert p_res.status_code == 201
        proj_id = p_res.json()["id"]
        env_id = p_res.json()["environments"][0]["id"]

        # Also register a prod project to check Phase 4 read-only capability exclusions
        prod_exp = format_utc_iso(clock.now() + timedelta(days=2))
        prod_res = client.post(
            "/api/projects",
            headers=headers,
            json={
                "name": "Prod Check App",
                "env_type": "prod",
                "base_url": "https://example.com",
                "auto_probe": False,
                "prod_authorization": {
                    "authorized_by": "sec_lead",
                    "authorization_statement": "Read-only verification approved for 2 days.",
                    "expires_at": prod_exp,
                },
            },
        )
        assert prod_res.status_code == 201
        prod_id = prod_res.json()["id"]
        prod_env_id = prod_res.json()["environments"][0]["id"]
        # Seed minimal map/page/module for prod project
        container = client.app.state.container  # type: ignore[union-attr]
        with container.session_factory() as s:
            km_id = str(uuid.uuid4())
            pn_id = str(uuid.uuid4())
            s.add(
                KnowledgeMap(
                    id=km_id,
                    project_id=prod_id,
                    environment_id=prod_env_id,
                    version=1,
                    is_latest=1,
                    created_at=clock.now_iso(),
                )
            )
            s.add(
                PageNode(
                    id=pn_id,
                    project_id=prod_id,
                    knowledge_map_id=km_id,
                    url_raw="https://example.com/",
                    url_template="/",
                    http_status=200,
                    title="Example",
                    page_type="home",
                    dom_signature_hash="a",
                    content_fingerprint="b",
                    created_at=clock.now_iso(),
                )
            )
            s.commit()
        und_prod = client.post(f"/api/projects/{prod_id}/understand", headers=headers)
        assert und_prod.status_code == 200
        prod_plan = client.post(
            f"/api/projects/{prod_id}/test-plans/generate",
            headers=headers,
            json={"requested_browsers": ["chromium", "firefox", "webkit"]},
        )
        assert prod_plan.status_code == 201
        pp = prod_plan.json()
        assert len(pp["capabilities"]) == 12
        assert pp["capabilities"]["database"]["included"] is False
        assert pp["capabilities"]["negative"]["included"] is False
        assert pp["capabilities"]["boundary_value"]["included"] is False
        assert pp["capabilities"]["integration"]["included"] is False

        # Phase 2: Explore real synthetic_app.py
        exp_res = client.post(
            f"/api/projects/{proj_id}/explore",
            headers=headers,
            json={
                "environment_id": env_id,
                "entry_url": f"{fixture_url}/",
                "max_pages": 6,
                "max_depth": 2,
                "run_ai_synthesis": False,
            },
        )
        assert exp_res.status_code == 202
        sess = _wait_for_crawl(
            client,
            headers,
            proj_id,
            exp_res.json()["crawl_session_id"],
            {"completed", "budget_exhausted", "paused_auth", "failed"},
        )
        assert sess["status"] in {"completed", "budget_exhausted", "paused_auth"}

        # Phase 3: Understand -> real modules, workflows, traceability
        und_res = client.post(f"/api/projects/{proj_id}/understand", headers=headers)
        assert und_res.status_code == 200, und_res.text
        und = und_res.json()
        assert und["modules_count"] >= 1
        assert und["workflows_count"] >= 1
        assert und["traceability_links_count"] >= 1
        assert len(client.get(f"/api/projects/{proj_id}/modules", headers=headers).json()) >= 1
        assert len(client.get(f"/api/projects/{proj_id}/workflows", headers=headers).json()) >= 1

        # Phase 4: Generate Test Plan -> 12 capabilities, DB excluded when unconfigured
        plan_res = client.post(
            f"/api/projects/{proj_id}/test-plans/generate",
            headers=headers,
            json={"requested_browsers": ["chromium", "firefox"]},
        )
        assert plan_res.status_code == 201, plan_res.text
        plan = plan_res.json()
        assert len(plan["capabilities"]) == 12
        assert plan["capabilities"]["database"]["included"] is False
        assert "No enabled read-only" in plan["capabilities"]["database"]["rationale"]
        assert len(client.get(f"/api/projects/{proj_id}/test-plans", headers=headers).json()) == 1

        # Phase 5: Generate test cases -> pending_review, dedup_hash skips exact re-run!
        gen1 = client.post(
            f"/api/projects/{proj_id}/test-cases/generate",
            headers=headers,
            json={"max_cases_per_module": 6},
        )
        assert gen1.status_code == 201, gen1.text
        g1 = gen1.json()
        assert g1["created_count"] >= 2
        assert all(tc["approval_state"] == "pending_review" for tc in g1["test_cases"])
        assert all(tc["execution_status"] == "NOT EXECUTED" for tc in g1["test_cases"])

        gen2 = client.post(
            f"/api/projects/{proj_id}/test-cases/generate",
            headers=headers,
            json={"max_cases_per_module": 6},
        )
        assert gen2.status_code == 201
        assert gen2.json()["created_count"] == 0
        assert gen2.json()["deduplicated_skipped_count"] == g1["created_count"]

        mod_id = und["modules"][0]["id"]
        # Manual case with Jaccard >= 0.85 triggers duplicate_candidate=True (needs >=6 tokens)
        base_tc = next(
            tc
            for tc in g1["test_cases"]
            if len(tc["scenario_title"].replace(":", " ").split()) >= 6
        )
        dup_res = client.post(
            f"/api/projects/{proj_id}/test-cases",
            headers=headers,
            json={
                "module_id": base_tc["module_id"],
                "scenario_title": base_tc["scenario_title"] + " extra",
                "description": "Near duplicate candidate test",
                "preconditions": base_tc["preconditions"],
                "steps": base_tc["steps"],
                "expected_result": base_tc["expected_result"],
            },
        )
        assert dup_res.status_code == 201
        assert dup_res.json()["duplicate_candidate"] is True

        # Self-approve blocked at API validation!
        bad_app = client.post(
            f"/api/projects/{proj_id}/test-cases/approve",
            headers=headers,
            json={
                "test_case_ids": [base_tc["id"]],
                "decision": "approved",
                "reviewer": "agent:test_case_generation_agent",
            },
        )
        assert bad_app.status_code == 422

        # Create 1 guaranteed PASS case (Fixture Shop home) + 1 guaranteed FAIL case
        pass_tc = client.post(
            f"/api/projects/{proj_id}/test-cases",
            headers=headers,
            json={
                "module_id": mod_id,
                "scenario_title": "Verify Fixture Shop home renders title and heading",
                "description": "Navigate to home and assert Fixture Shop text is visible.",
                "preconditions": "Fixture app running locally.",
                "steps": [
                    {"step_no": 1, "action": "navigate", "target_hint": f"{fixture_url}/"},
                    {
                        "step_no": 2,
                        "action": "assert",
                        "target_hint": "home",
                        "assertion_spec": {
                            "type": "text_contains",
                            "expected": "Welcome to Fixture Shop",
                        },
                    },
                ],
                "expected_result": "Home page displays 'Welcome to Fixture Shop'.",
            },
        ).json()
        fail_tc = client.post(
            f"/api/projects/{proj_id}/test-cases",
            headers=headers,
            json={
                "module_id": mod_id,
                "scenario_title": "Detect missing banner defect on home page",
                "description": "Assert nonexistent banner text to confirm real FAIL detection.",
                "preconditions": "Fixture app running locally.",
                "steps": [
                    {"step_no": 1, "action": "navigate", "target_hint": f"{fixture_url}/"},
                    {
                        "step_no": 2,
                        "action": "assert",
                        "target_hint": "home",
                        "assertion_spec": {
                            "type": "text_contains",
                            "expected": "NONEXISTENT_DEFECT_MARKER_9999",
                        },
                    },
                ],
                "expected_result": "Nonexistent marker should be absent, producing FAIL.",
            },
        ).json()
        stale_tc = client.post(
            f"/api/projects/{proj_id}/test-cases",
            headers=headers,
            json={
                "module_id": mod_id,
                "scenario_title": "Stale approval check case",
                "description": "Approved then edited before execution.",
                "steps": [
                    {"step_no": 1, "action": "navigate", "target_hint": f"{fixture_url}/"},
                    {
                        "step_no": 2,
                        "action": "assert",
                        "target_hint": "home",
                        "assertion_spec": {"type": "text_contains", "expected": "Fixture"},
                    },
                ],
                "expected_result": "Blocked with STALE_TEST_APPROVAL.",
            },
        ).json()

        # Approve all 3 as human reviewer
        app_res = client.post(
            f"/api/projects/{proj_id}/test-cases/approve",
            headers=headers,
            json={
                "test_case_ids": [pass_tc["id"], fail_tc["id"], stale_tc["id"]],
                "decision": "approved",
                "reviewer": "sdet_operator",
            },
        )
        assert app_res.status_code == 200
        assert app_res.json()["updated_count"] == 3

        # Edit stale_tc -> bumps version to 2 & invalidates prior approval!
        edit_res = client.patch(
            f"/api/projects/{proj_id}/test-cases/{stale_tc['id']}",
            headers=headers,
            json={"expected_result": "Edited expectation invalidates v1 approval."},
        )
        assert edit_res.status_code == 200
        assert edit_res.json()["version"] == 2
        assert edit_res.json()["is_stale_approval"] is True
        assert edit_res.json()["approval_state"] == "pending_review"

        # Phase 6: Execute PASS, FAIL, and STALE in real headless Chrome!
        exec_res = client.post(
            f"/api/projects/{proj_id}/executions",
            headers=headers,
            json={
                "test_case_ids": [pass_tc["id"], fail_tc["id"], stale_tc["id"]],
                "browser_matrix": ["chromium"],
                "run_async": False,
            },
        )
        assert exec_res.status_code == 201, exec_res.text
        run = exec_res.json()
        assert run["status"] == "completed"
        assert run["passed_count"] == 1
        assert run["failed_count"] == 1
        assert run["blocked_count"] == 1

        # Verify stale case blocked specifically with STALE_TEST_APPROVAL
        stale_steps = [st for st in run["steps"] if st["test_case_id"] == stale_tc["id"]]
        assert stale_steps and "STALE_TEST_APPROVAL" in (stale_steps[0]["error_message"] or "")

        # Verify PASS case captured a real valid PNG screenshot + executed assertion!
        pass_steps = [st for st in run["steps"] if st["test_case_id"] == pass_tc["id"]]
        assert any(st["assertion_executed"] and st["status"] == "pass" for st in pass_steps)
        shot_id = next(
            (st["screenshot_artifact_id"] for st in pass_steps if st["screenshot_artifact_id"]),
            None,
        )
        assert shot_id is not None
        shot_resp = client.get(f"/api/projects/{proj_id}/artifacts/{shot_id}", headers=headers)
        assert shot_resp.status_code == 200
        assert detect_safe_raster_mime(shot_resp.content) == "image/png"

        # Pause/Resume/Cancel routes respond cleanly
        run_id = run["id"]
        ep = f"/api/projects/{proj_id}/executions/{run_id}"
        assert client.get(ep, headers=headers).status_code == 200
        assert client.post(f"{ep}/pause", headers=headers).status_code == 200
        assert client.post(f"{ep}/resume", headers=headers).status_code == 200
        assert client.post(f"{ep}/cancel", headers=headers).status_code == 200

        # Delete project cleanly removes ALL Phases 2-6 rows under FK=ON while preserving audit!
        del_res = client.delete(f"/api/projects/{proj_id}", headers=headers)
        assert del_res.status_code == 200, del_res.text
        assert del_res.json()["audit_events_preserved"] > 0
        assert client.delete(f"/api/projects/{prod_id}", headers=headers).status_code == 200
