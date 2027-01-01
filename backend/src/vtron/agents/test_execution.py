"""Phase 6: Bounded 11-step Autonomous Test Execution Loop (Agent 5)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from sqlalchemy.orm import Session, sessionmaker

from vtron.browser.context_factory import EncryptedSessionStore, create_isolated_context
from vtron.browser.credential_filler import browser_fill_credential
from vtron.browser.engine_pool import PlaywrightEnginePool
from vtron.browser.route_interceptor import CrawlNetworkState, attach_route_interceptors
from vtron.clock import Clock
from vtron.db import repos
from vtron.db.models import EvidenceArtifact, TestApproval, TestCase, TestExecutionStep
from vtron.errors import ErrorCode, VtronError
from vtron.schemas.enums import (
    ApprovalDecision,
    ApprovalState,
    ArtifactType,
    BrowserEngine,
    EnvironmentType,
    ExecutionStatus,
    FailureClass,
    StepStatus,
)
from vtron.schemas.wave1 import AssertionSpec, DbQueryRequest, TestStepSpec
from vtron.security.action_safety_gate import ActionContext, ActionSafetyGate
from vtron.security.artifact_store import LocalArtifactStore
from vtron.security.egress_proxy import AuthenticatingEgressProxy
from vtron.security.prod_policy import assert_prod_not_expired
from vtron.security.sanitizer import DataSanitizer
from vtron.security.ssrf_guard import SSRFGuard
from vtron.security.vault import CredentialVault
from vtron.services.db_connection_service import DbConnectionService
from vtron.services.http_client import fetch_url_pinned

MAX_API_BODY_BYTES = 16 * 1024
MAX_UPLOAD_BYTES = 2 * 1024 * 1024
_ALLOWED_UPLOAD_EXTS: frozenset[str] = frozenset({".txt", ".csv", ".json", ".png", ".jpg", ".pdf"})


def validate_synthetic_upload_fixture(
    *,
    uploads_root: Path,
    filename: str,
    expected_sha256: str,
) -> Path:
    """Restrict browser_upload_test_file strictly to SHA-256-pinned data/synthetic-uploads/."""
    if not filename or "/" in filename or "\\" in filename or ".." in filename or ":" in filename:
        raise VtronError(
            ErrorCode.UPLOAD_FIXTURE_INVALID,
            "Upload filename must be a plain basename inside data/synthetic-uploads/.",
        )
    ext = Path(filename).suffix.lower()
    if ext not in _ALLOWED_UPLOAD_EXTS:
        raise VtronError(
            ErrorCode.UPLOAD_FIXTURE_INVALID,
            f"Upload fixture extension {ext!r} is not allowlisted.",
        )
    root_real = os.path.realpath(str(uploads_root), strict=False)
    target = os.path.join(root_real, filename)
    if not os.path.isfile(target) or os.path.islink(target):
        raise VtronError(
            ErrorCode.UPLOAD_FIXTURE_INVALID,
            f"Synthetic upload fixture {filename!r} not found.",
        )
    real_target = os.path.realpath(target, strict=True)
    if os.path.commonpath([os.path.normcase(root_real), os.path.normcase(real_target)]) != (
        os.path.normcase(root_real)
    ):
        raise VtronError(
            ErrorCode.UPLOAD_FIXTURE_INVALID,
            "Upload fixture path escapes data/synthetic-uploads/.",
        )
    raw = Path(real_target).read_bytes()
    if len(raw) > MAX_UPLOAD_BYTES:
        raise VtronError(
            ErrorCode.UPLOAD_FIXTURE_INVALID,
            "Upload fixture exceeds 2 MB maximum size.",
        )
    digest = hashlib.sha256(raw).hexdigest()
    if digest.lower() != expected_sha256.strip().lower():
        raise VtronError(
            ErrorCode.UPLOAD_FIXTURE_INVALID,
            "Upload fixture SHA-256 does not match pinned checksum.",
        )
    return Path(real_target)


def verify_test_case_approval(
    case: TestCase, latest_approval: TestApproval | None
) -> None:
    """Step 1 hard invariant: approved + matching version (no unapproved/stale execution!)."""
    if case.approval_state != ApprovalState.APPROVED.value:
        if (
            latest_approval is not None
            and latest_approval.decision == ApprovalDecision.APPROVED.value
            and latest_approval.test_case_version != case.version
        ):
            raise VtronError(
                ErrorCode.STALE_TEST_APPROVAL,
                f"Test case {case.tc_code} was edited after approval "
                f"(approved v{latest_approval.test_case_version}, current v{case.version}).",
                "Re-review and re-approve the updated test case version before execution.",
            )
        raise VtronError(
            ErrorCode.UNAPPROVED_TEST_CASE,
            f"Test case {case.tc_code} is not approved (state={case.approval_state}).",
            "Approve the test case as a human reviewer before executing.",
        )
    if latest_approval is None or latest_approval.decision != ApprovalDecision.APPROVED.value:
        raise VtronError(
            ErrorCode.UNAPPROVED_TEST_CASE,
            f"Test case {case.tc_code} lacks a human test_approvals record.",
            "Record a human approval in test_approvals before executing.",
        )
    if latest_approval.test_case_version != case.version:
        raise VtronError(
            ErrorCode.STALE_TEST_APPROVAL,
            f"Stale approval for {case.tc_code}: approved v{latest_approval.test_case_version} "
            f"!= current v{case.version}.",
            "Re-approve the current test case version before execution.",
        )


def enforce_pass_assertion_invariant(
    *,
    requested_status: ExecutionStatus,
    assertion_count: int,
    passed_assertion_count: int,
    evidence_artifact_ids: list[str],
) -> ExecutionStatus:
    """Step 10 hard invariant: PASS is rejected unless >=1 assertion passed + evidence saved."""
    if requested_status == ExecutionStatus.PASS:
        if (
            assertion_count < 1
            or passed_assertion_count != assertion_count
            or not evidence_artifact_ids
        ):
            raise VtronError(
                ErrorCode.ASSERTION_REQUIRED_FOR_PASS,
                f"PASS rejected: requires assertion_count>=1, all assertions passing, and "
                f"evidence (got {passed_assertion_count}/{assertion_count}, "
                f"evidence={len(evidence_artifact_ids)}).",
                "Add explicit programmatic assertions and persisted evidence before marking PASS.",
            )
    return requested_status


def _looks_like_css_selector(hint: str) -> bool:
    s = hint.strip()
    if not s:
        return False
    return (
        s.startswith(("#", ".", "["))
        or bool(re.match(r"^[a-zA-Z][a-zA-Z0-9_-]*[\[#.:]", s))
    )


def _escape_css_attr(val: str) -> str:
    return val.replace("\\", "\\\\").replace("'", "\\'")


def _resolve_fill_locator(page: Any, target_hint: str) -> Any:
    hint = target_hint.strip()
    if _looks_like_css_selector(hint):
        return page.locator(hint).first
    esc = _escape_css_attr(hint)
    return page.locator(
        f"input[name='{esc}'], textarea[name='{esc}'], "
        f"input[placeholder*='{esc}' i], textarea[placeholder*='{esc}' i], "
        f"input[aria-label*='{esc}' i], input[type='text'], input[type='email'], textarea"
    ).first


def _resolve_click_locator(page: Any, target_hint: str) -> Any:
    hint = target_hint.strip()
    if _looks_like_css_selector(hint):
        return page.locator(hint).first
    esc = _escape_css_attr(hint)
    return page.locator(f"a:has-text('{esc}'), button:has-text('{esc}')").first


def classify_failure(exc: Exception) -> FailureClass:
    if isinstance(exc, VtronError):
        if exc.error_code in {
            ErrorCode.AUTH_WALL_DETECTED,
            ErrorCode.CREDENTIAL_ORIGIN_MISMATCH,
        }:
            return FailureClass.AUTH_FAILURE
        if exc.error_code in {ErrorCode.ENV_UNREACHABLE}:
            return FailureClass.NETWORK_FAILURE
        if exc.error_code in {
            ErrorCode.PROD_READ_ONLY_BLOCKED,
            ErrorCode.PROD_AUTH_EXPIRED,
            ErrorCode.DESTRUCTIVE_ACTION_BLOCKED,
            ErrorCode.SSRF_BLOCKED,
            ErrorCode.SCHEME_DOWNGRADE_BLOCKED,
        }:
            return FailureClass.ENVIRONMENT_FAILURE
    msg_l = str(exc).lower()
    if "err_connection" in msg_l or "err_name_not_resolved" in msg_l or "net::" in msg_l:
        return FailureClass.NETWORK_FAILURE
    if "waiting for locator" in msg_l or "strict mode violation" in msg_l or (
        "timeout" in msg_l and "locator" in msg_l
    ):
        return FailureClass.INCONCLUSIVE
    return FailureClass.ACTUAL_DEFECT


@dataclass(slots=True)
class CaseExecutionResult:
    test_case_id: str
    tc_code: str
    browser_name: str
    execution_status: ExecutionStatus
    actual_result: str
    assertion_count: int
    passed_assertion_count: int
    failure_class: FailureClass | None
    steps_executed: int
    retries_used: int
    flaky_hint: bool
    evidence_artifact_ids: list[str] = field(default_factory=list)
    blocked_reason: str | None = None


EventEmitter = Callable[[str, dict[str, object]], Awaitable[None]]


async def _run_assertion(
    spec: AssertionSpec,
    *,
    page: Any | None,
    last_api_status: int | None,
    last_api_body: str,
    project_id: str,
    db_service: DbConnectionService | None,
) -> tuple[bool, dict[str, object]]:
    atype = spec.type
    if atype == "http_status":
        if last_api_status is None:
            return False, {"type": atype, "error": "No HTTP response recorded yet."}
        lo = spec.status_min if spec.status_min is not None else int(spec.expected or 200)
        hi = spec.status_max if spec.status_max is not None else lo
        ok = lo <= last_api_status <= hi
        if ok and spec.json_key:
            try:
                parsed = json.loads(last_api_body)
                ok = isinstance(parsed, dict) and spec.json_key in parsed
            except ValueError:
                ok = False
        return ok, {"type": atype, "actual_status": last_api_status, "expected_range": [lo, hi]}

    if atype == "db_row":
        if db_service is None or not spec.db_connection_id or not spec.db_query:
            return False, {"type": atype, "error": "DB assertion missing connection/query."}
        res = await db_service.execute_readonly_query(
            project_id,
            spec.db_connection_id,
            DbQueryRequest(sql=spec.db_query, limit=50),
        )
        ok = res.row_count >= 1
        if spec.expected:
            flat = json.dumps(res.rows)
            ok = ok and (spec.expected in flat)
        return ok, {"type": atype, "row_count": res.row_count, "expected": spec.expected}

    if page is None:
        return False, {"type": atype, "error": "Browser page unavailable for DOM assertion."}

    if atype == "visible":
        sel = spec.selector or f"text={spec.expected}"
        loc = page.locator(sel).first
        ok = bool(await loc.is_visible())
        return ok, {"type": atype, "selector": sel, "visible": ok}

    if atype == "hidden":
        sel = spec.selector or f"text={spec.expected}"
        loc = page.locator(sel).first
        ok = not bool(await loc.is_visible())
        return ok, {"type": atype, "selector": sel, "hidden": ok}

    if atype == "text_contains":
        body_text = str(await page.evaluate("() => document.body ? document.body.innerText : ''"))
        ok = spec.expected.lower() in body_text.lower()
        return ok, {
            "type": atype,
            "expected": spec.expected,
            "matched": ok,
        }

    if atype == "value_equals":
        sel = spec.selector or "input"
        actual_val = str(await page.locator(sel).first.input_value())
        ok = actual_val == spec.expected
        return ok, {"type": atype, "selector": sel, "matched": ok}

    if atype == "url_matches":
        cur_url = str(page.url)
        ok = bool(re.search(spec.expected, cur_url))
        return ok, {"type": atype, "url": cur_url, "pattern": spec.expected, "matched": ok}

    if atype == "broken_images":
        broken_count = int(
            await page.evaluate(
                "() => Array.from(document.querySelectorAll('img'))"
                ".filter(img => !img.complete || img.naturalWidth === 0).length"
            )
        )
        max_allowed = int(spec.expected) if spec.expected.isdigit() else 0
        return broken_count <= max_allowed, {
            "type": atype,
            "broken_images": broken_count,
            "max_allowed": max_allowed,
        }

    if atype == "overflow_x":
        has_overflow = bool(
            await page.evaluate(
                "() => document.documentElement.scrollWidth > window.innerWidth + 1"
            )
        )
        return not has_overflow, {"type": atype, "overflow_x": has_overflow}

    if atype == "input_validation":
        sel = spec.selector or "input, textarea, select"
        meta = await page.evaluate(
            """(selector) => {
                const el = document.querySelector(selector);
                if (!el) return { found: false };
                return {
                    found: true,
                    required: el.hasAttribute('required'),
                    minlength: el.getAttribute('minlength'),
                    maxlength: el.getAttribute('maxlength'),
                    pattern: el.getAttribute('pattern'),
                    type: el.getAttribute('type') || '',
                };
            }""",
            sel,
        )
        ok = bool(meta.get("found")) and (
            bool(meta.get("required"))
            or bool(meta.get("minlength"))
            or bool(meta.get("maxlength"))
            or bool(meta.get("pattern"))
            or str(meta.get("type")).lower() == "email"
        )
        return ok, {"type": atype, "selector": sel, "meta": meta}

    return False, {"type": atype, "error": f"Unknown assertion type {atype!r}."}


async def execute_test_case_11_steps(
    *,
    session_factory: sessionmaker[Session],
    clock: Clock,
    vault: CredentialVault,
    artifact_store: LocalArtifactStore,
    session_store: EncryptedSessionStore,
    engine_pool: PlaywrightEnginePool,
    db_service: DbConnectionService | None,
    ssrf_guard: SSRFGuard,
    project_id: str,
    environment_id: str,
    env_type: EnvironmentType,
    base_url: str,
    allow_self_signed_tls: bool,
    rate_limit_rps: float,
    prod_expires_at: str | None,
    prod_revoked_at: str | None,
    login_post_paths: tuple[str, ...],
    execution_run_id: str,
    case: TestCase,
    latest_approval: TestApproval | None,
    browser_name: BrowserEngine,
    viewport: tuple[int, int] = (1280, 720),
    max_steps: int = 25,
    max_retries: int = 2,
    persist_session_state: str = "none",
    uploads_root: Path | None = None,
    cancel_check: Callable[[], bool] | None = None,
    emit_event: EventEmitter | None = None,
) -> CaseExecutionResult:
    """Execute one approved test case through the bounded 11-step autonomous loop."""
    now_iso = clock.now_iso()
    sanitizer = DataSanitizer()
    evidence_ids: list[str] = []
    assertion_count = 0
    passed_assertion_count = 0
    retries_used = 0
    flaky_hint = False
    steps_executed = 0
    last_failure_class: FailureClass | None = None
    last_error_msg: str | None = None
    vp_str = f"{viewport[0]}x{viewport[1]}"

    def _record_step(
        *,
        step_no: int,
        loop_phase: str,
        action_name: str,
        target_summary: str,
        status: StepStatus,
        assertion_executed: bool = False,
        assertion_result: dict[str, object] | None = None,
        failure_class: FailureClass | None = None,
        error_message: str | None = None,
        duration_ms: int = 0,
        screenshot_artifact_id: str | None = None,
        log_excerpt: str | None = None,
        retry_count: int = 0,
        step_flaky_hint: bool = False,
    ) -> None:
        with session_factory() as s:
            s.add(
                TestExecutionStep(
                    id=str(uuid.uuid4()),
                    project_id=project_id,
                    execution_run_id=execution_run_id,
                    test_case_id=case.id,
                    browser_name=browser_name.value,
                    browser_version=browser_name.value,
                    viewport=vp_str,
                    step_no=step_no,
                    loop_phase=loop_phase,
                    action_name=action_name,
                    target_summary=sanitizer.scrub_text(target_summary)[:300],
                    status=status.value,
                    assertion_executed=1 if assertion_executed else 0,
                    assertion_result_json=(
                        json.dumps(assertion_result) if assertion_result is not None else None
                    ),
                    failure_class=failure_class.value if failure_class else None,
                    error_message=(
                        sanitizer.scrub_text(error_message)[:500] if error_message else None
                    ),
                    duration_ms=max(0, duration_ms),
                    screenshot_artifact_id=screenshot_artifact_id,
                    log_excerpt_redacted=(
                        sanitizer.scrub_text(log_excerpt)[:1000] if log_excerpt else None
                    ),
                    retry_count=retry_count,
                    flaky_hint=1 if step_flaky_hint else 0,
                    created_at=clock.now_iso(),
                )
            )
            s.commit()

    def _save_artifact(
        filename: str, data: bytes, *, mime: str, art_type: ArtifactType
    ) -> str:
        stored = artifact_store.write_bytes(project_id, filename, data, declared_mime=mime)
        art_id = str(uuid.uuid4())
        with session_factory() as s:
            s.add(
                EvidenceArtifact(
                    id=art_id,
                    project_id=project_id,
                    execution_run_id=execution_run_id,
                    test_case_id=case.id,
                    artifact_type=art_type.value,
                    storage_path=stored.storage_path,
                    mime_type=stored.mime_type,
                    byte_size=stored.byte_size,
                    sha256_hash=stored.sha256_hash,
                    redacted=1,
                    pinned_retain=0,
                    created_at=clock.now_iso(),
                )
            )
            s.commit()
        evidence_ids.append(art_id)
        return art_id

    # --- STEP 1: Load & Verify Approval + Policy Gate ---
    try:
        verify_test_case_approval(case, latest_approval)
        assert_prod_not_expired(
            env_type=env_type,
            prod_expires_at=prod_expires_at,
            prod_revoked_at=prod_revoked_at,
            clock=clock,
        )
    except VtronError as exc:
        _record_step(
            step_no=0,
            loop_phase="1_policy",
            action_name="verify_approval_and_policy",
            target_summary=case.tc_code,
            status=StepStatus.BLOCKED,
            failure_class=FailureClass.ENVIRONMENT_FAILURE,
            error_message=f"{exc.error_code.value}: {exc.message}",
        )
        return CaseExecutionResult(
            test_case_id=case.id,
            tc_code=case.tc_code,
            browser_name=browser_name.value,
            execution_status=ExecutionStatus.BLOCKED,
            actual_result=f"{exc.error_code.value}: {exc.message}",
            assertion_count=0,
            passed_assertion_count=0,
            failure_class=FailureClass.ENVIRONMENT_FAILURE,
            steps_executed=1,
            retries_used=0,
            flaky_hint=False,
            evidence_artifact_ids=[],
            blocked_reason=exc.error_code.value,
        )

    steps = [TestStepSpec.model_validate(s) for s in json.loads(case.steps_json)][:max_steps]
    needs_browser = any(s.action not in {"api_request", "db_query"} for s in steps)
    gate = ActionSafetyGate(ssrf_guard=ssrf_guard, clock=clock, session_factory=session_factory)
    net_state = CrawlNetworkState(max_http_requests=200)
    last_api_status: int | None = None
    last_api_body = ""
    last_shot_id: str | None = None
    login_posts_used = 0

    async def _run_steps_with_page(page: Any | None) -> None:
        nonlocal assertion_count, passed_assertion_count, retries_used, flaky_hint
        nonlocal steps_executed, last_failure_class, last_error_msg
        nonlocal last_api_status, last_api_body, last_shot_id, login_posts_used

        for spec in steps:
            if cancel_check and cancel_check():
                last_failure_class = FailureClass.ENVIRONMENT_FAILURE
                last_error_msg = "Cancelled by operator / kill switch."
                break
            steps_executed += 1
            t0 = time.monotonic()
            if emit_event:
                await emit_event(
                    "step.started",
                    {
                        "test_case_id": case.id,
                        "tc_code": case.tc_code,
                        "step_no": spec.step_no,
                        "action": spec.action,
                    },
                )

            try:
                # Step 7: Pre-Action Safety & Destructive-Operation Gate (before EVERY step!)
                if spec.action == "api_request":
                    method = (spec.http_method or "GET").upper()
                    target_url = urljoin(base_url, spec.target_hint or "/")
                    gate.evaluate_and_consume(
                        ActionContext(
                            project_id=project_id,
                            execution_run_id=execution_run_id,
                            test_case_id=case.id,
                            action=f"api_request:{method}",
                            target_url=target_url,
                            method=method,
                            env_type=env_type,
                            prod_expires_at=prod_expires_at,
                            prod_revoked_at=prod_revoked_at,
                            login_post_paths=frozenset(login_post_paths),
                            prod_login_posts_used=login_posts_used,
                        )
                    )
                    res = await fetch_url_pinned(
                        target_url,
                        ssrf_guard=ssrf_guard,
                        env_type=env_type,
                        allow_self_signed_tls=allow_self_signed_tls,
                        method=method,
                        max_bytes=MAX_API_BODY_BYTES,
                        timeout_s=20.0,
                    )
                    last_api_status = res.status_code
                    last_api_body = sanitizer.scrub_text(
                        res.body_bytes.decode("utf-8", errors="replace")[:4000]
                    )
                    log_art = _save_artifact(
                        f"exec-{execution_run_id[:8]}-{spec.step_no}-api.txt",
                        (
                            f"{method} {res.final_url} -> {res.status_code}\n"
                            f"{last_api_body[:2000]}"
                        ).encode(),
                        mime="text/plain",
                        art_type=ArtifactType.NETWORK_LOG,
                    )
                    if spec.assertion_spec is not None:
                        assertion_count += 1
                        ok, detail = await _run_assertion(
                            spec.assertion_spec,
                            page=page,
                            last_api_status=last_api_status,
                            last_api_body=last_api_body,
                            project_id=project_id,
                            db_service=db_service,
                        )
                        if ok:
                            passed_assertion_count += 1
                            _record_step(
                                step_no=spec.step_no,
                                loop_phase="10_assert",
                                action_name=spec.action,
                                target_summary=spec.target_hint,
                                status=StepStatus.PASS,
                                assertion_executed=True,
                                assertion_result=detail,
                                duration_ms=int((time.monotonic() - t0) * 1000),
                                log_excerpt=f"HTTP {res.status_code}",
                            )
                        else:
                            last_failure_class = FailureClass.ACTUAL_DEFECT
                            last_error_msg = f"API assertion failed: {detail}"
                            _record_step(
                                step_no=spec.step_no,
                                loop_phase="10_assert",
                                action_name=spec.action,
                                target_summary=spec.target_hint,
                                status=StepStatus.FAIL,
                                assertion_executed=True,
                                assertion_result=detail,
                                failure_class=last_failure_class,
                                error_message=last_error_msg,
                                duration_ms=int((time.monotonic() - t0) * 1000),
                                log_excerpt=last_api_body[:500],
                            )
                            break
                    else:
                        _record_step(
                            step_no=spec.step_no,
                            loop_phase="8_execute",
                            action_name=spec.action,
                            target_summary=spec.target_hint,
                            status=StepStatus.PASS,
                            duration_ms=int((time.monotonic() - t0) * 1000),
                            log_excerpt=f"HTTP {res.status_code} ({log_art[:8]})",
                        )

                elif spec.action == "navigate":
                    assert page is not None
                    target_url = urljoin(base_url, spec.target_hint or "/")
                    gate.evaluate_and_consume(
                        ActionContext(
                            project_id=project_id,
                            execution_run_id=execution_run_id,
                            test_case_id=case.id,
                            action="navigate",
                            target_url=target_url,
                            method="GET",
                            env_type=env_type,
                            prod_expires_at=prod_expires_at,
                            prod_revoked_at=prod_revoked_at,
                            login_post_paths=frozenset(login_post_paths),
                            prod_login_posts_used=login_posts_used,
                        )
                    )
                    attempt = 0
                    step_flaky = False
                    while True:
                        try:
                            resp = await page.goto(
                                target_url, wait_until="domcontentloaded", timeout=30_000
                            )
                            last_api_status = int(resp.status) if resp is not None else 200
                            break
                        except Exception:
                            if attempt >= min(max_retries, 1):
                                raise
                            attempt += 1
                            retries_used += 1
                            step_flaky = True
                            flaky_hint = True
                    # Step 9: capture screenshot evidence
                    shot = await page.screenshot(type="png")
                    last_shot_id = _save_artifact(
                        f"exec-{execution_run_id[:8]}-{case.tc_code}-s{spec.step_no}.png",
                        shot,
                        mime="image/png",
                        art_type=ArtifactType.SCREENSHOT,
                    )
                    if emit_event:
                        await emit_event(
                            "screenshot.captured",
                            {
                                "test_case_id": case.id,
                                "artifact_id": last_shot_id,
                                "step_no": spec.step_no,
                            },
                        )
                    _record_step(
                        step_no=spec.step_no,
                        loop_phase="8_execute",
                        action_name="navigate",
                        target_summary=target_url,
                        status=StepStatus.PASS,
                        duration_ms=int((time.monotonic() - t0) * 1000),
                        screenshot_artifact_id=last_shot_id,
                        retry_count=attempt,
                        step_flaky_hint=step_flaky,
                    )

                elif spec.action == "fill_credential":
                    assert page is not None
                    cred_ref = spec.input_data_ref or str(
                        json.loads(case.test_data_json).get("credential_ref") or ""
                    )
                    # Note: trace_zip and video remain OFF during auth steps!
                    _ok, masked = await browser_fill_credential(
                        page=page,
                        session_factory=session_factory,
                        vault=vault,
                        sanitizer=sanitizer,
                        clock=clock,
                        project_id=project_id,
                        environment_id=environment_id,
                        credential_ref=cred_ref,
                        submit_form=True,
                    )
                    if env_type == EnvironmentType.PROD:
                        login_posts_used += 1
                    if masked:
                        last_shot_id = _save_artifact(
                            f"exec-{execution_run_id[:8]}-{case.tc_code}-auth{spec.step_no}.png",
                            masked,
                            mime="image/png",
                            art_type=ArtifactType.SCREENSHOT,
                        )
                    _record_step(
                        step_no=spec.step_no,
                        loop_phase="8_execute",
                        action_name="fill_credential",
                        target_summary="masked credential form",
                        status=StepStatus.PASS,
                        duration_ms=int((time.monotonic() - t0) * 1000),
                        screenshot_artifact_id=last_shot_id,
                    )

                elif spec.action == "fill":
                    assert page is not None
                    gate.evaluate_and_consume(
                        ActionContext(
                            project_id=project_id,
                            execution_run_id=execution_run_id,
                            test_case_id=case.id,
                            action="fill",
                            target_url=str(page.url),
                            method="GET",
                            intent_text=spec.target_hint,
                            env_type=env_type,
                            prod_expires_at=prod_expires_at,
                            prod_revoked_at=prod_revoked_at,
                        )
                    )
                    val = (spec.input_data_ref or "")[:1024]
                    loc = _resolve_fill_locator(page, spec.target_hint)
                    await loc.fill(val, timeout=10_000)
                    _record_step(
                        step_no=spec.step_no,
                        loop_phase="8_execute",
                        action_name="fill",
                        target_summary=spec.target_hint,
                        status=StepStatus.PASS,
                        duration_ms=int((time.monotonic() - t0) * 1000),
                    )

                elif spec.action in {"click", "press_key", "select"}:
                    assert page is not None
                    gate.evaluate_and_consume(
                        ActionContext(
                            project_id=project_id,
                            execution_run_id=execution_run_id,
                            test_case_id=case.id,
                            action=spec.action,
                            target_url=str(page.url),
                            method="GET",
                            intent_text=spec.target_hint,
                            env_type=env_type,
                            prod_expires_at=prod_expires_at,
                            prod_revoked_at=prod_revoked_at,
                        )
                    )
                    if spec.action == "press_key":
                        key = spec.input_data_ref or "Enter"
                        if key not in {
                            "Tab",
                            "Escape",
                            "Enter",
                            "Space",
                            "ArrowDown",
                            "ArrowUp",
                            "Backspace",
                        }:
                            raise VtronError(
                                ErrorCode.SCHEMA_VALIDATION_FAILED,
                                f"Key {key!r} is not allowlisted.",
                            )
                        await page.keyboard.press(key)
                    elif spec.action == "select":
                        await page.locator(spec.target_hint or "select").first.select_option(
                            spec.input_data_ref or "", timeout=10_000
                        )
                    else:
                        await _resolve_click_locator(page, spec.target_hint).click(timeout=15_000)
                    _record_step(
                        step_no=spec.step_no,
                        loop_phase="8_execute",
                        action_name=spec.action,
                        target_summary=spec.target_hint,
                        status=StepStatus.PASS,
                        duration_ms=int((time.monotonic() - t0) * 1000),
                    )

                elif spec.action == "upload":
                    assert page is not None
                    if env_type == EnvironmentType.PROD:
                        raise VtronError(
                            ErrorCode.PROD_READ_ONLY_BLOCKED,
                            "File uploads are blocked on production environments.",
                        )
                    t_data = json.loads(case.test_data_json) if case.test_data_json else {}
                    sha = str(t_data.get("upload_sha256") or "")
                    fixture = validate_synthetic_upload_fixture(
                        uploads_root=uploads_root or Path("data/synthetic-uploads"),
                        filename=spec.input_data_ref or "",
                        expected_sha256=sha,
                    )
                    await page.locator("input[type='file']").first.set_input_files(str(fixture))
                    _record_step(
                        step_no=spec.step_no,
                        loop_phase="8_execute",
                        action_name="upload",
                        target_summary=fixture.name,
                        status=StepStatus.PASS,
                        duration_ms=int((time.monotonic() - t0) * 1000),
                    )

                elif spec.action == "assert" or spec.assertion_spec is not None:
                    assert spec.assertion_spec is not None
                    assertion_count += 1
                    ok, detail = await _run_assertion(
                        spec.assertion_spec,
                        page=page,
                        last_api_status=last_api_status,
                        last_api_body=last_api_body,
                        project_id=project_id,
                        db_service=db_service,
                    )
                    if page is not None:
                        shot = await page.screenshot(type="png")
                        last_shot_id = _save_artifact(
                            f"exec-{execution_run_id[:8]}-{case.tc_code}-assert{spec.step_no}.png",
                            shot,
                            mime="image/png",
                            art_type=ArtifactType.SCREENSHOT,
                        )
                    if ok:
                        passed_assertion_count += 1
                        _record_step(
                            step_no=spec.step_no,
                            loop_phase="10_assert",
                            action_name="assert",
                            target_summary=spec.assertion_spec.type,
                            status=StepStatus.PASS,
                            assertion_executed=True,
                            assertion_result=detail,
                            duration_ms=int((time.monotonic() - t0) * 1000),
                            screenshot_artifact_id=last_shot_id,
                        )
                    else:
                        # Accuracy guardrail: missing element selector on input_validation is
                        # inconclusive (possible stale locator), NOT a confirmed product defect!
                        meta_obj = detail.get("meta")
                        is_missing_selector = (
                            spec.assertion_spec.type == "input_validation"
                            and isinstance(meta_obj, dict)
                            and meta_obj.get("found") is False
                        )
                        if is_missing_selector:
                            last_failure_class = FailureClass.INCONCLUSIVE
                            last_error_msg = (
                                f"Inconclusive locator on '{spec.assertion_spec.type}': "
                                f"target selector did not match DOM ({detail})."
                            )
                        else:
                            last_failure_class = FailureClass.ACTUAL_DEFECT
                            last_error_msg = (
                                f"Assertion '{spec.assertion_spec.type}' failed: {detail}"
                            )
                        _record_step(
                            step_no=spec.step_no,
                            loop_phase="10_assert",
                            action_name="assert",
                            target_summary=spec.assertion_spec.type,
                            status=StepStatus.FAIL,
                            assertion_executed=True,
                            assertion_result=detail,
                            failure_class=last_failure_class,
                            error_message=last_error_msg,
                            duration_ms=int((time.monotonic() - t0) * 1000),
                            screenshot_artifact_id=last_shot_id,
                        )
                        break

                if emit_event:
                    await emit_event(
                        "step.completed",
                        {
                            "test_case_id": case.id,
                            "tc_code": case.tc_code,
                            "step_no": spec.step_no,
                            "status": "fail" if last_error_msg else "pass",
                        },
                    )
            except Exception as exc:
                fc = classify_failure(exc)
                last_failure_class = fc
                last_error_msg = f"{type(exc).__name__}: {exc}"
                fail_shot: str | None = last_shot_id
                if page is not None:
                    try:
                        shot = await page.screenshot(type="png")
                        fail_shot = _save_artifact(
                            f"exec-{execution_run_id[:8]}-{case.tc_code}-fail{spec.step_no}.png",
                            shot,
                            mime="image/png",
                            art_type=ArtifactType.SCREENSHOT,
                        )
                    except Exception:
                        pass
                _record_step(
                    step_no=spec.step_no,
                    loop_phase="11_classify",
                    action_name=spec.action,
                    target_summary=spec.target_hint,
                    status=(
                        StepStatus.BLOCKED
                        if fc == FailureClass.ENVIRONMENT_FAILURE
                        else StepStatus.FAIL
                    ),
                    failure_class=fc,
                    error_message=last_error_msg,
                    duration_ms=int((time.monotonic() - t0) * 1000),
                    screenshot_artifact_id=fail_shot,
                )
                break

    # Run inside isolated Playwright context (when browser steps present) OR pure pinned httpx
    if needs_browser:
        saved_state: dict[str, Any] | None = None
        if persist_session_state == "encrypted_auth_only":
            saved_state = session_store.load_storage_state(
                project_id=project_id, environment_id=environment_id
            )
        async with AuthenticatingEgressProxy(ssrf_guard) as proxy:
            async with engine_pool.acquire_browser() as browser:
                context, page = await create_isolated_context(
                    browser,
                    proxy=proxy,
                    env_type=env_type,
                    allow_self_signed_tls=allow_self_signed_tls,
                    storage_state=saved_state,
                    viewport=viewport,
                )
                try:
                    await attach_route_interceptors(
                        context,
                        ssrf_guard=ssrf_guard,
                        env_type=env_type,
                        rate_limit_rps=rate_limit_rps,
                        clock=clock,
                        sanitizer=sanitizer,
                        state=net_state,
                        prod_expires_at=prod_expires_at,
                        prod_revoked_at=prod_revoked_at,
                        login_post_paths=login_post_paths,
                    )
                    await _run_steps_with_page(page)
                    if persist_session_state == "encrypted_auth_only":
                        raw_state = await context.storage_state()
                        session_store.save_storage_state(
                            project_id=project_id,
                            environment_id=environment_id,
                            storage_state=dict(raw_state),
                        )
                finally:
                    await context.close()
    else:
        await _run_steps_with_page(None)

    # Step 10/11: Hard PASS invariant verification!
    if last_error_msg is not None:
        final_status = (
            ExecutionStatus.BLOCKED
            if last_failure_class == FailureClass.ENVIRONMENT_FAILURE
            else ExecutionStatus.FAIL
        )
        actual_result = sanitizer.scrub_text(last_error_msg)[:500]
    else:
        try:
            final_status = enforce_pass_assertion_invariant(
                requested_status=ExecutionStatus.PASS,
                assertion_count=assertion_count,
                passed_assertion_count=passed_assertion_count,
                evidence_artifact_ids=evidence_ids,
            )
            actual_result = (
                f"All {passed_assertion_count}/{assertion_count} programmatic assertions passed "
                f"with {len(evidence_ids)} persisted evidence artifact(s)."
            )
        except VtronError as exc:
            final_status = ExecutionStatus.FAIL
            last_failure_class = FailureClass.INCONCLUSIVE
            actual_result = f"{exc.error_code.value}: {exc.message}"

    # Update test_cases latest execution_status, actual_result, evidence_summary_json
    with session_factory() as s:
        tc_row = repos.get_test_case(s, project_id, case.id)
        if tc_row is not None:
            tc_row.execution_status = final_status.value
            tc_row.actual_result = actual_result
            tc_row.evidence_summary_json = json.dumps(evidence_ids)
            tc_row.updated_at = now_iso
            s.commit()

    return CaseExecutionResult(
        test_case_id=case.id,
        tc_code=case.tc_code,
        browser_name=browser_name.value,
        execution_status=final_status,
        actual_result=actual_result,
        assertion_count=assertion_count,
        passed_assertion_count=passed_assertion_count,
        failure_class=last_failure_class,
        steps_executed=steps_executed,
        retries_used=retries_used,
        flaky_hint=flaky_hint,
        evidence_artifact_ids=evidence_ids,
    )
