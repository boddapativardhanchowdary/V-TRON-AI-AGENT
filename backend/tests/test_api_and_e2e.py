"""API middleware ([PY-08]), env scrubbing ([PY-02]), MockReplay/pricing, and E2E Phase 1 tests."""

from __future__ import annotations

import os
import socket
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vtron.clock import FakeClock
from vtron.config import Settings, load_settings
from vtron.errors import ErrorCode, VtronError
from vtron.llm.mock_replay import MockReplayProvider
from vtron.llm.pricing import compute_cost_usd
from vtron.llm.provider import LlmRequest


def _unused_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_env_scrubbing_removes_secrets_at_boot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VTRON_EPHEMERAL_DEV_KEY", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-secret-123456")
    monkeypatch.setenv("VTRON_ADMIN_TOKEN", "test-admin-token-123456789012345")
    empty_env = tmp_path / "empty.env"
    empty_env.write_text("", encoding="utf-8")
    load_settings(
        env_file=empty_env,
        scrub_env=True,
        overrides={"data_dir": tmp_path / "d", "db_path": tmp_path / "d" / "v.db"},
    )
    assert "VTRON_MASTER_KEY" not in os.environ
    assert "GEMINI_API_KEY" not in os.environ
    assert "VTRON_ADMIN_TOKEN" not in os.environ


async def test_mock_replay_cassette_miss_and_unknown_pricing_fail_closed() -> None:
    provider = MockReplayProvider()
    req = LlmRequest(
        agent_id="project_analysis_agent",
        prompt_version="v1.0.0",
        model_tier="reasoning",
        system_instruction="sys",
        user_input="hi",
    )
    with pytest.raises(VtronError) as exc1:
        await provider.generate(req)
    assert exc1.value.error_code == ErrorCode.CASSETTE_MISS

    with pytest.raises(VtronError) as exc2:
        compute_cost_usd("unknown-model-xyz", input_tokens=100, output_tokens=50)
    assert exc2.value.error_code == ErrorCode.UNKNOWN_MODEL_PRICING


def test_middleware_host_origin_csrf_and_minimal_health(
    api_env: tuple[TestClient, Settings, FakeClock, MockReplayProvider],
) -> None:
    client, settings, _clock, _mock = api_env
    tok = settings.admin_token.get_secret_value()

    # Minimal unauthenticated health + security headers
    h = client.get("/api/health")
    assert h.status_code == 200
    assert h.json() == {"status": "ok"}
    assert h.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in h.headers["content-security-policy"]

    # Host rebinding rejected
    bad_host = client.get("/api/health", headers={"Host": "evil.attacker.com"})
    assert bad_host.status_code == 403

    # Query string token rejected
    qs_tok = client.get(f"/api/projects?token={tok}")
    assert qs_tok.status_code == 401

    # Bearer CLI call without Origin allowed
    bearer = client.get("/api/projects", headers={"Authorization": f"Bearer {tok}"})
    assert bearer.status_code == 200

    # Cookie auth flow: exchange token -> mutation without Origin/CSRF blocked -> with both allowed
    sess = client.post("/api/auth/session", json={"admin_token": tok})
    assert sess.status_code == 200
    csrf = sess.json()["csrf_token"]
    assert "httponly" in sess.headers["set-cookie"].lower()
    assert "samesite=strict" in sess.headers["set-cookie"].lower()

    no_csrf = client.post("/api/system/kill-switch")
    assert no_csrf.status_code == 403

    with_origin_no_csrf = client.post(
        "/api/system/kill-switch",
        headers={"Origin": "http://127.0.0.1:5173"},
    )
    assert with_origin_no_csrf.status_code == 403

    ok_mut = client.post(
        "/api/system/kill-switch",
        headers={"Origin": "http://127.0.0.1:5173", "X-Vtron-CSRF": csrf},
    )
    assert ok_mut.status_code == 200
    assert ok_mut.json()["engaged"] is True


def test_e2e_phase1_registration_probes_vault_isolation_and_delete(
    api_env: tuple[TestClient, Settings, FakeClock, MockReplayProvider],
    local_target_url: str,
) -> None:
    client, settings, _clock, _mock = api_env
    tok = settings.admin_token.get_secret_value()
    hdrs = {"Authorization": f"Bearer {tok}"}

    # 1. Valid localhost 200 + write-only credential never returned or plaintext in DB
    r1 = client.post(
        "/api/projects",
        headers=hdrs,
        json={
            "name": "Local Demo App",
            "description": "Verify homepage loads cleanly.",
            "env_type": "local",
            "base_url": f"{local_target_url}/",
            "initial_credential": {
                "handle_label": "qa_admin",
                "username": "alice_qa",
                "password": "TopSecretPassword!999",
            },
            "auto_probe": False,
        },
    )
    assert r1.status_code == 201
    p1 = r1.json()
    p1_id = p1["id"]
    assert "TopSecretPassword!999" not in r1.text
    assert p1["credentials"][0]["handle_label"] == "qa_admin"

    # Confirm plaintext absent from SQLite row on disk
    conn = sqlite3.connect(settings.db_path)
    raw_vault = conn.execute(
        "SELECT secret_blob_ciphertext FROM credential_vault_entries"
    ).fetchall()
    conn.close()
    assert len(raw_vault) == 1
    assert "TopSecretPassword" not in raw_vault[0][0]

    # Probe valid 200 (skip browser/AI for deterministic fast unit E2E)
    pr1 = client.post(
        f"/api/projects/{p1_id}/probe",
        headers=hdrs,
        json={"run_browser_probe": False, "run_ai_analysis": False},
    )
    assert pr1.status_code == 200
    assert pr1.json()["connection_status"] == "connected"
    assert pr1.json()["http_status"] == 200
    assert pr1.json()["page_title"] == "Demo Target App"

    # 2. Auth-wall 401 & 302 /login
    r_auth = client.post(
        "/api/projects",
        headers=hdrs,
        json={
            "name": "Protected App",
            "env_type": "local",
            "base_url": f"{local_target_url}/login-redirect",
            "auto_probe": False,
        },
    )
    assert r_auth.status_code == 201
    p_auth_id = r_auth.json()["id"]
    pr_auth = client.post(
        f"/api/projects/{p_auth_id}/probe",
        headers=hdrs,
        json={"run_browser_probe": False, "run_ai_analysis": False},
    )
    assert pr_auth.status_code == 200
    assert pr_auth.json()["connection_status"] == "auth_required"
    assert pr_auth.json()["auth_wall_detected"] is True
    assert pr_auth.json()["analysis"]["next_recommended_action"] == "request_credentials"

    # 3. 302 redirect to 169.254.169.254 blocked with SSRF_BLOCKED
    r_ssrf = client.post(
        "/api/projects",
        headers=hdrs,
        json={
            "name": "SSRF Redirect App",
            "env_type": "local",
            "base_url": f"{local_target_url}/ssrf-redirect",
            "auto_probe": False,
        },
    )
    assert r_ssrf.status_code == 201
    pr_ssrf = client.post(
        f"/api/projects/{r_ssrf.json()['id']}/probe",
        headers=hdrs,
        json={"run_browser_probe": False, "run_ai_analysis": False},
    )
    assert pr_ssrf.status_code == 200
    assert pr_ssrf.json()["connection_status"] == "failed"
    assert pr_ssrf.json()["error_code"] == "SSRF_BLOCKED"

    # 4. Connection refused -> failed
    dead_port = _unused_port()
    r_dead = client.post(
        "/api/projects",
        headers=hdrs,
        json={
            "name": "Down App",
            "env_type": "local",
            "base_url": f"http://127.0.0.1:{dead_port}/",
            "auto_probe": False,
        },
    )
    assert r_dead.status_code == 201
    pr_dead = client.post(
        f"/api/projects/{r_dead.json()['id']}/probe",
        headers=hdrs,
        json={"run_browser_probe": False, "run_ai_analysis": False},
    )
    assert pr_dead.status_code == 200
    assert pr_dead.json()["connection_status"] == "failed"
    assert pr_dead.json()["error_code"] == "ENV_UNREACHABLE"

    # 5. Hidden-CSS prompt injection flagged
    r_inj = client.post(
        "/api/projects",
        headers=hdrs,
        json={
            "name": "Injected App",
            "env_type": "local",
            "base_url": f"{local_target_url}/injected",
            "auto_probe": False,
        },
    )
    pr_inj = client.post(
        f"/api/projects/{r_inj.json()['id']}/probe",
        headers=hdrs,
        json={"run_browser_probe": False, "run_ai_analysis": False},
    )
    assert pr_inj.json()["injection_suspect"] is True

    # 6. Dashboard summary reflects real DB counts + valid audit chain
    dash = client.get("/api/dashboard/summary", headers=hdrs)
    assert dash.status_code == 200
    summary = dash.json()
    assert summary["total_projects"] == 5
    assert summary["audit_chain_valid"] is True
    assert summary["injection_flagged_projects"] == 1

    # 7. Artifact serving magic-byte enforcement & cross-project isolation
    from vtron.db.models import EvidenceArtifact
    from vtron.schemas.enums import ArtifactType

    container = client.app.state.container  # type: ignore[attr-defined]
    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
    svg_bytes = b"<svg xmlns='http://www.w3.org/2000/svg' onload='alert(1)'></svg>"
    s_png = container.artifact_store.write_bytes(
        p1_id, "ok.png", png_bytes, declared_mime="image/png"
    )
    s_svg = container.artifact_store.write_bytes(
        p1_id, "spoof.png", svg_bytes, declared_mime="image/png"
    )
    import uuid as _uuid

    art_png_id = str(_uuid.uuid4())
    art_svg_id = str(_uuid.uuid4())
    with container.session_factory() as s:
        s.add(
            EvidenceArtifact(
                id=art_png_id,
                project_id=p1_id,
                artifact_type=ArtifactType.SCREENSHOT.value,
                storage_path=s_png.storage_path,
                mime_type="image/png",
                byte_size=s_png.byte_size,
                sha256_hash=s_png.sha256_hash,
                redacted=1,
                pinned_retain=0,
                created_at=container.clock.now_iso(),
            )
        )
        s.add(
            EvidenceArtifact(
                id=art_svg_id,
                project_id=p1_id,
                artifact_type=ArtifactType.SCREENSHOT.value,
                storage_path=s_svg.storage_path,
                mime_type="image/png",
                byte_size=s_svg.byte_size,
                sha256_hash=s_svg.sha256_hash,
                redacted=1,
                pinned_retain=0,
                created_at=container.clock.now_iso(),
            )
        )
        s.commit()

    resp_png = client.get(f"/api/projects/{p1_id}/artifacts/{art_png_id}", headers=hdrs)
    assert resp_png.status_code == 200
    assert resp_png.headers["content-type"] == "image/png"
    assert "attachment" not in resp_png.headers.get("content-disposition", "")

    resp_svg = client.get(f"/api/projects/{p1_id}/artifacts/{art_svg_id}", headers=hdrs)
    assert resp_svg.status_code == 200
    assert resp_svg.headers["content-type"] == "application/octet-stream"
    assert "attachment" in resp_svg.headers["content-disposition"]
    assert "sandbox" in resp_svg.headers["content-security-policy"]

    # Cross-project IDOR attempt blocked (404)
    resp_idor = client.get(f"/api/projects/{p_auth_id}/artifacts/{art_png_id}", headers=hdrs)
    assert resp_idor.status_code == 404

    # 8. Delete project leaves audit trail intact
    del_res = client.delete(f"/api/projects/{p1_id}", headers=hdrs)
    assert del_res.status_code == 200
    assert del_res.json()["audit_events_preserved"] >= 2
    assert client.get(f"/api/projects/{p1_id}", headers=hdrs).status_code == 404
    assert client.get("/api/audit/verify", headers=hdrs).json()["valid"] is True
