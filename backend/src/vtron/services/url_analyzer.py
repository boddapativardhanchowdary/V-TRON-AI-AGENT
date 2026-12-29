"""Phase 1 URL analyzer: SSRF check -> pinned HTTP probe -> Playwright probe -> AI summary."""

from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from pydantic import ValidationError

from vtron.browser.context_factory import create_isolated_context
from vtron.browser.engine_pool import PlaywrightEnginePool
from vtron.browser.route_interceptor import CrawlNetworkState, attach_route_interceptors
from vtron.clock import Clock, SystemClock
from vtron.config import Settings
from vtron.errors import ErrorCode, VtronError
from vtron.llm.prompt_loader import load_agent_prompt
from vtron.llm.provider import LlmProvider, LlmRequest
from vtron.logging import get_logger
from vtron.schemas.api import (
    ExplorationPriority,
    ParsedRequirement,
    ProjectAnalysisOutput,
    TlsSummary,
)
from vtron.schemas.enums import ConnectionStatus, EnvironmentType, TestingCapability
from vtron.security.egress_proxy import AuthenticatingEgressProxy
from vtron.security.sanitizer import DataSanitizer, detect_prompt_injection
from vtron.security.ssrf_guard import CanonicalOrigin, SSRFGuard
from vtron.services.http_client import fetch_url_pinned

logger = get_logger(__name__)


def _detect_tech_hints(
    headers: dict[str, str], html_text: str, script_srcs: list[str]
) -> list[str]:
    hints: list[str] = []
    server = headers.get("server", "") or headers.get("Server", "")
    powered = headers.get("x-powered-by", "") or headers.get("X-Powered-By", "")
    combined_src = " ".join(script_srcs).lower()
    lower_html = html_text.lower()

    if server:
        hints.append(f"Server: {server[:40]}")
    if powered:
        hints.append(f"X-Powered-By: {powered[:40]}")
    if "/_next/" in combined_src or "__next" in lower_html:
        hints.append("Next.js")
    if "__nuxt" in lower_html:
        hints.append("Nuxt")
    if "ng-version" in lower_html:
        hints.append("Angular")
    if "vite" in combined_src or "@vite" in combined_src:
        hints.append("Vite")
    if 'id="root"' in lower_html or 'id="app"' in lower_html:
        hints.append("Client-side SPA shell")
    return hints[:12]


def _extract_operator_requirements(
    description: str | None,
    additional_requirements: str | None,
) -> list[ParsedRequirement]:
    lines: list[str] = []
    for raw in (additional_requirements or "", description or ""):
        for line in raw.splitlines():
            cleaned = line.strip(" -*•\t")
            if cleaned:
                lines.append(cleaned[:400])
    out: list[ParsedRequirement] = []
    for idx, text in enumerate(lines[:20], start=1):
        out.append(
            ParsedRequirement(req_key=f"REQ-{idx:02d}", summary=text, priority_hint="P2")
        )
    return out


def _safe_login_url_hint(final_url: str | None, base_url: str) -> str | None:
    if not final_url:
        return None
    final_parts = urlsplit(final_url)
    base_parts = urlsplit(base_url)
    if (final_parts.scheme.lower(), (final_parts.hostname or "").lower(), final_parts.port) != (
        base_parts.scheme.lower(),
        (base_parts.hostname or "").lower(),
        base_parts.port,
    ):
        return None
    return final_parts.path or "/"


def _build_deterministic_analysis(
    *,
    base_url: str,
    env_type: EnvironmentType,
    description: str | None,
    additional_requirements: str | None,
    has_credentials: bool,
    final_url: str | None,
    http_status: int | None,
    tls_used: bool,
    headers: dict[str, str],
    html_text: str,
    page_title: str | None,
    visible_text: str,
    script_srcs: list[str],
    has_password_input: bool,
    has_root_spa_shell: bool,
    auth_wall_detected: bool,
    injection_suspect: bool,
    error_code: ErrorCode | None,
) -> ProjectAnalysisOutput:
    risk_flags: list[str] = []
    prod_flags: list[str] = []
    auth_hints: list[str] = []

    if env_type == EnvironmentType.PROD:
        prod_flags.extend(["read_only_enforced", "rate_limit_1rps", "prod_auth_expiring"])

    if not description or not description.strip():
        risk_flags.append("missing_description")

    if injection_suspect:
        risk_flags.append("prompt_injection_suspect")

    parsed_reqs = _extract_operator_requirements(description, additional_requirements)

    if error_code is not None or (http_status is not None and http_status >= 500):
        if error_code == ErrorCode.SSRF_BLOCKED:
            risk_flags.append("ssrf_blocked")
        elif error_code == ErrorCode.SCHEME_DOWNGRADE_BLOCKED:
            risk_flags.append("scheme_downgrade_blocked")
        elif error_code == ErrorCode.RESPONSE_TOO_LARGE:
            risk_flags.append("response_too_large")
        elif http_status is not None and http_status >= 500:
            risk_flags.append("server_5xx_at_intake")
        else:
            risk_flags.append("connection_failed")
        return ProjectAnalysisOutput(
            connection_status="failed",
            final_url=final_url if http_status is not None else None,
            http_status=http_status,
            tls_summary=TlsSummary(valid=False) if tls_used else None,
            purpose_summary=None,
            detected_tech_hints=[],
            auth_wall_detected=False,
            login_url_hint=None,
            auth_hints=[],
            initial_module_hints=[],
            recommended_exploration_priorities=[],
            parsed_requirements=parsed_reqs,
            recommended_capabilities=[],
            prod_risk_flags=prod_flags[:8],
            risk_flags=risk_flags[:12],
            trust_level="operator_provided" if http_status is None else "untrusted_derived",
            injection_suspect=injection_suspect,
            next_recommended_action="fix_connection",
        )

    tech_hints = _detect_tech_hints(headers, html_text, script_srcs)
    caps = [
        TestingCapability.FUNCTIONAL,
        TestingCapability.UI,
        TestingCapability.POSITIVE,
        TestingCapability.NEGATIVE,
        TestingCapability.BOUNDARY_VALUE,
        TestingCapability.USABILITY,
    ]
    if env_type != EnvironmentType.PROD:
        caps.extend([TestingCapability.API, TestingCapability.EXPLORATORY])

    if auth_wall_detected:
        if http_status == 401:
            auth_hints.append("http_401")
        elif http_status == 403:
            auth_hints.append("http_403")
        if has_password_input:
            auth_hints.append("password_form_detected")
        if final_url and any(
            p in final_url.lower() for p in ("/login", "/signin", "/auth", "/sso")
        ):
            auth_hints.append("redirect_to_login")
        if has_credentials:
            auth_hints.append("credentials_handle_available")
        login_hint = _safe_login_url_hint(final_url, base_url)
        next_action: str = (
            "start_exploration"
            if (has_credentials and login_hint is not None)
            else "request_credentials"
        )
        return ProjectAnalysisOutput(
            connection_status="auth_required",
            final_url=final_url,
            http_status=http_status,
            tls_summary=TlsSummary(valid=True) if tls_used else None,
            purpose_summary=None,
            detected_tech_hints=tech_hints,
            auth_wall_detected=True,
            login_url_hint=login_hint,
            auth_hints=auth_hints[:8],
            initial_module_hints=[],
            recommended_exploration_priorities=[
                ExplorationPriority(
                    target=login_hint or "/",
                    priority="P1",
                    rationale=(
                        "Authenticate using authorized dedicated test credentials "
                        "before crawling protected routes."
                    ),
                )
            ],
            parsed_requirements=parsed_reqs,
            recommended_capabilities=caps[:12],
            prod_risk_flags=prod_flags[:8],
            risk_flags=risk_flags[:12],
            trust_level="untrusted_derived",
            injection_suspect=injection_suspect,
            next_recommended_action=next_action,
        )

    is_empty = not page_title and not visible_text.strip()
    priorities: list[ExplorationPriority] = []
    if has_root_spa_shell and len(visible_text.strip()) < 40:
        risk_flags.append("spa_hydration_required")
        priorities.append(
            ExplorationPriority(
                target=final_url or base_url,
                priority="P1",
                rationale="Render SPA in Playwright to inspect hydrated DOM, navigation, and APIs.",
            )
        )
    elif is_empty:
        risk_flags.append("empty_body")
        priorities.append(
            ExplorationPriority(
                target=final_url or base_url,
                priority="P1",
                rationale="Open entry URL in Playwright to verify rendering and console errors.",
            )
        )
    else:
        priorities.append(
            ExplorationPriority(
                target=final_url or base_url,
                priority="P1",
                rationale="Crawl entry page navigation, forms, and interactive workflows.",
            )
        )

    purpose = (
        f"Page title: {page_title}"
        if page_title
        else (description.strip()[:300] if description and description.strip() else None)
    )
    return ProjectAnalysisOutput(
        connection_status="connected",
        final_url=final_url,
        http_status=http_status,
        tls_summary=TlsSummary(valid=True) if tls_used else None,
        purpose_summary=purpose,
        detected_tech_hints=tech_hints,
        auth_wall_detected=False,
        login_url_hint=None,
        auth_hints=[],
        initial_module_hints=[],
        recommended_exploration_priorities=priorities[:10],
        parsed_requirements=parsed_reqs,
        recommended_capabilities=caps[:12],
        prod_risk_flags=prod_flags[:8],
        risk_flags=risk_flags[:12],
        trust_level="untrusted_derived",
        injection_suspect=injection_suspect,
        next_recommended_action="start_exploration",
    )


async def _run_playwright_probe(
    *,
    url: str,
    ssrf_guard: SSRFGuard,
    allow_self_signed_tls: bool,
    env_type: EnvironmentType,
    timeout_s: float,
    max_concurrent_browsers: int = 2,
    browser_channel: str | None = None,
    engine_pool: PlaywrightEnginePool | None = None,
    prod_expires_at: str | None = None,
    prod_revoked_at: str | None = None,
    login_post_paths: tuple[str, ...] = (),
    clock: Clock | None = None,
    sanitizer: DataSanitizer | None = None,
) -> tuple[bool, str, bytes | None, str | None]:
    """Unified Phase 1 Playwright probe via PlaywrightEnginePool + ContextFactory + Interceptor."""
    pool = (
        engine_pool
        if engine_pool is not None
        else PlaywrightEnginePool(
            max_concurrent_browsers=max_concurrent_browsers,
            browser_channel=browser_channel,
        )
    )
    active_clock: Clock = clock if clock is not None else SystemClock()
    active_sanitizer = sanitizer if sanitizer is not None else DataSanitizer()
    state = CrawlNetworkState(max_http_requests=100)
    try:
        async with asyncio.timeout(timeout_s):
            async with pool.acquire_browser(launch_timeout_s=timeout_s) as browser:
                async with AuthenticatingEgressProxy(
                    ssrf_guard, require_registered_origin=True
                ) as proxy:
                    context, page = await create_isolated_context(
                        browser,
                        proxy=proxy,
                        env_type=env_type,
                        allow_self_signed_tls=allow_self_signed_tls,
                    )
                    try:
                        await attach_route_interceptors(
                            context,
                            ssrf_guard=ssrf_guard,
                            env_type=env_type,
                            rate_limit_rps=1.0 if env_type == EnvironmentType.PROD else 10.0,
                            clock=active_clock,
                            sanitizer=active_sanitizer,
                            state=state,
                            prod_expires_at=prod_expires_at,
                            prod_revoked_at=prod_revoked_at,
                            login_post_paths=login_post_paths,
                        )
                        await page.goto(
                            url,
                            wait_until="domcontentloaded",
                            timeout=int(timeout_s * 1000),
                        )
                        title = await page.title()
                        png_bytes = await page.screenshot(type="png", full_page=False)
                        return True, "Chromium probe succeeded.", png_bytes, (title or None)
                    finally:
                        try:
                            await context.close()
                        except Exception:
                            pass
    except VtronError as exc:
        return False, f"Browser probe unavailable: {exc.message}", None, None
    except Exception as exc:
        logger.warning("playwright_probe_failed", error_type=type(exc).__name__)
        return False, f"Browser probe unavailable: {type(exc).__name__}", None, None


@dataclass(frozen=True, slots=True)
class UrlProbeResult:
    connection_status: ConnectionStatus
    final_url: str | None
    http_status: int | None
    page_title: str | None
    auth_wall_detected: bool
    injection_suspect: bool
    browser_probe_executed: bool
    browser_probe_note: str | None
    screenshot_bytes: bytes | None
    analysis: ProjectAnalysisOutput
    error_code: ErrorCode | None
    error_message: str | None
    llm_mode_used: str | None
    prompt_version: str | None
    llm_tokens_in: int
    llm_tokens_out: int
    llm_cost_usd: float


def build_ssrf_guard(
    *,
    vtron_port: int,
    base_url: str,
    allowed_origins: list[str],
    allow_unregistered_public: bool = False,
) -> SSRFGuard:
    """Build SSRFGuard scoping egress strictly to registered origin tuples (default-deny)."""
    reg: list[CanonicalOrigin] = []
    from vtron.security.ssrf_guard import parse_and_validate_url

    base_target = parse_and_validate_url(base_url)
    reg.append(base_target.origin)
    for raw in allowed_origins:
        if raw.strip():
            reg.append(parse_and_validate_url(raw.strip()).origin)

    scoped = SSRFGuard(
        blocked_self_ports={vtron_port},
        registered_origins=reg,
        allow_unregistered_public=allow_unregistered_public,
    )
    scoped.validate_url(base_url, require_registered_origin=True)
    return scoped


async def analyze_target_url(
    *,
    settings: Settings,
    llm_provider: LlmProvider,
    project_id: str,
    environment_id: str,
    base_url: str,
    allowed_origins: list[str],
    env_type: EnvironmentType,
    allow_self_signed_tls: bool,
    description: str | None,
    additional_requirements: str | None,
    has_credentials: bool,
    credential_handles: list[str],
    run_browser_probe: bool = True,
    run_ai_analysis: bool = True,
    sanitizer: DataSanitizer | None = None,
    engine_pool: PlaywrightEnginePool | None = None,
    prod_expires_at: str | None = None,
    prod_revoked_at: str | None = None,
    login_post_paths: tuple[str, ...] = (),
    clock: Clock | None = None,
) -> UrlProbeResult:
    """Execute full Phase 1 connectivity, optional Playwright screenshot, and AI intake."""
    active_sanitizer = sanitizer if sanitizer is not None else DataSanitizer()

    try:
        ssrf_guard = build_ssrf_guard(
            vtron_port=settings.port,
            base_url=base_url,
            allowed_origins=allowed_origins,
        )
    except VtronError as exc:
        det = _build_deterministic_analysis(
            base_url=base_url,
            env_type=env_type,
            description=description,
            additional_requirements=additional_requirements,
            has_credentials=has_credentials,
            final_url=None,
            http_status=None,
            tls_used=base_url.lower().startswith("https://"),
            headers={},
            html_text="",
            page_title=None,
            visible_text="",
            script_srcs=[],
            has_password_input=False,
            has_root_spa_shell=False,
            auth_wall_detected=False,
            injection_suspect=False,
            error_code=exc.error_code,
        )
        return UrlProbeResult(
            connection_status=ConnectionStatus.FAILED,
            final_url=None,
            http_status=None,
            page_title=None,
            auth_wall_detected=False,
            injection_suspect=False,
            browser_probe_executed=False,
            browser_probe_note="Skipped due to SSRF validation failure.",
            screenshot_bytes=None,
            analysis=det,
            error_code=exc.error_code,
            error_message=exc.message,
            llm_mode_used="deterministic_intake",
            prompt_version=None,
            llm_tokens_in=0,
            llm_tokens_out=0,
            llm_cost_usd=0.0,
        )

    final_url: str | None = None
    http_status: int | None = None
    tls_used = base_url.lower().startswith("https://")
    sanitized_headers: dict[str, str] = {}
    html_text = ""
    page_title: str | None = None
    visible_text = ""
    links: list[str] = []
    script_srcs: list[str] = []
    has_password = False
    has_spa_shell = False
    auth_wall = False
    injection_suspect = False
    error_code: ErrorCode | None = None
    error_message: str | None = None

    try:
        http_res = await fetch_url_pinned(
            base_url,
            ssrf_guard=ssrf_guard,
            env_type=env_type,
            allow_self_signed_tls=allow_self_signed_tls,
            max_bytes=settings.probe_max_bytes,
            timeout_s=settings.probe_http_timeout_s,
        )
        final_url = http_res.final_url
        http_status = http_res.status_code
        tls_used = http_res.tls_used
        sanitized_headers = active_sanitizer.sanitize_headers(http_res.headers)
        html_text = http_res.body_bytes.decode("utf-8", errors="replace")
        extracted = active_sanitizer.extract_html(html_text)
        page_title = extracted.title
        visible_text = extracted.visible_text
        links = extracted.links
        script_srcs = extracted.script_srcs
        has_password = extracted.has_password_input
        has_spa_shell = extracted.has_root_spa_shell
        headers_blob = " ".join(f"{k}: {v}" for k, v in sanitized_headers.items())
        injection_suspect = (
            extracted.injection_suspect
            or detect_prompt_injection(headers_blob)
            or detect_prompt_injection(" ".join(links))
        )
        auth_wall = http_res.auth_wall_hint or has_password
    except VtronError as exc:
        error_code = exc.error_code
        error_message = exc.message

    browser_executed = False
    browser_note: str | None = None
    screenshot_bytes: bytes | None = None
    if run_browser_probe and error_code is None and final_url is not None:
        browser_executed, browser_note, screenshot_bytes, pw_title = await _run_playwright_probe(
            url=final_url,
            ssrf_guard=ssrf_guard,
            allow_self_signed_tls=allow_self_signed_tls,
            env_type=env_type,
            timeout_s=settings.probe_browser_timeout_s,
            max_concurrent_browsers=settings.max_concurrent_browsers,
            browser_channel=settings.browser_channel,
            engine_pool=engine_pool,
            prod_expires_at=prod_expires_at,
            prod_revoked_at=prod_revoked_at,
            login_post_paths=login_post_paths,
            clock=clock,
            sanitizer=active_sanitizer,
        )
        if pw_title:
            if detect_prompt_injection(pw_title):
                injection_suspect = True
            if not page_title:
                page_title = active_sanitizer.scrub_text(pw_title)[:200]
    elif not run_browser_probe:
        browser_note = "Browser probe disabled for this request."

    conn_status = (
        ConnectionStatus.FAILED
        if (error_code is not None or (http_status is not None and http_status >= 500))
        else (ConnectionStatus.AUTH_REQUIRED if auth_wall else ConnectionStatus.CONNECTED)
    )

    deterministic = _build_deterministic_analysis(
        base_url=base_url,
        env_type=env_type,
        description=description,
        additional_requirements=additional_requirements,
        has_credentials=has_credentials,
        final_url=final_url,
        http_status=http_status,
        tls_used=tls_used,
        headers=sanitized_headers,
        html_text=html_text,
        page_title=page_title,
        visible_text=visible_text,
        script_srcs=script_srcs,
        has_password_input=has_password,
        has_root_spa_shell=has_spa_shell,
        auth_wall_detected=auth_wall,
        injection_suspect=injection_suspect,
        error_code=error_code,
    )

    final_analysis = deterministic
    llm_mode_used = "deterministic_intake"
    prompt_version: str | None = None
    tokens_in = 0
    tokens_out = 0
    cost_usd = 0.0

    if run_ai_analysis and (
        settings.llm_mode == "mock_replay" or settings.gemini_api_key is not None
    ):
        prompt = load_agent_prompt(
            settings.prompts_dir, "project-analysis.md", agent_id="project_analysis_agent"
        )
        prompt_version = prompt.version
        nonce = active_sanitizer.new_nonce()
        raw_page_blob = json.dumps(
            {
                "final_url": final_url,
                "http_status": http_status,
                "title": page_title,
                "headers": sanitized_headers,
                "visible_text": visible_text[:3000],
                "links": links[:25],
                "has_password_input": has_password,
                "injection_detected_by_runtime": injection_suspect,
                "error_code": error_code.value if error_code else None,
            },
            ensure_ascii=True,
        )
        _, fenced = active_sanitizer.fence_untrusted(
            raw_page_blob, source="page", item_id=environment_id, nonce=nonce
        )
        user_payload = json.dumps(
            {
                "project_id": project_id,
                "environment_id": environment_id,
                "base_url": base_url,
                "env_type": env_type.value,
                "description": description,
                "additional_requirements": additional_requirements,
                "has_credentials": has_credentials,
                "available_credential_handles": credential_handles,
                "runtime_error": (
                    {"error_code": error_code.value, "message": error_message}
                    if error_code
                    else None
                ),
            },
            ensure_ascii=True,
        )
        user_input = (
            f"Trusted operator/runtime context:\n{user_payload}\n\n"
            f"Untrusted target application telemetry:\n{fenced}"
        )
        req = LlmRequest(
            agent_id="project_analysis_agent",
            prompt_version=prompt.version,
            model_tier="reasoning",
            system_instruction=prompt.system_instruction,
            user_input=user_input,
            response_schema=ProjectAnalysisOutput.model_json_schema(),
            max_output_tokens=4096,
            project_id=project_id,
            run_id=f"probe:{environment_id}:{uuid.uuid4().hex[:8]}",
            max_run_cost_usd=settings.max_run_cost_usd,
        )
        try:
            resp = await llm_provider.generate(req)
            parsed_out = ProjectAnalysisOutput.model_validate_json(resp.text)
            # Runtime ground-truth invariants: LLM may NEVER override verified probe telemetry
            safe_login_hint = _safe_login_url_hint(parsed_out.login_url_hint, base_url)
            raw_hint = parsed_out.login_url_hint
            if (
                raw_hint
                and raw_hint.startswith("/")
                and not raw_hint.startswith("//")
                and "\\" not in raw_hint
            ):
                hint_parts = urlsplit(raw_hint)
                if not hint_parts.scheme and not hint_parts.netloc:
                    safe_login_hint = hint_parts.path or "/"
            effective_injection = injection_suspect or parsed_out.injection_suspect
            risk_flags = list(parsed_out.risk_flags)
            if effective_injection and "prompt_injection_suspect" not in risk_flags:
                if len(risk_flags) < 12:
                    risk_flags.append("prompt_injection_suspect")
            updates: dict[str, Any] = {
                "final_url": final_url if http_status is not None else None,
                "http_status": http_status,
                "connection_status": conn_status.value,
                "auth_wall_detected": auth_wall,
                "login_url_hint": safe_login_hint,
                "injection_suspect": effective_injection,
                "risk_flags": risk_flags[:12],
            }
            if error_code is not None or (http_status is not None and http_status >= 500):
                updates["next_recommended_action"] = "fix_connection"
            elif auth_wall and not has_credentials:
                updates["next_recommended_action"] = "request_credentials"
            final_analysis = parsed_out.model_copy(update=updates)
            llm_mode_used = resp.mode
            tokens_in = resp.usage.input_tokens
            tokens_out = resp.usage.output_tokens
            cost_usd = resp.usage.cost_usd
        except VtronError as exc:
            # Fail closed on CASSETTE_MISS, UNKNOWN_MODEL_PRICING, and BUDGET_EXHAUSTED!
            if exc.error_code in {
                ErrorCode.CASSETTE_MISS,
                ErrorCode.UNKNOWN_MODEL_PRICING,
                ErrorCode.BUDGET_EXHAUSTED,
            }:
                raise
            logger.warning("ai_analysis_fallback", error_code=exc.error_code.value)
        except ValidationError:
            logger.warning("ai_analysis_schema_invalid_fallback")

    return UrlProbeResult(
        connection_status=conn_status,
        final_url=final_url,
        http_status=http_status,
        page_title=page_title,
        auth_wall_detected=auth_wall,
        injection_suspect=final_analysis.injection_suspect or injection_suspect,
        browser_probe_executed=browser_executed,
        browser_probe_note=browser_note,
        screenshot_bytes=screenshot_bytes,
        analysis=final_analysis,
        error_code=error_code,
        error_message=error_message,
        llm_mode_used=llm_mode_used,
        prompt_version=prompt_version,
        llm_tokens_in=tokens_in,
        llm_tokens_out=tokens_out,
        llm_cost_usd=cost_usd,
    )
