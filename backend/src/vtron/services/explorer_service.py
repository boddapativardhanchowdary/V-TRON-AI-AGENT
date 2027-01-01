"""Phase 2 Intelligent Application Exploration BFS engine & Knowledge Map service."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import re
import uuid
from collections import deque
from typing import Any
from urllib.parse import urljoin, urlsplit

from sqlalchemy.orm import Session, sessionmaker

from vtron.agents.app_exploration import (
    CrawlApiFact,
    CrawlPageFact,
    build_deterministic_exploration_output,
    run_app_exploration_synthesis,
)
from vtron.browser.context_factory import EncryptedSessionStore, create_isolated_context
from vtron.browser.credential_filler import browser_fill_credential
from vtron.browser.dom_a11y_extractor import (
    capture_sanitized_page_html,
    extract_dom_a11y_from_html,
)
from vtron.browser.engine_pool import PlaywrightEnginePool
from vtron.browser.route_interceptor import (
    CrawlNetworkState,
    attach_route_interceptors,
)
from vtron.browser.url_normalizer import (
    canonical_dedup_key,
    normalize_url_template,
    strip_url_secrets,
)
from vtron.clock import Clock
from vtron.config import Settings
from vtron.db import repos
from vtron.db.audit import AuditLogger
from vtron.db.models import (
    ApiEndpoint,
    CrawlSession,
    EvidenceArtifact,
    InteractiveElement,
    KnowledgeMap,
    PageNode,
    WorkflowEdge,
)
from vtron.errors import ErrorCode, VtronError
from vtron.events.sse_hub import SseHub
from vtron.jobs.job_runner import JobControl, JobRunner
from vtron.llm.provider import LlmProvider
from vtron.logging import get_logger
from vtron.schemas.enums import (
    ApiSafetyClass,
    ArtifactType,
    AuditDecision,
    AuthMode,
    CrawlStatus,
    ElementKind,
    EnvironmentType,
    PageType,
    SafetyFlag,
    SseEventType,
    WorkflowActionType,
)
from vtron.schemas.exploration import (
    ApiEndpointResponse,
    CrawlSessionResponse,
    InteractiveElementResponse,
    KnowledgeMapDetailResponse,
    KnowledgeMapSummaryResponse,
    PageNodeResponse,
    StartExploreRequest,
    StartExploreResponse,
    WorkflowEdgeResponse,
)
from vtron.security.artifact_store import LocalArtifactStore
from vtron.security.egress_proxy import AuthenticatingEgressProxy
from vtron.security.prod_policy import assert_prod_not_expired
from vtron.security.sanitizer import DataSanitizer, detect_prompt_injection, scrub_url_for_audit
from vtron.services.url_analyzer import build_ssrf_guard

logger = get_logger(__name__)

MAX_INSTANCES_PER_TEMPLATE = 3
DEFAULT_MAX_DEPTH = 4
PROD_MAX_DEPTH = 2
DEFAULT_MAX_HTTP_REQUESTS = 1500
PROD_MAX_HTTP_REQUESTS = 300
DEFAULT_CRAWL_TIMEOUT_S = 900
PROD_CRAWL_TIMEOUT_S = 300

_CAPTCHA_OR_MFA_RE = re.compile(
    r"(?i)(g-recaptcha|h-captcha|cf-turnstile|captcha|verify you are human|"
    r"two-factor|2fa|one-time password|\botp\b|authenticator app|mfa challenge)"
)
_LOGIN_PATH_RE = re.compile(r"(?i)/(login|signin|sign-in|auth|sso)(?:/|$|\?)")


def _kmap_to_summary(row: KnowledgeMap) -> KnowledgeMapSummaryResponse:
    return KnowledgeMapSummaryResponse(
        id=row.id,
        project_id=row.project_id,
        environment_id=row.environment_id,
        version=row.version,
        parent_map_id=row.parent_map_id,
        crawl_session_id=row.crawl_session_id,
        is_latest=bool(row.is_latest),
        stats=json.loads(row.stats_json) if row.stats_json else {},
        app_summary=json.loads(row.app_summary_json) if row.app_summary_json else {},
        created_at=row.created_at,
    )


def _meta_int(meta: dict[str, object], key: str) -> int:
    val = meta.get(key)
    if isinstance(val, bool):
        return int(val)
    if isinstance(val, int | float):
        return int(val)
    if isinstance(val, str):
        try:
            return int(val)
        except ValueError:
            return 0
    return 0


def _crawl_to_dto(
    row: CrawlSession,
    *,
    runtime_meta: dict[str, object] | None = None,
) -> CrawlSessionResponse:
    summary = json.loads(row.analysis_summary_json) if row.analysis_summary_json else None
    meta = runtime_meta or {}
    return CrawlSessionResponse(
        id=row.id,
        project_id=row.project_id,
        environment_id=row.environment_id,
        knowledge_map_id=row.knowledge_map_id,
        job_id=row.job_id,
        status=CrawlStatus(row.status),
        entry_url=row.entry_url,
        pages_visited=row.pages_visited,
        max_pages=row.max_pages,
        max_depth=row.max_depth,
        auth_mode=AuthMode(row.auth_mode),
        http_requests_made=_meta_int(meta, "http_requests_made"),
        apis_discovered=_meta_int(meta, "apis_discovered"),
        injection_warnings_count=_meta_int(meta, "injection_warnings_count"),
        current_url=(
            str(meta["current_url"]) if meta.get("current_url") is not None else None
        ),
        latest_screenshot_artifact_id=(
            str(meta["latest_screenshot_artifact_id"])
            if meta.get("latest_screenshot_artifact_id") is not None
            else None
        ),
        analysis_summary=summary if isinstance(summary, dict) else None,
        started_at=row.started_at,
        completed_at=row.completed_at,
        error_summary=row.error_summary,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class ExplorerService:
    """Coordinates autonomous BFS exploration, auth-wall pause/resume, and Knowledge Maps."""

    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: sessionmaker[Session],
        clock: Clock,
        audit: AuditLogger,
        artifact_store: LocalArtifactStore,
        session_store: EncryptedSessionStore,
        engine_pool: PlaywrightEnginePool,
        job_runner: JobRunner,
        sse_hub: SseHub,
        llm_provider: LlmProvider,
        vault: Any,
    ) -> None:
        self._settings = settings
        self._session_factory = session_factory
        self._clock = clock
        self._audit = audit
        self._artifact_store = artifact_store
        self._session_store = session_store
        self._engine_pool = engine_pool
        self._job_runner = job_runner
        self._sse_hub = sse_hub
        self._llm_provider = llm_provider
        self._vault = vault
        self._live_meta: dict[str, dict[str, object]] = {}
        self._meta_project: dict[str, str] = {}

    def clear_project_meta(self, project_id: str) -> None:
        """Evict cached in-memory live crawl metadata belonging to a deleted project."""
        for sid, pid in list(self._meta_project.items()):
            if pid == project_id:
                self._meta_project.pop(sid, None)
                self._live_meta.pop(sid, None)

    def _emit_log(
        self,
        project_id: str,
        session_id: str,
        level: str,
        message: str,
        *,
        url: str | None = None,
    ) -> None:
        payload: dict[str, object] = {"level": level, "message": message[:500]}
        if url:
            payload["url"] = scrub_url_for_audit(url) or ""
        self._sse_hub.publish(
            event_type=SseEventType.LOG_ENTRY,
            project_id=project_id,
            crawl_session_id=session_id,
            payload=payload,
        )

    def _emit_metrics(
        self,
        project_id: str,
        session_id: str,
        *,
        status: CrawlStatus,
        pages_visited: int,
        max_pages: int,
        depth: int,
        max_depth: int,
        http_requests: int,
        apis_discovered: int,
        injection_warnings: int,
        current_url: str | None,
        latest_screenshot_id: str | None = None,
    ) -> None:
        self._meta_project[session_id] = project_id
        self._live_meta[session_id] = {
            "http_requests_made": http_requests,
            "apis_discovered": apis_discovered,
            "injection_warnings_count": injection_warnings,
            "current_url": scrub_url_for_audit(current_url) if current_url else None,
            "latest_screenshot_artifact_id": latest_screenshot_id,
        }
        self._sse_hub.publish(
            event_type=SseEventType.METRICS_UPDATED,
            project_id=project_id,
            crawl_session_id=session_id,
            payload={
                "status": status.value,
                "pages_visited": pages_visited,
                "max_pages": max_pages,
                "depth": depth,
                "max_depth": max_depth,
                "http_requests_made": http_requests,
                "apis_discovered": apis_discovered,
                "injection_warnings_count": injection_warnings,
                "current_url": scrub_url_for_audit(current_url) if current_url else None,
                "latest_screenshot_artifact_id": latest_screenshot_id,
            },
        )

    def start_exploration(
        self,
        project_id: str,
        req: StartExploreRequest,
    ) -> StartExploreResponse:
        self._job_runner.assert_not_killed()
        with self._session_factory() as session:
            proj = repos.get_project(session, project_id)
            if proj is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Project not found.",
                    http_status=404,
                    retryable=False,
                )
            env = (
                repos.get_environment(session, project_id, req.environment_id)
                if req.environment_id
                else repos.get_default_environment(session, project_id)
            )
            if env is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Environment not found for project.",
                    http_status=404,
                    retryable=False,
                )
            env_type = EnvironmentType(env.env_type)
            assert_prod_not_expired(
                env_type=env_type,
                prod_expires_at=env.prod_expires_at,
                prod_revoked_at=env.prod_revoked_at,
                clock=self._clock,
            )
            allowed_origins: list[str] = json.loads(env.allowed_origins_json)
            entry_url = (req.entry_url or env.base_url).strip()
            guard = build_ssrf_guard(
                vtron_port=self._settings.port,
                base_url=env.base_url,
                allowed_origins=allowed_origins,
                allow_unregistered_public=False,
            )
            validated_entry = guard.validate_url(entry_url, require_registered_origin=True)

            # Clamp all budgets strictly to env & server ceilings
            is_prod = env_type == EnvironmentType.PROD
            env_max_pages = min(env.max_crawl_pages, 15 if is_prod else 250)
            max_pages = min(req.max_pages, env_max_pages) if req.max_pages else env_max_pages
            depth_cap = PROD_MAX_DEPTH if is_prod else DEFAULT_MAX_DEPTH
            max_depth = min(req.max_depth, depth_cap) if req.max_depth is not None else depth_cap
            req_cap = PROD_MAX_HTTP_REQUESTS if is_prod else DEFAULT_MAX_HTTP_REQUESTS
            max_http_reqs = (
                min(req.max_http_requests, req_cap) if req.max_http_requests else req_cap
            )
            time_cap = PROD_CRAWL_TIMEOUT_S if is_prod else DEFAULT_CRAWL_TIMEOUT_S
            timeout_s = min(req.timeout_s, time_cap) if req.timeout_s else time_cap

            env_id = env.id
            rate_limit = min(env.rate_limit_rps, 1.0) if is_prod else env.rate_limit_rps
            allow_self_signed = bool(env.allow_self_signed_tls)
            prod_expires_at = env.prod_expires_at
            prod_revoked_at = env.prod_revoked_at
            login_post_paths = tuple(json.loads(env.login_post_paths_json))
            max_run_cost_usd = min(proj.max_run_cost_usd, self._settings.max_run_cost_usd)

            # Validate optional credential handle belongs to this project & env
            clean_handle: str | None = None
            if req.credential_handle:
                raw_h = req.credential_handle.strip()
                if raw_h.lower().startswith("cred:"):
                    raw_h = raw_h[5:]
                cred_row = repos.get_credential_by_handle(session, project_id, raw_h)
                if cred_row is None or cred_row.environment_id != env_id:
                    raise VtronError(
                        ErrorCode.CREDENTIAL_ORIGIN_MISMATCH,
                        f"Credential handle {raw_h!r} is not bound to this environment.",
                        "Store dedicated credentials for this environment first.",
                    )
                clean_handle = raw_h

            parent_map = repos.get_latest_knowledge_map(session, project_id, env_id)
            parent_map_id = parent_map.id if parent_map else None
            env_base_url = env.base_url
            next_version = repos.next_knowledge_map_version(session, project_id, env_id)

            kmap_id = str(uuid.uuid4())
            crawl_id = str(uuid.uuid4())
            now_iso = self._clock.now_iso()

        # Enqueue job with queue-depth cap enforcement (429 RATE_LIMIT_EXCEEDED)
        job_id = self._job_runner.enqueue(
            project_id=project_id,
            job_type="explore",
            orchestrator_state="EXPLORING_APP",
            payload={
                "crawl_session_id": crawl_id,
                "knowledge_map_id": kmap_id,
                "environment_id": env_id,
                "entry_url": validated_entry.url,
                "max_pages": max_pages,
                "max_depth": max_depth,
                "max_http_requests": max_http_reqs,
                "timeout_s": timeout_s,
                "credential_handle": clean_handle,
                "run_ai_synthesis": req.run_ai_synthesis,
            },
        )

        auth_mode = AuthMode.CREDENTIAL_REF if clean_handle else AuthMode.ANONYMOUS
        with self._session_factory() as session:
            session.add(
                KnowledgeMap(
                    id=kmap_id,
                    project_id=project_id,
                    environment_id=env_id,
                    version=next_version,
                    parent_map_id=parent_map_id,
                    crawl_session_id=crawl_id,
                    app_summary_json="{}",
                    stats_json="{}",
                    is_latest=0,
                    created_at=now_iso,
                )
            )
            session.flush()
            session.add(
                CrawlSession(
                    id=crawl_id,
                    project_id=project_id,
                    environment_id=env_id,
                    knowledge_map_id=kmap_id,
                    job_id=job_id,
                    status=CrawlStatus.PENDING.value,
                    entry_url=strip_url_secrets(validated_entry.url),
                    pages_visited=0,
                    max_pages=max_pages,
                    max_depth=max_depth,
                    auth_mode=auth_mode.value,
                    created_at=now_iso,
                    updated_at=now_iso,
                )
            )
            session.commit()

        self._audit.append(
            project_id=project_id,
            actor="user",
            event_type="crawl.started",
            target_ref=validated_entry.url,
            decision=AuditDecision.INFO,
            metadata={
                "crawl_session_id": crawl_id,
                "knowledge_map_id": kmap_id,
                "max_pages": max_pages,
                "max_depth": max_depth,
                "env_type": env_type.value,
            },
        )
        self._sse_hub.publish(
            event_type=SseEventType.RUN_STATUS,
            project_id=project_id,
            crawl_session_id=crawl_id,
            payload={"status": CrawlStatus.PENDING.value, "knowledge_map_id": kmap_id},
        )

        # Launch background crawl coroutine
        self._job_runner.spawn(
            project_id=project_id,
            job_id=job_id,
            coro_factory=lambda ctrl: self._run_crawl(
                ctrl=ctrl,
                project_id=project_id,
                environment_id=env_id,
                env_type=env_type,
                base_url=env_base_url,
                allowed_origins=allowed_origins,
                allow_self_signed_tls=allow_self_signed,
                prod_expires_at=prod_expires_at,
                prod_revoked_at=prod_revoked_at,
                login_post_paths=login_post_paths,
                rate_limit_rps=rate_limit,
                entry_url=validated_entry.url,
                crawl_session_id=crawl_id,
                knowledge_map_id=kmap_id,
                knowledge_map_version=next_version,
                max_pages=max_pages,
                max_depth=max_depth,
                max_http_requests=max_http_reqs,
                timeout_s=timeout_s,
                credential_handle=clean_handle,
                run_ai_synthesis=req.run_ai_synthesis,
                max_run_cost_usd=max_run_cost_usd,
            ),
        )
        return StartExploreResponse(
            crawl_session_id=crawl_id,
            job_id=job_id,
            knowledge_map_id=kmap_id,
            status=CrawlStatus.PENDING,
        )

    async def _run_crawl(
        self,
        *,
        ctrl: JobControl,
        project_id: str,
        environment_id: str,
        env_type: EnvironmentType,
        base_url: str,
        allowed_origins: list[str],
        allow_self_signed_tls: bool,
        prod_expires_at: str | None,
        prod_revoked_at: str | None,
        login_post_paths: tuple[str, ...],
        rate_limit_rps: float,
        entry_url: str,
        crawl_session_id: str,
        knowledge_map_id: str,
        knowledge_map_version: int,
        max_pages: int,
        max_depth: int,
        max_http_requests: int,
        timeout_s: int,
        credential_handle: str | None,
        run_ai_synthesis: bool,
        max_run_cost_usd: float,
        initial_queue: list[tuple[str, int, str | None, str | None]] | None = None,
        initial_visited: set[str] | None = None,
    ) -> None:
        now_iso = self._clock.now_iso()
        with self._session_factory() as session:
            cs = repos.get_crawl_session(session, project_id, crawl_session_id)
            if cs is not None:
                cs.status = CrawlStatus.RUNNING.value
                cs.started_at = cs.started_at or now_iso
                cs.updated_at = now_iso
                session.commit()

        self._sse_hub.publish(
            event_type=SseEventType.RUN_STATUS,
            project_id=project_id,
            crawl_session_id=crawl_session_id,
            payload={"status": CrawlStatus.RUNNING.value},
        )
        self._emit_log(
            project_id,
            crawl_session_id,
            "info",
            f"Starting crawl at {scrub_url_for_audit(entry_url)}",
        )

        ssrf_guard = build_ssrf_guard(
            vtron_port=self._settings.port,
            base_url=base_url,
            allowed_origins=allowed_origins,
            allow_unregistered_public=False,
        )
        sanitizer = DataSanitizer(
            [
                self._settings.master_key.get_secret_value(),
                self._settings.admin_token.get_secret_value(),
                *(
                    [self._settings.gemini_api_key.get_secret_value()]
                    if self._settings.gemini_api_key is not None
                    else []
                ),
            ]
        )
        net_state = CrawlNetworkState(max_http_requests=max_http_requests)

        queue: deque[tuple[str, int, str | None, str | None]] = deque(
            initial_queue if initial_queue is not None else [(entry_url, 0, None, None)]
        )
        visited_keys: set[str] = set(initial_visited or set())
        template_counts: dict[str, int] = {}
        page_facts: list[CrawlPageFact] = []
        auth_blocked_urls: list[str] = []
        injection_warnings = 0
        auth_attempted = False
        latest_shot_id: str | None = None
        stop_status = CrawlStatus.COMPLETED
        stop_reason = "BFS queue exhausted cleanly."

        # Pre-seed already persisted pages if resuming
        with self._session_factory() as session:
            existing_pages, _ = repos.list_page_nodes(
                session, project_id, knowledge_map_id, limit=200
            )
            for ep in existing_pages:
                visited_keys.add(canonical_dedup_key(ep.url_raw))
                template_counts[ep.url_template] = template_counts.get(ep.url_template, 0) + 1
                page_facts.append(
                    CrawlPageFact(
                        page_id=ep.id,
                        url_template=ep.url_template,
                        page_type=ep.page_type,
                        title=ep.title,
                        requires_auth=bool(ep.requires_auth),
                        injection_suspect=bool(ep.injection_suspect),
                        notable_safety_flags=[],
                        element_count=0,
                        form_validation_hints=[],
                    )
                )

        try:
            stored_state = self._session_store.load_storage_state(
                project_id=project_id,
                environment_id=environment_id,
            )
        except Exception:
            stored_state = None

        try:
            async with asyncio.timeout(float(timeout_s)):
                async with self._engine_pool.acquire_browser() as browser:
                    async with AuthenticatingEgressProxy(
                        ssrf_guard, require_registered_origin=True
                    ) as proxy:
                        context, page = await create_isolated_context(
                            browser,
                            proxy=proxy,
                            env_type=env_type,
                            allow_self_signed_tls=allow_self_signed_tls,
                            storage_state=stored_state,
                        )
                        try:
                            await attach_route_interceptors(
                                context,
                                ssrf_guard=ssrf_guard,
                                env_type=env_type,
                                rate_limit_rps=rate_limit_rps,
                                clock=self._clock,
                                sanitizer=sanitizer,
                                state=net_state,
                                prod_expires_at=prod_expires_at,
                                prod_revoked_at=prod_revoked_at,
                                login_post_paths=login_post_paths,
                            )

                            while queue:
                                if ctrl.cancel_event.is_set():
                                    stop_status = CrawlStatus.CANCELLED
                                    stop_reason = "Cancelled by user."
                                    break

                                if ctrl.pause_event.is_set():
                                    self._update_crawl_status(
                                        project_id, crawl_session_id, CrawlStatus.PAUSED
                                    )
                                    self._sse_hub.publish(
                                        event_type=SseEventType.RUN_STATUS,
                                        project_id=project_id,
                                        crawl_session_id=crawl_session_id,
                                        payload={"status": CrawlStatus.PAUSED.value},
                                    )
                                    await ctrl.resume_gate.wait()
                                    if ctrl.cancel_event.is_set():
                                        stop_status = CrawlStatus.CANCELLED
                                        stop_reason = "Cancelled while paused."
                                        break
                                    self._update_crawl_status(
                                        project_id, crawl_session_id, CrawlStatus.RUNNING
                                    )

                                if len(page_facts) >= max_pages or net_state.budget_exceeded:
                                    stop_status = CrawlStatus.BUDGET_EXHAUSTED
                                    stop_reason = (
                                        f"Reached budget limit ({len(page_facts)}/{max_pages} "
                                        f"pages, {net_state.requests_made}/{max_http_requests} "
                                        "requests)."
                                    )
                                    break

                                assert_prod_not_expired(
                                    env_type=env_type,
                                    prod_expires_at=prod_expires_at,
                                    prod_revoked_at=prod_revoked_at,
                                    clock=self._clock,
                                )

                                url, depth, from_page_id, trigger_el_id = queue.popleft()
                                if depth > max_depth:
                                    continue

                                try:
                                    validated = ssrf_guard.validate_url(
                                        url, require_registered_origin=True
                                    )
                                except VtronError:
                                    continue

                                dedup_key = canonical_dedup_key(validated.url)
                                if dedup_key in visited_keys:
                                    continue
                                url_tpl = normalize_url_template(validated.url)
                                if template_counts.get(url_tpl, 0) >= MAX_INSTANCES_PER_TEMPLATE:
                                    continue

                                self._job_runner.heartbeat(
                                    project_id,
                                    ctrl.job_id,
                                    checkpoint={
                                        "queue": list(queue)[:50],
                                        "visited": list(visited_keys)[:200],
                                        "pages_visited": len(page_facts),
                                    },
                                )

                                pre_console = net_state.console_error_count
                                pre_failed = net_state.failed_network_count
                                net_state.current_page_id = None
                                net_state.last_resolved_doc_url = None
                                net_state.last_resolved_doc_status = 0
                                self._emit_log(
                                    project_id,
                                    crawl_session_id,
                                    "info",
                                    f"Visiting depth={depth} {url_tpl}",
                                    url=validated.url,
                                )
                                try:
                                    response = await page.goto(
                                        validated.url,
                                        wait_until="domcontentloaded",
                                        timeout=15_000,
                                    )
                                    # Wait briefly for client-side SPA hydration (up to 2.5s)
                                    for _ in range(10):
                                        try:
                                            txt_len = int(
                                                await page.evaluate(
                                                    "() => (document.body && "
                                                    "document.body.innerText || '').trim().length"
                                                )
                                            )
                                            if txt_len >= 20:
                                                break
                                        except Exception:
                                            break
                                        await asyncio.sleep(0.25)
                                except Exception as exc:
                                    self._emit_log(
                                        project_id,
                                        crawl_session_id,
                                        "warn",
                                        f"Navigation failed for {url_tpl}: {type(exc).__name__}",
                                    )
                                    continue

                                http_status = int(response.status) if response is not None else 0
                                # Use validated redirect URL if RouteInterceptor followed 3xx
                                final_url = (
                                    net_state.last_resolved_doc_url
                                    if net_state.last_resolved_doc_url
                                    and str(page.url).rstrip("/") == validated.url.rstrip("/")
                                    else str(page.url)
                                )
                                final_safe = strip_url_secrets(final_url)
                                final_tpl = normalize_url_template(final_url)

                                # Capture live getComputedStyle hidden nodes & visible password flag
                                try:
                                    (
                                        raw_html,
                                        extra_hidden_texts,
                                        extra_hidden_count,
                                        has_vis_pw,
                                    ) = await capture_sanitized_page_html(page)
                                    override_pw: bool | None = has_vis_pw
                                except Exception:
                                    raw_html = await page.content()
                                    extra_hidden_texts = []
                                    extra_hidden_count = 0
                                    override_pw = None
                                snap = extract_dom_a11y_from_html(
                                    raw_html,
                                    url=final_url,
                                    http_status=http_status or 200,
                                    sanitizer=sanitizer,
                                    item_id=crawl_session_id,
                                    extra_hidden_texts=extra_hidden_texts,
                                    extra_hidden_count=extra_hidden_count,
                                    override_has_password=override_pw,
                                )
                                # Ground-truth fallback for document.title on JS-rendered SPAs
                                if not snap.title:
                                    try:
                                        live_title = sanitizer.scrub_text(
                                            str(await page.title() or "").strip()
                                        )[:200]
                                        if live_title:
                                            snap_inj = snap.injection_suspect
                                            snap_srcs = list(snap.injection_sources)
                                            if detect_prompt_injection(live_title):
                                                snap_inj = True
                                                if "title" not in snap_srcs:
                                                    snap_srcs.append("title")
                                            snap = dataclasses.replace(
                                                snap,
                                                title=live_title,
                                                injection_suspect=snap_inj,
                                                injection_sources=snap_srcs,
                                            )
                                    except Exception:
                                        pass

                                has_captcha = bool(_CAPTCHA_OR_MFA_RE.search(snap.visible_text))
                                is_auth_wall = (
                                    http_status in {401, 403}
                                    or snap.has_password_input
                                    or (
                                        bool(_LOGIN_PATH_RE.search(final_url))
                                        and not bool(_LOGIN_PATH_RE.search(validated.url))
                                    )
                                )

                                if is_auth_wall:
                                    if (
                                        credential_handle
                                        and not auth_attempted
                                        and not has_captcha
                                        and snap.has_password_input
                                    ):
                                        auth_attempted = True
                                        try:
                                            _ok, _masked = await browser_fill_credential(
                                                page=page,
                                                session_factory=self._session_factory,
                                                vault=self._vault,
                                                sanitizer=sanitizer,
                                                clock=self._clock,
                                                project_id=project_id,
                                                environment_id=environment_id,
                                                credential_ref=credential_handle,
                                                submit_form=True,
                                            )
                                            await asyncio.sleep(0.3)
                                            state_obj = await context.storage_state()
                                            self._session_store.save_storage_state(
                                                project_id=project_id,
                                                environment_id=environment_id,
                                                storage_state=state_obj,
                                            )
                                            self._emit_log(
                                                project_id,
                                                crawl_session_id,
                                                "info",
                                                "Authenticated via vaulted handle; "
                                                "saved encrypted session.",
                                            )
                                            # Re-queue original URL to capture post-login page!
                                            queue.appendleft(
                                                (validated.url, depth, from_page_id, trigger_el_id)
                                            )
                                            continue
                                        except VtronError as exc:
                                            self._emit_log(
                                                project_id,
                                                crawl_session_id,
                                                "warn",
                                                f"Credential fill halted: {exc.error_code.value}",
                                            )

                                    # Pause cleanly into paused_auth and ask operator!
                                    blocked_safe = scrub_url_for_audit(final_url) or final_tpl
                                    auth_blocked_urls.append(blocked_safe)
                                    stop_status = CrawlStatus.PAUSED_AUTH
                                    stop_reason = (
                                        "CAPTCHA/MFA challenge detected."
                                        if has_captcha
                                        else "Authentication wall hit; credentials required."
                                    )
                                    self._save_checkpoint(
                                        project_id,
                                        ctrl.job_id,
                                        {
                                            "queue": [
                                                (
                                                    validated.url,
                                                    depth,
                                                    from_page_id,
                                                    trigger_el_id,
                                                ),
                                                *list(queue)[:50],
                                            ],
                                            "visited": list(visited_keys)[:200],
                                            "pages_visited": len(page_facts),
                                        },
                                    )
                                    self._sse_hub.publish(
                                        event_type=SseEventType.APPROVAL_REQUESTED,
                                        project_id=project_id,
                                        crawl_session_id=crawl_session_id,
                                        payload={
                                            "error_code": ErrorCode.AUTH_WALL_DETECTED.value,
                                            "reason": stop_reason,
                                            "blocked_url": scrub_url_for_audit(final_url),
                                        },
                                    )
                                    self._audit.append(
                                        project_id=project_id,
                                        actor="agent:app_exploration_agent",
                                        event_type="crawl.paused_auth",
                                        target_ref=final_url,
                                        decision=AuditDecision.WARN,
                                        metadata={
                                            "crawl_session_id": crawl_session_id,
                                            "has_captcha": has_captcha,
                                        },
                                    )
                                    break

                                # Capture bounded viewport screenshot (<= 1280px)
                                shot_artifact_id: str | None = None
                                try:
                                    png_bytes = await page.screenshot(type="png", full_page=False)
                                    shot_artifact_id = self._persist_screenshot(
                                        project_id, crawl_session_id, png_bytes
                                    )
                                    if shot_artifact_id:
                                        latest_shot_id = shot_artifact_id
                                        self._sse_hub.publish(
                                            event_type=SseEventType.SCREENSHOT_CAPTURED,
                                            project_id=project_id,
                                            crawl_session_id=crawl_session_id,
                                            payload={
                                                "artifact_id": shot_artifact_id,
                                                "url_template": final_tpl,
                                            },
                                        )
                                except VtronError as exc:
                                    if exc.error_code == ErrorCode.DISK_QUOTA_EXCEEDED:
                                        self._emit_log(
                                            project_id,
                                            crawl_session_id,
                                            "warn",
                                            "Disk quota exceeded; skipping further screenshots.",
                                        )
                                except Exception:
                                    pass

                                if snap.injection_suspect:
                                    injection_warnings += 1
                                    self._audit.append(
                                        project_id=project_id,
                                        actor="agent:app_exploration_agent",
                                        event_type="PROMPT_INJECTION_DETECTED",
                                        target_ref=final_url,
                                        decision=AuditDecision.WARN,
                                        metadata={
                                            "sources": snap.injection_sources,
                                            "stripped_hidden_count": snap.stripped_hidden_count,
                                        },
                                    )
                                    self._emit_log(
                                        project_id,
                                        crawl_session_id,
                                        "warn",
                                        f"Injection flagged & hidden DOM stripped on {final_tpl}",
                                    )

                                page_id = self._persist_page_and_elements(
                                    project_id=project_id,
                                    knowledge_map_id=knowledge_map_id,
                                    url_raw=final_safe,
                                    url_template=final_tpl,
                                    http_status=http_status,
                                    snap=snap,
                                    requires_auth=False,
                                    screenshot_artifact_id=shot_artifact_id,
                                    console_error_count=max(
                                        0, net_state.console_error_count - pre_console
                                    ),
                                    failed_network_count=max(
                                        0, net_state.failed_network_count - pre_failed
                                    ),
                                    depth=depth,
                                    from_page_id=from_page_id,
                                    trigger_element_id=trigger_el_id,
                                )
                                # Attribute any API calls observed on this page to real page_id
                                net_state.current_page_id = page_id
                                for api_rec in net_state.discovered_apis.values():
                                    if api_rec.observed_from_page_id is None:
                                        api_rec.observed_from_page_id = page_id

                                # Emit BUDGET_WARNING SSE once when >= 80% of page/request cap used
                                if not net_state.budget_warning_emitted and (
                                    len(page_facts) + 1 >= int(0.8 * max_pages)
                                    or net_state.requests_made >= int(0.8 * max_http_requests)
                                ):
                                    net_state.budget_warning_emitted = True
                                    self._sse_hub.publish(
                                        event_type=SseEventType.BUDGET_WARNING,
                                        project_id=project_id,
                                        crawl_session_id=crawl_session_id,
                                        payload={
                                            "pages_visited": len(page_facts) + 1,
                                            "max_pages": max_pages,
                                            "http_requests_made": net_state.requests_made,
                                            "max_http_requests": max_http_requests,
                                        },
                                    )

                                visited_keys.add(dedup_key)
                                visited_keys.add(canonical_dedup_key(final_url))
                                template_counts[final_tpl] = template_counts.get(final_tpl, 0) + 1

                                notable_flags = sorted(
                                    {
                                        e.safety_flag.value
                                        for e in snap.elements
                                        if e.safety_flag != SafetyFlag.SAFE
                                    }
                                )
                                val_hints: list[str] = []
                                for e in snap.elements:
                                    if (
                                        e.element_kind == ElementKind.INPUT
                                        and e.input_type == "text"
                                        and "email" in e.accessible_name.lower()
                                    ):
                                        val_hints.append(
                                            f"Email '{e.accessible_name}' on {final_tpl} "
                                            "uses type=text"
                                        )
                                page_facts.append(
                                    CrawlPageFact(
                                        page_id=page_id,
                                        url_template=final_tpl,
                                        page_type=snap.page_type.value,
                                        title=snap.title,
                                        requires_auth=False,
                                        injection_suspect=snap.injection_suspect,
                                        notable_safety_flags=notable_flags,
                                        element_count=len(snap.elements),
                                        form_validation_hints=val_hints[:5],
                                    )
                                )

                                # Queue ONLY safe same-origin links!
                                if depth + 1 <= max_depth:
                                    for el in snap.elements:
                                        if el.element_kind != ElementKind.LINK or not el.href:
                                            continue
                                        if el.safety_flag != SafetyFlag.SAFE:
                                            continue
                                        candidate = urljoin(final_url, el.href)
                                        # Strip fragment unless SPA hash route
                                        cand_parts = urlsplit(candidate)
                                        if not cand_parts.fragment.startswith("/"):
                                            candidate = candidate.split("#", 1)[0]
                                        try:
                                            cval = ssrf_guard.validate_url(
                                                candidate, require_registered_origin=True
                                            )
                                        except VtronError:
                                            continue
                                        ckey = canonical_dedup_key(cval.url)
                                        ctpl = normalize_url_template(cval.url)
                                        if (
                                            ckey not in visited_keys
                                            and template_counts.get(ctpl, 0)
                                            < MAX_INSTANCES_PER_TEMPLATE
                                        ):
                                            queue.append(
                                                (cval.url, depth + 1, page_id, el.element_ref)
                                            )

                                self._update_crawl_progress(
                                    project_id, crawl_session_id, len(page_facts)
                                )
                                self._emit_metrics(
                                    project_id,
                                    crawl_session_id,
                                    status=CrawlStatus.RUNNING,
                                    pages_visited=len(page_facts),
                                    max_pages=max_pages,
                                    depth=depth,
                                    max_depth=max_depth,
                                    http_requests=net_state.requests_made,
                                    apis_discovered=len(net_state.discovered_apis),
                                    injection_warnings=injection_warnings,
                                    current_url=final_url,
                                    latest_screenshot_id=latest_shot_id,
                                )
                        finally:
                            try:
                                await context.close()
                            except Exception:
                                pass
        except TimeoutError:
            stop_status = CrawlStatus.BUDGET_EXHAUSTED
            stop_reason = f"Crawl timed out after {timeout_s}s."
        except asyncio.CancelledError:
            stop_status = CrawlStatus.CANCELLED
            stop_reason = "Crawl cancelled."
            self._finalize_crawl(
                project_id=project_id,
                environment_id=environment_id,
                crawl_session_id=crawl_session_id,
                knowledge_map_id=knowledge_map_id,
                status=stop_status,
                pages_visited=len(page_facts),
                net_state=net_state,
                page_facts=page_facts,
                app_summary={"stop_reason": stop_reason},
                error_summary=stop_reason,
                job_id=ctrl.job_id,
            )
            raise
        except VtronError as exc:
            stop_status = CrawlStatus.FAILED
            stop_reason = f"{exc.error_code.value}: {exc.message}"
        except Exception as exc:
            logger.warning("crawl_failed", session_id=crawl_session_id, error=type(exc).__name__)
            stop_status = CrawlStatus.FAILED
            stop_reason = f"Unexpected crawl failure ({type(exc).__name__})."

        # Persist discovered API endpoints (keys ONLY — never values!)
        api_facts = self._persist_apis(project_id, knowledge_map_id, net_state)

        # Synthesize Agent 2 output (deterministic when run_ai_synthesis=False)
        summary_dict: dict[str, object] = {"stop_reason": stop_reason}
        if stop_status in {
            CrawlStatus.COMPLETED,
            CrawlStatus.BUDGET_EXHAUSTED,
            CrawlStatus.PAUSED_AUTH,
        }:
            try:
                if run_ai_synthesis and stop_status != CrawlStatus.PAUSED_AUTH:
                    out, llm_mode, pver = await run_app_exploration_synthesis(
                        prompts_dir=self._settings.prompts_dir,
                        llm_provider=self._llm_provider,
                        sanitizer=sanitizer,
                        project_id=project_id,
                        environment_id=environment_id,
                        knowledge_map_id=knowledge_map_id,
                        knowledge_map_version=knowledge_map_version,
                        crawl_session_id=crawl_session_id,
                        entry_url=entry_url,
                        env_type=env_type.value,
                        is_prod_read_only=(env_type == EnvironmentType.PROD),
                        max_pages=max_pages,
                        max_depth=max_depth,
                        credential_handle=(
                            f"cred:{credential_handle}" if credential_handle else None
                        ),
                        pages=page_facts,
                        apis=api_facts,
                        auth_blocked_urls=auth_blocked_urls,
                        injection_warnings_count=injection_warnings,
                        app_notes=stop_reason,
                        max_run_cost_usd=max_run_cost_usd,
                    )
                    summary_dict = out.model_dump()
                    summary_dict["llm_mode_used"] = llm_mode
                    summary_dict["prompt_version"] = pver
                else:
                    det = build_deterministic_exploration_output(
                        knowledge_map_id=knowledge_map_id,
                        knowledge_map_version=knowledge_map_version,
                        crawl_session_id=crawl_session_id,
                        pages=page_facts,
                        apis=api_facts,
                        auth_blocked_urls=auth_blocked_urls,
                        injection_warnings_count=injection_warnings,
                        app_notes=stop_reason,
                    )
                    summary_dict = det.model_dump()
                    summary_dict["llm_mode_used"] = "deterministic_offline"
            except VtronError as exc:
                # Fail closed on CASSETTE_MISS / UNKNOWN_MODEL_PRICING / BUDGET_EXHAUSTED!
                stop_status = CrawlStatus.FAILED
                stop_reason = f"{exc.error_code.value}: {exc.message}"
                summary_dict = {"stop_reason": stop_reason, "error_code": exc.error_code.value}

        self._finalize_crawl(
            project_id=project_id,
            environment_id=environment_id,
            crawl_session_id=crawl_session_id,
            knowledge_map_id=knowledge_map_id,
            status=stop_status,
            pages_visited=len(page_facts),
            net_state=net_state,
            page_facts=page_facts,
            app_summary=summary_dict,
            error_summary=(
                stop_reason
                if stop_status in {CrawlStatus.FAILED, CrawlStatus.PAUSED_AUTH}
                else None
            ),
            job_id=ctrl.job_id,
        )
        self._emit_metrics(
            project_id,
            crawl_session_id,
            status=stop_status,
            pages_visited=len(page_facts),
            max_pages=max_pages,
            depth=0,
            max_depth=max_depth,
            http_requests=net_state.requests_made,
            apis_discovered=len(api_facts),
            injection_warnings=injection_warnings,
            current_url=None,
            latest_screenshot_id=latest_shot_id,
        )
        self._sse_hub.publish(
            event_type=SseEventType.RUN_STATUS,
            project_id=project_id,
            crawl_session_id=crawl_session_id,
            payload={
                "status": stop_status.value,
                "knowledge_map_id": knowledge_map_id,
                "pages_visited": len(page_facts),
                "apis_discovered": len(api_facts),
                "reason": stop_reason,
            },
        )
        self._emit_log(
            project_id,
            crawl_session_id,
            "info" if stop_status == CrawlStatus.COMPLETED else "warn",
            f"Crawl ended with status={stop_status.value}: {stop_reason}",
        )

    def _persist_screenshot(
        self, project_id: str, crawl_session_id: str, png_bytes: bytes
    ) -> str:
        import hashlib

        digest = hashlib.sha256(png_bytes).hexdigest()
        with self._session_factory() as session:
            existing = repos.get_project_artifact_by_sha(session, project_id, digest)
            if existing is not None:
                return existing.id

        stored = self._artifact_store.write_bytes(
            project_id,
            f"crawl-{crawl_session_id[:8]}-{digest[:12]}.png",
            png_bytes,
            declared_mime="image/png",
        )
        art_id = str(uuid.uuid4())
        now_iso = self._clock.now_iso()
        with self._session_factory() as session:
            session.add(
                EvidenceArtifact(
                    id=art_id,
                    project_id=project_id,
                    artifact_type=ArtifactType.SCREENSHOT.value,
                    storage_path=stored.storage_path,
                    mime_type=stored.mime_type,
                    byte_size=stored.byte_size,
                    sha256_hash=stored.sha256_hash,
                    redacted=1,
                    pinned_retain=0,
                    created_at=now_iso,
                )
            )
            session.commit()
        return art_id

    def _persist_page_and_elements(
        self,
        *,
        project_id: str,
        knowledge_map_id: str,
        url_raw: str,
        url_template: str,
        http_status: int,
        snap: Any,
        requires_auth: bool,
        screenshot_artifact_id: str | None,
        console_error_count: int,
        failed_network_count: int,
        depth: int,
        from_page_id: str | None,
        trigger_element_id: str | None,
    ) -> str:
        page_id = str(uuid.uuid4())
        now_iso = self._clock.now_iso()
        with self._session_factory() as session:
            session.add(
                PageNode(
                    id=page_id,
                    project_id=project_id,
                    knowledge_map_id=knowledge_map_id,
                    url_raw=url_raw[:1024],
                    url_template=url_template[:500],
                    http_status=http_status or 200,
                    title=snap.title,
                    page_type=snap.page_type.value,
                    requires_auth=1 if requires_auth else 0,
                    dom_signature_hash=snap.dom_signature_hash,
                    content_fingerprint=snap.content_fingerprint,
                    a11y_summary_json=json.dumps(
                        {
                            "stripped_hidden_count": snap.stripped_hidden_count,
                            "element_count": len(snap.elements),
                            "injection_sources": snap.injection_sources,
                            "headings": snap.headings[:6],
                            "visible_summary": snap.visible_text[:500],
                            "truncated": snap.truncated,
                        },
                        separators=(",", ":"),
                    ),
                    trust_level="untrusted_derived",
                    injection_suspect=1 if snap.injection_suspect else 0,
                    screenshot_artifact_id=screenshot_artifact_id,
                    console_error_count=max(0, console_error_count),
                    failed_network_count=max(0, failed_network_count),
                    depth=depth,
                    created_at=now_iso,
                )
            )
            session.flush()
            for el in snap.elements:
                session.add(
                    InteractiveElement(
                        id=str(uuid.uuid4()),
                        project_id=project_id,
                        page_node_id=page_id,
                        element_ref=el.element_ref,
                        tag=el.tag[:32],
                        role=el.role[:48],
                        accessible_name=el.accessible_name[:256],
                        element_kind=el.element_kind.value,
                        locator_candidates_json=json.dumps(
                            el.locator_candidates, separators=(",", ":")
                        ),
                        form_group_id=el.form_group_id,
                        input_type=el.input_type,
                        is_required=1 if el.is_required else 0,
                        validation_attrs_json=json.dumps(
                            el.validation_attrs, separators=(",", ":")
                        ),
                        safety_flag=el.safety_flag.value,
                        created_at=now_iso,
                    )
                )
            if from_page_id is not None:
                from sqlalchemy import select as _select

                db_trigger_id: str | None = None
                if trigger_element_id and len(trigger_element_id) == 36:
                    # Verify UUID actually belongs to (project_id, from_page_id)!
                    db_trigger_id = session.scalar(
                        _select(InteractiveElement.id)
                        .where(
                            InteractiveElement.project_id == project_id,
                            InteractiveElement.page_node_id == from_page_id,
                            InteractiveElement.id == trigger_element_id,
                        )
                        .limit(1)
                    )
                elif trigger_element_id:
                    db_trigger_id = session.scalar(
                        _select(InteractiveElement.id)
                        .where(
                            InteractiveElement.project_id == project_id,
                            InteractiveElement.page_node_id == from_page_id,
                            InteractiveElement.element_ref == trigger_element_id,
                        )
                        .limit(1)
                    )
                session.add(
                    WorkflowEdge(
                        id=str(uuid.uuid4()),
                        project_id=project_id,
                        knowledge_map_id=knowledge_map_id,
                        from_page_id=from_page_id,
                        to_page_id=page_id,
                        trigger_element_id=db_trigger_id,
                        action_type=WorkflowActionType.LINK_NAV.value,
                        label_summary=f"Navigate to {url_template}"[:200],
                        observed_status=http_status or 200,
                        created_at=now_iso,
                    )
                )
            session.commit()
        return page_id

    def _persist_apis(
        self, project_id: str, knowledge_map_id: str, net_state: CrawlNetworkState
    ) -> list[CrawlApiFact]:
        now_iso = self._clock.now_iso()
        facts: list[CrawlApiFact] = []
        with self._session_factory() as session:
            for rec in net_state.discovered_apis.values():
                session.add(
                    ApiEndpoint(
                        id=str(uuid.uuid4()),
                        project_id=project_id,
                        knowledge_map_id=knowledge_map_id,
                        method=rec.method,
                        path_template=rec.path_template,
                        sample_status=rec.sample_status,
                        content_type=rec.content_type,
                        requires_auth=1 if rec.requires_auth else 0,
                        request_keys_json=json.dumps(rec.request_keys, separators=(",", ":")),
                        response_keys_json=json.dumps(rec.response_keys, separators=(",", ":")),
                        observed_from_page_id=rec.observed_from_page_id,
                        safety_class=rec.safety_class.value,
                        created_at=now_iso,
                    )
                )
                facts.append(
                    CrawlApiFact(
                        method=rec.method,
                        path_template=rec.path_template,
                        sample_status=rec.sample_status,
                        requires_auth=rec.requires_auth,
                        request_keys=rec.request_keys,
                        response_keys=rec.response_keys,
                    )
                )
            session.commit()
        return facts

    def _update_crawl_status(
        self, project_id: str, crawl_session_id: str, status: CrawlStatus
    ) -> None:
        with self._session_factory() as session:
            cs = repos.get_crawl_session(session, project_id, crawl_session_id)
            if cs is not None:
                cs.status = status.value
                cs.updated_at = self._clock.now_iso()
                session.commit()

    def _update_crawl_progress(
        self, project_id: str, crawl_session_id: str, pages_visited: int
    ) -> None:
        with self._session_factory() as session:
            cs = repos.get_crawl_session(session, project_id, crawl_session_id)
            if cs is not None:
                cs.pages_visited = pages_visited
                cs.updated_at = self._clock.now_iso()
                session.commit()

    def _save_checkpoint(
        self, project_id: str, job_id: str, checkpoint: dict[str, object]
    ) -> None:
        self._job_runner.heartbeat(project_id, job_id, checkpoint=checkpoint)

    def _finalize_crawl(
        self,
        *,
        project_id: str,
        environment_id: str,
        crawl_session_id: str,
        knowledge_map_id: str,
        status: CrawlStatus,
        pages_visited: int,
        net_state: CrawlNetworkState,
        page_facts: list[CrawlPageFact],
        app_summary: dict[str, object],
        error_summary: str | None,
        job_id: str,
    ) -> None:
        now_iso = self._clock.now_iso()
        with self._session_factory() as session:
            kmap = repos.get_knowledge_map(session, project_id, knowledge_map_id)
            if kmap is not None:
                kmap.app_summary_json = json.dumps(app_summary, separators=(",", ":"))
                kmap.stats_json = json.dumps(
                    {
                        "page_count": len(page_facts),
                        "api_count": len(net_state.discovered_apis),
                        "http_requests_made": net_state.requests_made,
                        "blocked_requests": net_state.blocked_requests,
                        "injection_warnings": sum(1 for p in page_facts if p.injection_suspect),
                    },
                    separators=(",", ":"),
                )
                # Do NOT overwrite a prior populated latest map with an empty paused_auth snapshot
                should_promote = status in {
                    CrawlStatus.COMPLETED,
                    CrawlStatus.BUDGET_EXHAUSTED,
                } or (status == CrawlStatus.PAUSED_AUTH and len(page_facts) > 0)
                if should_promote:
                    repos.mark_knowledge_map_latest(
                        session, project_id, environment_id, knowledge_map_id
                    )
            cs = repos.get_crawl_session(session, project_id, crawl_session_id)
            if cs is not None:
                cs.status = status.value
                cs.pages_visited = pages_visited
                cs.analysis_summary_json = json.dumps(app_summary, separators=(",", ":"))
                cs.error_summary = error_summary[:500] if error_summary else None
                cs.updated_at = now_iso
                if status != CrawlStatus.PAUSED_AUTH:
                    cs.completed_at = now_iso
            session.commit()

        job_status = (
            "paused"
            if status == CrawlStatus.PAUSED_AUTH
            else (
                "cancelled"
                if status == CrawlStatus.CANCELLED
                else ("failed" if status == CrawlStatus.FAILED else "completed")
            )
        )
        self._job_runner.heartbeat(
            project_id,
            job_id,
            status=job_status,
            error_summary=error_summary,
        )

    def pause_crawl(self, project_id: str, session_id: str) -> CrawlSessionResponse:
        with self._session_factory() as session:
            cs = repos.get_crawl_session(session, project_id, session_id)
            if cs is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Crawl session not found.",
                    http_status=404,
                    retryable=False,
                )
            job_id = cs.job_id
        if job_id:
            self._job_runner.pause(project_id, job_id)
        self._update_crawl_status(project_id, session_id, CrawlStatus.PAUSED)
        return self.get_crawl_session(project_id, session_id)

    def resume_crawl(
        self,
        project_id: str,
        session_id: str,
        *,
        credential_handle: str | None = None,
    ) -> CrawlSessionResponse:
        self._job_runner.assert_not_killed()
        from sqlalchemy import update as _sa_update

        with self._session_factory() as session:
            cs = repos.get_crawl_session(session, project_id, session_id)
            if cs is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Crawl session not found.",
                    http_status=404,
                    retryable=False,
                )
            job = repos.get_job(session, project_id, cs.job_id) if cs.job_id else None
            env = repos.get_environment(session, project_id, cs.environment_id)
            proj = repos.get_project(session, project_id)
            if env is None or proj is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Project or environment not found.",
                    http_status=404,
                    retryable=False,
                )
            cur_status = CrawlStatus(cs.status)
            job_id = cs.job_id

            if cur_status == CrawlStatus.PAUSED and job_id:
                if self._job_runner.resume(project_id, job_id):
                    cs.status = CrawlStatus.RUNNING.value
                    cs.updated_at = self._clock.now_iso()
                    session.commit()
                    return self.get_crawl_session(project_id, session_id)

            if cur_status not in {CrawlStatus.PAUSED_AUTH, CrawlStatus.PAUSED}:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    f"Crawl session in state {cur_status.value!r} cannot be resumed.",
                    retryable=False,
                )

            payload = json.loads(job.payload_json) if job else {}
            checkpoint = json.loads(job.checkpoint_json) if job else {}
            clean_handle = credential_handle
            if clean_handle and clean_handle.lower().startswith("cred:"):
                clean_handle = clean_handle[5:]
            if clean_handle:
                cred = repos.get_credential_by_handle(session, project_id, clean_handle)
                if cred is None or cred.environment_id != env.id:
                    raise VtronError(
                        ErrorCode.CREDENTIAL_ORIGIN_MISMATCH,
                        f"Credential handle {clean_handle!r} not bound to this environment.",
                    )
            else:
                clean_handle = payload.get("credential_handle")

            # Atomic conditional state transition prevents duplicate concurrent resumes!
            upd_values: dict[str, object] = {
                "status": CrawlStatus.RUNNING.value,
                "updated_at": self._clock.now_iso(),
            }
            if clean_handle:
                upd_values["auth_mode"] = AuthMode.CREDENTIAL_REF.value
            res = session.execute(
                _sa_update(CrawlSession)
                .where(
                    CrawlSession.project_id == project_id,
                    CrawlSession.id == session_id,
                    CrawlSession.status.in_(
                        (CrawlStatus.PAUSED_AUTH.value, CrawlStatus.PAUSED.value)
                    ),
                )
                .values(**upd_values)
            )
            if int(res.rowcount or 0) != 1:  # type: ignore[attr-defined]
                session.rollback()
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Crawl session is already running or cannot be resumed concurrently.",
                    http_status=409,
                    retryable=False,
                )
            session.commit()

            env_type = EnvironmentType(env.env_type)
            allowed_origins: list[str] = json.loads(env.allowed_origins_json)
            kmap = (
                repos.get_knowledge_map(session, project_id, cs.knowledge_map_id)
                if cs.knowledge_map_id
                else None
            )
            kmap_id = cs.knowledge_map_id or str(uuid.uuid4())
            kmap_ver = kmap.version if kmap else 1
            raw_queue = checkpoint.get("queue", [])
            initial_queue = [
                (str(item[0]), int(item[1]), item[2], item[3]) for item in raw_queue
            ] or [(cs.entry_url, 0, None, None)]
            initial_visited = {str(u) for u in checkpoint.get("visited", [])}
            max_http_reqs = int(payload.get("max_http_requests", DEFAULT_MAX_HTTP_REQUESTS))
            timeout_s = int(payload.get("timeout_s", DEFAULT_CRAWL_TIMEOUT_S))
            run_ai = bool(payload.get("run_ai_synthesis", False))
            max_run_cost_usd = min(proj.max_run_cost_usd, self._settings.max_run_cost_usd)
            rate_limit = (
                min(env.rate_limit_rps, 1.0)
                if env_type == EnvironmentType.PROD
                else env.rate_limit_rps
            )
            allow_self_signed = bool(env.allow_self_signed_tls)
            prod_expires_at = env.prod_expires_at
            prod_revoked_at = env.prod_revoked_at
            login_post_paths = tuple(json.loads(env.login_post_paths_json))
            env_base = env.base_url
            env_id = env.id
            entry_url = cs.entry_url
            max_pages = cs.max_pages
            max_depth = cs.max_depth

        if job_id is None:
            job_id = self._job_runner.enqueue(
                project_id=project_id,
                job_type="explore",
                orchestrator_state="EXPLORING_APP",
                payload={"crawl_session_id": session_id, "knowledge_map_id": kmap_id},
            )
        self._job_runner.spawn(
            project_id=project_id,
            job_id=job_id,
            coro_factory=lambda ctrl: self._run_crawl(
                ctrl=ctrl,
                project_id=project_id,
                environment_id=env_id,
                env_type=env_type,
                base_url=env_base,
                allowed_origins=allowed_origins,
                allow_self_signed_tls=allow_self_signed,
                prod_expires_at=prod_expires_at,
                prod_revoked_at=prod_revoked_at,
                login_post_paths=login_post_paths,
                rate_limit_rps=rate_limit,
                entry_url=entry_url,
                crawl_session_id=session_id,
                knowledge_map_id=kmap_id,
                knowledge_map_version=kmap_ver,
                max_pages=max_pages,
                max_depth=max_depth,
                max_http_requests=max_http_reqs,
                timeout_s=timeout_s,
                credential_handle=clean_handle,
                run_ai_synthesis=run_ai,
                max_run_cost_usd=max_run_cost_usd,
                initial_queue=initial_queue,
                initial_visited=initial_visited,
            ),
        )
        return self.get_crawl_session(project_id, session_id)

    def cancel_crawl(self, project_id: str, session_id: str) -> CrawlSessionResponse:
        with self._session_factory() as session:
            cs = repos.get_crawl_session(session, project_id, session_id)
            if cs is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Crawl session not found.",
                    http_status=404,
                    retryable=False,
                )
            job_id = cs.job_id
            cs.status = CrawlStatus.CANCELLED.value
            cs.completed_at = self._clock.now_iso()
            cs.updated_at = self._clock.now_iso()
            cs.error_summary = "Cancelled by user."
            session.commit()
        if job_id:
            self._job_runner.cancel(project_id, job_id)
        self._sse_hub.publish(
            event_type=SseEventType.RUN_STATUS,
            project_id=project_id,
            crawl_session_id=session_id,
            payload={"status": CrawlStatus.CANCELLED.value},
        )
        return self.get_crawl_session(project_id, session_id)

    def list_crawl_sessions(self, project_id: str) -> list[CrawlSessionResponse]:
        with self._session_factory() as session:
            rows = repos.list_crawl_sessions(session, project_id)
            return [_crawl_to_dto(r, runtime_meta=self._live_meta.get(r.id)) for r in rows]

    def get_crawl_session(self, project_id: str, session_id: str) -> CrawlSessionResponse:
        with self._session_factory() as session:
            row = repos.get_crawl_session(session, project_id, session_id)
            if row is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Crawl session not found.",
                    http_status=404,
                    retryable=False,
                )
            return _crawl_to_dto(row, runtime_meta=self._live_meta.get(row.id))

    def list_knowledge_maps(self, project_id: str) -> list[KnowledgeMapSummaryResponse]:
        with self._session_factory() as session:
            rows = repos.list_knowledge_maps(session, project_id)
            return [_kmap_to_summary(r) for r in rows]

    def get_knowledge_map_detail(
        self,
        project_id: str,
        map_id: str,
        *,
        offset: int = 0,
        limit: int = 25,
    ) -> KnowledgeMapDetailResponse:
        bounded_limit = max(1, min(limit, 100))
        with self._session_factory() as session:
            kmap = repos.get_knowledge_map(session, project_id, map_id)
            if kmap is None:
                raise VtronError(
                    ErrorCode.SCHEMA_VALIDATION_FAILED,
                    "Knowledge map not found.",
                    http_status=404,
                    retryable=False,
                )
            pages, total_pages = repos.list_page_nodes(
                session, project_id, map_id, offset=offset, limit=bounded_limit
            )
            page_ids = [p.id for p in pages]
            elements, total_elements = repos.list_interactive_elements_for_pages(
                session, project_id, page_ids, knowledge_map_id=map_id
            )
            edges, total_edges = repos.list_workflow_edges(session, project_id, map_id)
            apis, total_apis = repos.list_api_endpoints(session, project_id, map_id)

            return KnowledgeMapDetailResponse(
                map=_kmap_to_summary(kmap),
                page_nodes=[
                    PageNodeResponse(
                        id=p.id,
                        project_id=p.project_id,
                        knowledge_map_id=p.knowledge_map_id,
                        url_raw=p.url_raw,
                        url_template=p.url_template,
                        http_status=p.http_status,
                        title=p.title,
                        page_type=PageType(p.page_type),
                        requires_auth=bool(p.requires_auth),
                        dom_signature_hash=p.dom_signature_hash,
                        content_fingerprint=p.content_fingerprint,
                        a11y_summary=(
                            json.loads(p.a11y_summary_json) if p.a11y_summary_json else {}
                        ),
                        trust_level="untrusted_derived",
                        injection_suspect=bool(p.injection_suspect),
                        screenshot_artifact_id=p.screenshot_artifact_id,
                        console_error_count=p.console_error_count,
                        failed_network_count=p.failed_network_count,
                        depth=p.depth,
                        created_at=p.created_at,
                    )
                    for p in pages
                ],
                interactive_elements=[
                    InteractiveElementResponse(
                        id=e.id,
                        project_id=e.project_id,
                        page_node_id=e.page_node_id,
                        element_ref=e.element_ref,
                        tag=e.tag,
                        role=e.role,
                        accessible_name=e.accessible_name,
                        element_kind=ElementKind(e.element_kind),
                        locator_candidates=(
                            json.loads(e.locator_candidates_json)
                            if e.locator_candidates_json
                            else []
                        ),
                        form_group_id=e.form_group_id,
                        input_type=e.input_type,
                        is_required=bool(e.is_required),
                        validation_attrs=(
                            json.loads(e.validation_attrs_json)
                            if e.validation_attrs_json
                            else {}
                        ),
                        safety_flag=SafetyFlag(e.safety_flag),
                        created_at=e.created_at,
                    )
                    for e in elements
                ],
                workflow_edges=[
                    WorkflowEdgeResponse(
                        id=ed.id,
                        project_id=ed.project_id,
                        knowledge_map_id=ed.knowledge_map_id,
                        from_page_id=ed.from_page_id,
                        to_page_id=ed.to_page_id,
                        trigger_element_id=ed.trigger_element_id,
                        action_type=WorkflowActionType(ed.action_type),
                        label_summary=ed.label_summary,
                        observed_status=ed.observed_status,
                        created_at=ed.created_at,
                    )
                    for ed in edges
                ],
                api_endpoints=[
                    ApiEndpointResponse(
                        id=a.id,
                        project_id=a.project_id,
                        knowledge_map_id=a.knowledge_map_id,
                        method=a.method,
                        path_template=a.path_template,
                        sample_status=a.sample_status,
                        content_type=a.content_type,
                        requires_auth=bool(a.requires_auth),
                        request_keys=(
                            json.loads(a.request_keys_json) if a.request_keys_json else []
                        ),
                        response_keys=(
                            json.loads(a.response_keys_json) if a.response_keys_json else []
                        ),
                        observed_from_page_id=a.observed_from_page_id,
                        safety_class=ApiSafetyClass(a.safety_class),
                        created_at=a.created_at,
                    )
                    for a in apis
                ],
                total_pages=total_pages,
                total_elements=total_elements,
                total_edges=total_edges,
                total_apis=total_apis,
                offset=offset,
                limit=bounded_limit,
                has_more=(offset + len(pages)) < total_pages,
            )
