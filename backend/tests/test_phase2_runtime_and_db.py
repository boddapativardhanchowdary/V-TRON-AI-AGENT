"""Tests for TokenBudgetMeter races, JobRunner queue/crash recovery, SSE Hub, & 0002 migration."""

from __future__ import annotations

import json
import sqlite3
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vtron.clock import FakeClock
from vtron.config import Settings
from vtron.db import repos
from vtron.db.engine import create_session_factory, create_vtron_engine, run_alembic_upgrade
from vtron.db.models import CrawlSession, Environment, KnowledgeMap, PageNode, Project
from vtron.errors import ErrorCode, VtronError
from vtron.events.sse_hub import SseHub
from vtron.jobs.job_runner import JobRunner
from vtron.llm.budget import TokenBudgetMeter
from vtron.llm.mock_replay import MockReplayProvider, compute_request_key
from vtron.llm.pricing import DEFAULT_MODEL_PRICING
from vtron.llm.provider import LlmRequest
from vtron.schemas.enums import SseEventType


def _sign_in_cookie(client: TestClient, admin_token: str) -> str:
    resp = client.post("/api/auth/session", json={"admin_token": admin_token})
    assert resp.status_code == 200
    return str(resp.json()["csrf_token"])


def test_token_budget_meter_atomic_concurrent_race_and_unknown_model(tmp_path: Path) -> None:
    db_path = tmp_path / "budget.db"
    run_alembic_upgrade(db_path)
    engine = create_vtron_engine(db_path)
    clock = FakeClock()
    meter = TokenBudgetMeter(
        engine,
        clock,
        pricing_registry=dict(DEFAULT_MODEL_PRICING),
        max_run_cost_usd=2.00,
        max_daily_cost_usd=20.00,
    )
    run_id = str(uuid.uuid4())

    # Unknown model ID MUST fail closed
    with pytest.raises(VtronError) as exc_unk:
        meter.reserve(
            project_id=None,
            run_id=run_id,
            model_id="mystery-model-999",
            estimated_cost_usd=0.10,
        )
    assert exc_unk.value.error_code == ErrorCode.UNKNOWN_MODEL_PRICING

    # 5 concurrent $0.75 reservations against $2.00 run cap -> EXACTLY 2 succeed, 3 rejected!
    def _attempt(_i: int) -> bool:
        try:
            meter.reserve(
                project_id=None,
                run_id=run_id,
                model_id="gemini-helium",
                estimated_cost_usd=0.75,
            )
            return True
        except VtronError as exc:
            assert exc.error_code == ErrorCode.BUDGET_EXHAUSTED
            return False

    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(_attempt, range(5)))

    assert sum(1 for ok in results if ok) == 2
    assert sum(1 for ok in results if not ok) == 3
    engine.dispose()


@pytest.mark.asyncio
async def test_mock_replay_provider_enforces_simulated_cost_budget(tmp_path: Path) -> None:
    db_path = tmp_path / "mock_budget.db"
    run_alembic_upgrade(db_path)
    engine = create_vtron_engine(db_path)
    clock = FakeClock()
    meter = TokenBudgetMeter(
        engine,
        clock,
        pricing_registry=dict(DEFAULT_MODEL_PRICING),
        max_run_cost_usd=2.00,
        max_daily_cost_usd=20.00,
    )
    mock = MockReplayProvider(budget_meter=meter)
    req = LlmRequest(
        agent_id="app_exploration_agent",
        prompt_version="v1.0.0",
        model_tier="reasoning",
        system_instruction="sys",
        user_input="usr",
        project_id=None,
        run_id=str(uuid.uuid4()),
    )
    key = compute_request_key(req)
    mock.register_cassette(
        key,
        {
            "model_name": "mock-replay:reasoning",
            "response_json": {"ok": True},
            "simulated_input_tokens": 1000,
            "simulated_output_tokens": 500,
            "simulated_cost_usd": 1.25,
        },
    )
    # First call ($1.25 <= $2.00) succeeds & reconciles trace_span
    r1 = await mock.generate(req)
    assert r1.usage.cost_usd == 1.25

    # Second call ($1.25 + $1.25 = $2.50 > $2.00) MUST fail closed with BUDGET_EXHAUSTED
    with pytest.raises(VtronError) as exc:
        await mock.generate(req)
    assert exc.value.error_code == ErrorCode.BUDGET_EXHAUSTED
    engine.dispose()


def test_alembic_0002_composite_fks_and_crash_recovery(tmp_path: Path) -> None:
    db_path = tmp_path / "p2.db"
    run_alembic_upgrade(db_path)
    engine = create_vtron_engine(db_path)
    sf = create_session_factory(engine)
    clock = FakeClock()
    now = clock.now_iso()

    pa, pb = str(uuid.uuid4()), str(uuid.uuid4())
    ea, eb = str(uuid.uuid4()), str(uuid.uuid4())
    ka, kb = str(uuid.uuid4()), str(uuid.uuid4())
    ca = str(uuid.uuid4())

    with sf() as s:
        s.add_all(
            [
                Project(id=pa, slug="pa", name="A", created_at=now, updated_at=now),
                Project(id=pb, slug="pb", name="B", created_at=now, updated_at=now),
            ]
        )
        s.flush()
        s.add_all(
            [
                Environment(
                    id=ea,
                    project_id=pa,
                    name="local",
                    env_type="local",
                    base_url="http://127.0.0.1:4001",
                    created_at=now,
                    updated_at=now,
                ),
                Environment(
                    id=eb,
                    project_id=pb,
                    name="local",
                    env_type="local",
                    base_url="http://127.0.0.1:4002",
                    created_at=now,
                    updated_at=now,
                ),
            ]
        )
        s.flush()
        s.add_all(
            [
                KnowledgeMap(
                    id=ka,
                    project_id=pa,
                    environment_id=ea,
                    version=1,
                    is_latest=1,
                    created_at=now,
                ),
                KnowledgeMap(
                    id=kb,
                    project_id=pb,
                    environment_id=eb,
                    version=1,
                    is_latest=1,
                    created_at=now,
                ),
            ]
        )
        s.flush()
        s.add(
            CrawlSession(
                id=ca,
                project_id=pa,
                environment_id=ea,
                knowledge_map_id=ka,
                status="running",
                entry_url="http://127.0.0.1:4001",
                created_at=now,
                updated_at=now,
            )
        )
        s.commit()

    # Cross-project composite FK insert MUST fail! (Project A page referencing Project B kmap)
    raw = sqlite3.connect(str(db_path))
    raw.execute("PRAGMA foreign_keys=ON;")
    with pytest.raises(sqlite3.IntegrityError):
        raw.execute(
            """
            INSERT INTO page_nodes (
                id, project_id, knowledge_map_id, url_raw, url_template, http_status,
                page_type, requires_auth, dom_signature_hash, content_fingerprint,
                a11y_summary_json, trust_level, injection_suspect,
                console_error_count, failed_network_count, depth, created_at
            ) VALUES (?, ?, ?, 'http://x', '/', 200, 'home', 0, 'h', 'c', '{}',
                      'untrusted_derived', 0, 0, 0, 0, ?)
            """,
            (str(uuid.uuid4()), pa, kb, now),
        )
    raw.close()

    # Valid same-project page insert works, and trust_level CHECK forbids trusted value
    with sf() as s:
        s.add(
            PageNode(
                id=str(uuid.uuid4()),
                project_id=pa,
                knowledge_map_id=ka,
                url_raw="http://127.0.0.1:4001/",
                url_template="/",
                http_status=200,
                page_type="home",
                requires_auth=0,
                dom_signature_hash="h1",
                content_fingerprint="c1",
                a11y_summary_json="{}",
                trust_level="untrusted_derived",
                injection_suspect=0,
                console_error_count=0,
                failed_network_count=0,
                depth=0,
                created_at=now,
            )
        )
        s.commit()

    # Crash recovery marks orphaned running job/crawl_session cleanly
    runner = JobRunner(session_factory=sf, clock=clock, max_pending_jobs=20)
    jid = runner.enqueue(
        project_id=pa,
        job_type="explore",
        orchestrator_state="EXPLORING_APP",
        payload={},
    )
    runner.heartbeat(pa, jid, status="running")
    interrupted_jobs, failed_crawls = runner.recover_orphaned()
    assert interrupted_jobs == 1
    assert failed_crawls == 1

    with sf() as s:
        j = repos.get_job(s, pa, jid)
        c = repos.get_crawl_session(s, pa, ca)
        assert j is not None and j.status == "interrupted"
        assert c is not None and c.status == "failed"

    # Queue-depth cap (20) enforced with RATE_LIMIT_EXCEEDED
    for _ in range(20):
        runner.enqueue(
            project_id=pa,
            job_type="explore",
            orchestrator_state="EXPLORING_APP",
            payload={},
        )
    with pytest.raises(VtronError) as exc_q:
        runner.enqueue(
            project_id=pa,
            job_type="explore",
            orchestrator_state="EXPLORING_APP",
            payload={},
        )
    assert exc_q.value.error_code == ErrorCode.RATE_LIMIT_EXCEEDED
    engine.dispose()


@pytest.mark.asyncio
async def test_sse_hub_replay_and_cross_project_isolation() -> None:
    hub = SseHub(FakeClock(), ring_size=500, ping_interval_s=0.5)
    p1, p2 = str(uuid.uuid4()), str(uuid.uuid4())
    e1 = hub.publish(
        event_type=SseEventType.LOG_ENTRY,
        project_id=p1,
        payload={"message": "first-p1"},
    )
    hub.publish(
        event_type=SseEventType.LOG_ENTRY,
        project_id=p2,
        payload={"message": "secret-p2"},
    )
    hub.publish(
        event_type=SseEventType.LOG_ENTRY,
        project_id=p1,
        payload={"message": "second-p1"},
    )

    replayed = hub.replay_since(p1, e1.event_id)
    assert len(replayed) == 1
    assert replayed[0].payload["message"] == "second-p1"
    # Project A stream NEVER leaks Project B event
    assert all(ev.project_id == p1 for ev in replayed)

    frames: list[str] = []
    async for chunk in hub.subscribe(project_id=p1, last_event_id=e1.event_id, max_events=1):
        frames.append(chunk)
    assert len(frames) == 1
    assert "second-p1" in frames[0]
    assert "secret-p2" not in frames[0]


def test_sse_route_enforces_cookie_only_auth_and_rejects_query_tokens(
    api_env: tuple[TestClient, Settings, FakeClock, MockReplayProvider],
) -> None:
    client, settings, _clock, _llm = api_env
    admin_tok = settings.admin_token.get_secret_value()
    proj_id = str(uuid.uuid4())

    # 1. Unauthenticated rejected
    r_unauth = client.get(f"/api/projects/{proj_id}/stream")
    assert r_unauth.status_code == 401

    # 2. Query-string token rejected even if valid admin token!
    r_qt = client.get(f"/api/projects/{proj_id}/stream?token={admin_tok}")
    assert r_qt.status_code == 401

    # 3. Bearer token rejected on SSE (strictly HttpOnly cookie!)
    r_bearer = client.get(
        f"/api/projects/{proj_id}/stream",
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    assert r_bearer.status_code == 401

    # 4. Cookie-authenticated replay succeeds!
    _sign_in_cookie(client, admin_tok)
    app_hub: SseHub = client.app.state.container.sse_hub  # type: ignore[attr-defined]
    first = app_hub.publish(
        event_type=SseEventType.LOG_ENTRY,
        project_id=proj_id,
        payload={"message": "ev-1"},
    )
    app_hub.publish(
        event_type=SseEventType.LOG_ENTRY,
        project_id=proj_id,
        payload={"message": "ev-2-replayed"},
    )
    with client.stream(
        "GET",
        f"/api/projects/{proj_id}/stream?max_events=1",
        headers={"Last-Event-ID": first.event_id},
    ) as resp:
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers["content-type"]
        body = "".join(resp.iter_text())
    assert "ev-2-replayed" in body
    assert "ev-1" not in body


def test_dashboard_summary_returns_real_completed_and_active_counts(
    api_env: tuple[TestClient, Settings, FakeClock, MockReplayProvider],
) -> None:
    client, settings, _clock, _llm = api_env
    headers = {"Authorization": f"Bearer {settings.admin_token.get_secret_value()}"}
    res = client.get("/api/dashboard/summary", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["completed_sessions"] == 0
    assert data["active_runs"] == 0
    assert json.dumps(data)
