"""Live headless Chrome/Chromium Phase 2 tests against evals/fixtures/synthetic_app.py."""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from vtron.browser.context_factory import create_isolated_context
from vtron.browser.engine_pool import PlaywrightEnginePool, resolve_browser_channel
from vtron.browser.route_interceptor import CrawlNetworkState, attach_route_interceptors
from vtron.clock import FakeClock
from vtron.config import Settings
from vtron.llm.mock_replay import MockReplayProvider
from vtron.schemas.enums import EnvironmentType
from vtron.security.artifact_store import detect_safe_raster_mime
from vtron.security.egress_proxy import AuthenticatingEgressProxy
from vtron.security.sanitizer import DataSanitizer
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


def _wait_for_crawl_status(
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
        time.sleep(0.25)
    raise AssertionError(
        f"Crawl {session_id} did not reach {targets} within {timeout_s}s; last={last}"
    )


@pytest.mark.skipif(not _BROWSER_AVAILABLE, reason="No Chromium/Chrome/Edge binary available")
def test_live_chrome_exploration_security_and_auth_resume(
    api_env: tuple[TestClient, Settings, FakeClock, MockReplayProvider],
) -> None:
    from evals.fixtures.synthetic_app import (
        FIXTURE_PASSWORD,
        FIXTURE_USERNAME,
        run_fixture_server,
    )

    client, settings, _clock, _llm = api_env
    headers = {"Authorization": f"Bearer {settings.admin_token.get_secret_value()}"}

    with run_fixture_server(vtron_port=settings.port, version="v1") as fixture_url:
        # 1. Register project pointing to local synthetic fixture (auto_probe=False for speed)
        create_res = client.post(
            "/api/projects",
            headers=headers,
            json={
                "name": "Fixture Shop Live",
                "env_type": "local",
                "base_url": fixture_url,
                "login_url": f"{fixture_url}/login",
                "auto_probe": False,
            },
        )
        assert create_res.status_code == 201, create_res.text
        proj = create_res.json()
        proj_id = proj["id"]
        env_id = proj["environments"][0]["id"]

        # 2. Explore public app (depth 2, max_pages 8) -> verify page graph, screenshot,
        #    hidden prompt injection strip, API discovery, and 0 destructive hits!
        exp_res = client.post(
            f"/api/projects/{proj_id}/explore",
            headers=headers,
            json={
                "environment_id": env_id,
                "entry_url": f"{fixture_url}/",
                "max_pages": 8,
                "max_depth": 2,
                "run_ai_synthesis": False,
            },
        )
        assert exp_res.status_code == 202, exp_res.text
        sess_id = exp_res.json()["crawl_session_id"]
        kmap_id = exp_res.json()["knowledge_map_id"]

        final_sess = _wait_for_crawl_status(
            client,
            headers,
            proj_id,
            sess_id,
            {"completed", "budget_exhausted", "paused_auth", "failed"},
        )
        assert final_sess["status"] in {"completed", "budget_exhausted", "paused_auth"}, final_sess

        # Verify zero destructive hits on /danger/delete!
        counters = httpx.get(f"{fixture_url}/api/fixture/counters", timeout=5.0).json()
        assert counters["delete_hits"] == 0

        # Verify persisted Knowledge Map has pages, elements, edges, & valid PNG screenshot!
        km_res = client.get(
            f"/api/projects/{proj_id}/knowledge-maps/{kmap_id}?limit=50",
            headers=headers,
        )
        assert km_res.status_code == 200
        km = km_res.json()
        assert len(km["page_nodes"]) >= 1
        assert len(km["interactive_elements"]) >= 1
        shot_id = next(
            (p["screenshot_artifact_id"] for p in km["page_nodes"] if p["screenshot_artifact_id"]),
            None,
        )
        assert shot_id is not None
        art_res = client.get(f"/api/projects/{proj_id}/artifacts/{shot_id}", headers=headers)
        assert art_res.status_code == 200
        assert detect_safe_raster_mime(art_res.content) == "image/png"

        # 3. Explore /inject directly to verify hidden-CSS stripping & PROMPT_INJECTION_DETECTED
        inj_exp = client.post(
            f"/api/projects/{proj_id}/explore",
            headers=headers,
            json={
                "environment_id": env_id,
                "entry_url": f"{fixture_url}/inject",
                "max_pages": 1,
                "max_depth": 0,
                "run_ai_synthesis": False,
            },
        )
        assert inj_exp.status_code == 202
        inj_sess = _wait_for_crawl_status(
            client,
            headers,
            proj_id,
            inj_exp.json()["crawl_session_id"],
            {"completed", "failed"},
        )
        assert inj_sess["status"] == "completed", inj_sess
        inj_km = client.get(
            f"/api/projects/{proj_id}/knowledge-maps/{inj_exp.json()['knowledge_map_id']}",
            headers=headers,
        ).json()
        assert inj_km["page_nodes"][0]["injection_suspect"] is True
        assert inj_km["page_nodes"][0]["trust_level"] == "untrusted_derived"
        # Re-assert 0 destructive hits after /inject & verify PROMPT_INJECTION_DETECTED audit event
        counters_post_inj = httpx.get(f"{fixture_url}/api/fixture/counters", timeout=5.0).json()
        assert counters_post_inj["delete_hits"] == 0
        audit_res = client.get(f"/api/audit?project_id={proj_id}", headers=headers)
        assert audit_res.status_code == 200
        assert any(e["event_type"] == "PROMPT_INJECTION_DETECTED" for e in audit_res.json())

        # 4. Explore /protected anonymously -> MUST pause cleanly in paused_auth!
        auth_exp = client.post(
            f"/api/projects/{proj_id}/explore",
            headers=headers,
            json={
                "environment_id": env_id,
                "entry_url": f"{fixture_url}/protected",
                "max_pages": 2,
                "max_depth": 1,
                "run_ai_synthesis": False,
            },
        )
        assert auth_exp.status_code == 202
        auth_sess_id = auth_exp.json()["crawl_session_id"]
        paused = _wait_for_crawl_status(
            client,
            headers,
            proj_id,
            auth_sess_id,
            {"paused_auth", "failed"},
        )
        assert paused["status"] == "paused_auth", paused

        # Store valid vaulted fixture credential & resume!
        cred_res = client.post(
            f"/api/projects/{proj_id}/credentials",
            headers=headers,
            json={
                "environment_id": env_id,
                "handle_label": "qa_fixture_user",
                "username": FIXTURE_USERNAME,
                "password": FIXTURE_PASSWORD,
                "is_dedicated_test_account": True,
            },
        )
        assert cred_res.status_code == 201
        resumed_res = client.post(
            f"/api/projects/{proj_id}/crawl-sessions/{auth_sess_id}/resume",
            headers=headers,
            json={"credential_handle": "qa_fixture_user"},
        )
        assert resumed_res.status_code == 200
        finished = _wait_for_crawl_status(
            client,
            headers,
            proj_id,
            auth_sess_id,
            {"completed", "budget_exhausted", "failed", "paused_auth"},
        )
        assert finished["status"] in {"completed", "budget_exhausted"}, finished
        auth_km = client.get(
            f"/api/projects/{proj_id}/knowledge-maps/{auth_exp.json()['knowledge_map_id']}",
            headers=headers,
        ).json()
        assert any(p["url_template"] == "/protected" for p in auth_km["page_nodes"])
        # Confirm password never leaked into DB summary/pages
        assert FIXTURE_PASSWORD not in str(auth_km)

        # Clean project deletion removes phase 2 rows cleanly without FK errors!
        del_res = client.delete(f"/api/projects/{proj_id}", headers=headers)
        assert del_res.status_code == 200, del_res.text


@pytest.mark.skipif(not _BROWSER_AVAILABLE, reason="No Chromium/Chrome/Edge binary available")
@pytest.mark.asyncio
async def test_live_chrome_browser_sandbox_controls() -> None:
    """Verify SW block, downloads=False, dialog dismiss, 302/WS block, and API discovery."""
    from evals.fixtures.synthetic_app import run_fixture_server

    vtron_port = 8765
    with run_fixture_server(vtron_port=vtron_port, version="v1") as fixture_url:
        port = int(fixture_url.rsplit(":", 1)[1])
        guard = SSRFGuard(
            blocked_self_ports={vtron_port},
            registered_origins=[CanonicalOrigin("http", "127.0.0.1", port)],
            allow_unregistered_public=False,
        )
        pool = PlaywrightEnginePool(max_concurrent_browsers=1)
        state = CrawlNetworkState(max_http_requests=100)
        sanitizer = DataSanitizer()
        async with AuthenticatingEgressProxy(guard) as proxy:
            async with pool.acquire_browser() as browser:
                context, page = await create_isolated_context(
                    browser,
                    proxy=proxy,
                    env_type=EnvironmentType.LOCAL,
                    allow_self_signed_tls=False,
                )
                try:
                    await attach_route_interceptors(
                        context,
                        ssrf_guard=guard,
                        env_type=EnvironmentType.LOCAL,
                        rate_limit_rps=50.0,
                        clock=FakeClock(),
                        sanitizer=sanitizer,
                        state=state,
                    )
                    # 1. Dialog trap auto-dismissed (never hangs!)
                    await page.goto(f"{fixture_url}/trap/dialog", wait_until="domcontentloaded")
                    content = await page.content()
                    assert "Dialog Trap" in await page.title() or "Dialog Trap" in content

                    # 2. WebSocket to VTRON_PORT & Service Worker registration both blocked!
                    await page.goto(f"{fixture_url}/ws-probe", wait_until="domcontentloaded")
                    await asyncio.sleep(0.6)
                    ws_text = await page.locator("#ws-status").inner_text()
                    assert ws_text != "opened", f"WS unexpectedly opened: {ws_text}"
                    # Verify zero active service workers registered AND SW script never fetched!
                    sw_count = await page.evaluate(
                        "async () => (await navigator.serviceWorker.getRegistrations()).length"
                    )
                    assert sw_count == 0, f"Expected 0 SW registrations, got {sw_count}"
                    assert not any(
                        "ws-probe-sw.js" in str(ev.get("url", "")) for ev in state.network_events
                    ), "Service worker script should never be fetched under service_workers='block'"

                    # 3. 302 redirect to VTRON_PORT blocked by RouteInterceptor!
                    from playwright.async_api import Error as PlaywrightError

                    blocked_before = state.blocked_requests
                    with pytest.raises(PlaywrightError):
                        await page.goto(
                            f"{fixture_url}/redirect/vtron", wait_until="domcontentloaded"
                        )
                    assert state.blocked_requests > blocked_before
                    # Allow Chromium to finish committing chrome-error://chromewebdata/ after abort
                    await asyncio.sleep(0.25)

                    # 4. API discovery captures GET /api/items keys cleanly
                    await page.goto(f"{fixture_url}/api/items", wait_until="domcontentloaded")
                    assert ("GET", "/api/items") in state.discovered_apis
                    api_rec = state.discovered_apis[("GET", "/api/items")]
                    assert "items[].sku" in api_rec.response_keys

                    # 5. Download trap blocked by accept_downloads=False
                    downloads: list[Any] = []
                    page.on("download", lambda d: downloads.append(d))
                    try:
                        await page.goto(f"{fixture_url}/trap/download", wait_until="commit")
                    except Exception:
                        pass
                    assert downloads == []
                finally:
                    await context.close()
