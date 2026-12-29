"""Hardened browser_fill_credential accepting opaque credential_ref handles only."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin

from sqlalchemy.orm import Session, sessionmaker

from vtron.clock import Clock
from vtron.db import repos
from vtron.errors import ErrorCode, VtronError
from vtron.schemas.enums import EnvironmentType
from vtron.security.prod_policy import assert_prod_not_expired
from vtron.security.sanitizer import DataSanitizer
from vtron.security.ssrf_guard import parse_and_validate_url
from vtron.security.vault import CredentialVault, EncryptedVaultBlob


@dataclass(frozen=True, slots=True)
class FormFillCheckResult:
    form_action_url: str
    form_method: str
    username_selector: str
    password_selector: str


def normalize_credential_handle(credential_ref: str) -> str:
    """Strip optional `cred:` prefix and reject raw secrets or empty values."""
    cleaned = credential_ref.strip()
    if cleaned.lower().startswith("cred:"):
        cleaned = cleaned[5:].strip()
    if not cleaned or len(cleaned) > 64:
        raise VtronError(
            ErrorCode.CREDENTIAL_ORIGIN_MISMATCH,
            "Invalid opaque credential_ref handle.",
            "Pass a vaulted handle label such as `cred:qa_user`.",
        )
    return cleaned


def validate_login_form_policy(
    *,
    env_type: EnvironmentType,
    registered_login_url: str | None,
    current_page_url: str,
    form_action: str | None,
    form_method: str | None,
    password_input_type: str | None,
    base_href: str | None = None,
    submit_formaction: str | None = None,
    submit_formmethod: str | None = None,
    password_is_visible: bool = True,
) -> FormFillCheckResult:
    """Fail-closed validation before decrypting or typing any credential into a page."""
    if not registered_login_url or not registered_login_url.strip():
        raise VtronError(
            ErrorCode.CREDENTIAL_ORIGIN_MISMATCH,
            "Environment login_url is not configured (fail-closed).",
            "Configure environments.login_url explicitly before filling credentials.",
        )

    login_target = parse_and_validate_url(registered_login_url)
    page_target = parse_and_validate_url(current_page_url)

    # Reject unexpected <base href> tags that redirect relative form actions cross-origin!
    if base_href and base_href.strip():
        base_target = parse_and_validate_url(urljoin(current_page_url, base_href.strip()))
        if base_target.origin != login_target.origin:
            raise VtronError(
                ErrorCode.CREDENTIAL_ORIGIN_MISMATCH,
                f"Page <base href> origin {base_target.origin.to_str()} does not match login.",
                "Refusing credential fill on page with cross-origin <base> tag.",
            )

    if env_type != EnvironmentType.LOCAL and page_target.scheme != "https":
        raise VtronError(
            ErrorCode.CREDENTIAL_ORIGIN_MISMATCH,
            "Credential fill requires https:// outside 'local' environments.",
            "Use https:// for login_url on non-local environments.",
        )

    if page_target.origin != login_target.origin:
        raise VtronError(
            ErrorCode.CREDENTIAL_ORIGIN_MISMATCH,
            f"Current page origin {page_target.origin.to_str()} does not match registered "
            f"login_url origin {login_target.origin.to_str()}.",
            "Navigate to the registered login_url origin before filling credentials.",
        )

    if not password_is_visible:
        raise VtronError(
            ErrorCode.CREDENTIAL_ORIGIN_MISMATCH,
            "Target password input is hidden (possible honeypot).",
            "Refusing credential fill into a hidden password field.",
        )

    resolve_base = urljoin(current_page_url, base_href.strip()) if base_href else current_page_url
    effective_action_raw = (
        submit_formaction.strip()
        if submit_formaction and submit_formaction.strip()
        else (form_action or "")
    )
    resolved_action = (
        urljoin(resolve_base, effective_action_raw) if effective_action_raw else current_page_url
    )
    action_target = parse_and_validate_url(resolved_action)
    if action_target.origin != login_target.origin:
        raise VtronError(
            ErrorCode.CREDENTIAL_ORIGIN_MISMATCH,
            f"Form action origin {action_target.origin.to_str()} does not match registered "
            f"login_url origin {login_target.origin.to_str()}.",
            "Refusing to submit credentials to a mismatched or phishing form action.",
        )

    # Also validate raw form_action independently even if submit button overrides it
    if submit_formaction and form_action:
        orig_action_target = parse_and_validate_url(urljoin(resolve_base, form_action))
        if orig_action_target.origin != login_target.origin:
            raise VtronError(
                ErrorCode.CREDENTIAL_ORIGIN_MISMATCH,
                "Base <form action> origin does not match registered login origin.",
            )

    if env_type != EnvironmentType.LOCAL and action_target.scheme != "https":
        raise VtronError(
            ErrorCode.CREDENTIAL_ORIGIN_MISMATCH,
            "Form action must use https:// outside 'local' environments.",
            "Ensure login form submits over https://.",
        )

    # Reject submit-button formmethod overrides away from POST (e.g. <button formmethod="GET">)
    if submit_formmethod and submit_formmethod.strip().upper() != "POST":
        raise VtronError(
            ErrorCode.CREDENTIAL_ORIGIN_MISMATCH,
            f"Submit button formmethod must be POST (got {submit_formmethod.strip().upper()}).",
            "Refusing credential fill when submit button overrides formmethod.",
        )

    method = (form_method or "GET").strip().upper()
    if method != "POST":
        raise VtronError(
            ErrorCode.CREDENTIAL_ORIGIN_MISMATCH,
            f"Login form method must be POST (got {method}).",
            "Refusing credential fill on non-POST login form.",
        )

    if (password_input_type or "").strip().lower() != "password":
        raise VtronError(
            ErrorCode.CREDENTIAL_ORIGIN_MISMATCH,
            "Target password field is not type='password'.",
            "Refusing credential fill into a non-password input element.",
        )

    return FormFillCheckResult(
        form_action_url=action_target.url,
        form_method=method,
        username_selector=(
            "input[type='email'], input[name*='user' i], "
            "input[name*='email' i], input[type='text']"
        ),
        password_selector="input[type='password']",
    )


async def browser_fill_credential(
    *,
    page: Any,
    session_factory: sessionmaker[Session],
    vault: CredentialVault,
    sanitizer: DataSanitizer,
    clock: Clock,
    project_id: str,
    environment_id: str,
    credential_ref: str,
    submit_form: bool = True,
) -> tuple[bool, bytes | None]:
    """Decrypt opaque credential handle inside narrow scope, validate form, fill, mask shot.

    Note: Playwright trace_zip and video recording MUST remain disabled during auth steps.
    """
    handle_label = normalize_credential_handle(credential_ref)
    with session_factory() as session:
        env = repos.get_environment(session, project_id, environment_id)
        if env is None:
            raise VtronError(
                ErrorCode.CREDENTIAL_ORIGIN_MISMATCH,
                "Environment not found for project.",
            )
        env_type = EnvironmentType(env.env_type)
        # Enforce prod authorization expiry immediately before credential fill!
        assert_prod_not_expired(
            env_type=env_type,
            prod_expires_at=env.prod_expires_at,
            prod_revoked_at=env.prod_revoked_at,
            clock=clock,
        )
        entry = repos.get_credential_by_handle(session, project_id, handle_label)
        if entry is None or entry.environment_id != environment_id:
            raise VtronError(
                ErrorCode.CREDENTIAL_ORIGIN_MISMATCH,
                f"Credential handle {handle_label!r} not found for this environment.",
                "Store dedicated test credentials bound to this project and environment.",
            )
        registered_login_url = env.login_url
        selectors_hint = (
            json.loads(entry.login_selectors_json) if entry.login_selectors_json else {}
        )
        blob = EncryptedVaultBlob(
            ciphertext_hex=entry.secret_blob_ciphertext,
            iv_hex=entry.iv_hex,
            auth_tag_hex=entry.auth_tag_hex,
            kdf_salt_hex=entry.kdf_salt_hex,
            aad_version=entry.aad_version,
            key_version=entry.key_version,
        )
        entry_id = entry.id

    pw_sel = str(selectors_hint.get("password") or "input[type='password']")
    user_sel = str(
        selectors_hint.get("username")
        or (
            "input[type='email'], input[name*='user' i], "
            "input[name*='email' i], input[type='text']"
        )
    )

    # Inspect live login form, visibility, <base href>, and submit button overrides in-page
    form_meta: dict[str, Any] = await page.evaluate(
        """(pwSel) => {
            const candidates = Array.from(document.querySelectorAll(pwSel));
            const isVis = (el) => {
                if (!el || el.hidden || el.closest('[hidden],[inert]')) return false;
                const st = window.getComputedStyle(el);
                if (st.display === 'none' || st.visibility === 'hidden') return false;
                if (parseFloat(st.opacity || '1') <= 0.05) return false;
                const r = el.getBoundingClientRect();
                return r.width > 1 && r.height > 1;
            };
            const visIdx = candidates.findIndex(isVis);
            const pwIdx = visIdx >= 0 ? visIdx : 0;
            const pw = candidates[pwIdx];
            if (!pw) return { found: false };
            const form = pw.closest('form');
            const baseEl = document.querySelector('base[href]');
            const submitEl = form
                ? form.querySelector(
                    "button[type='submit'], button:not([type]), input[type='submit']"
                  )
                : null;
            return {
                found: true,
                pw_index: pwIdx,
                page_url: document.location.href,
                base_uri: document.baseURI || '',
                base_href: baseEl ? (baseEl.getAttribute('href') || '') : '',
                pw_type: (pw.getAttribute('type') || 'text').toLowerCase(),
                pw_visible: isVis(pw),
                has_form: Boolean(form),
                form_action: form ? (form.getAttribute('action') || '') : '',
                form_method: form ? (form.getAttribute('method') || 'GET') : 'GET',
                submit_formaction: submitEl ? (submitEl.getAttribute('formaction') || '') : '',
                submit_formmethod: submitEl ? (submitEl.getAttribute('formmethod') || '') : '',
            };
        }""",
        pw_sel,
    )
    if not form_meta.get("found") or not form_meta.get("has_form"):
        raise VtronError(
            ErrorCode.CREDENTIAL_ORIGIN_MISMATCH,
            "No password input inside a <form> element found on current page.",
            "Verify the login page rendered a valid HTML <form> with a password input.",
        )

    validate_login_form_policy(
        env_type=env_type,
        registered_login_url=registered_login_url,
        current_page_url=str(form_meta.get("page_url") or page.url),
        form_action=str(form_meta.get("form_action") or ""),
        form_method=str(form_meta.get("form_method") or "GET"),
        password_input_type=str(form_meta.get("pw_type") or ""),
        base_href=str(form_meta.get("base_href") or "") or None,
        submit_formaction=str(form_meta.get("submit_formaction") or "") or None,
        submit_formmethod=str(form_meta.get("submit_formmethod") or "") or None,
        password_is_visible=bool(form_meta.get("pw_visible", False)),
    )

    secret_obj = vault.decrypt_secret_blob(
        project_id=project_id,
        environment_id=environment_id,
        entry_id=entry_id,
        handle_label=handle_label,
        blob=blob,
    )
    user_buf = bytearray(str(secret_obj.get("username", "")).encode("utf-8"))
    pass_buf = bytearray(str(secret_obj.get("password", "")).encode("utf-8"))
    secret_obj.clear()
    masked_shot: bytes | None = None
    try:
        username_str = user_buf.decode("utf-8")
        password_str = pass_buf.decode("utf-8")
        sanitizer.register_basic_pair(username_str, password_str)

        # Scope strictly to the EXACT visible password input index (skipping hidden honeypots!)
        pw_idx = int(form_meta.get("pw_index", 0))
        pw_loc = page.locator(pw_sel).nth(pw_idx)
        form_loc = pw_loc.locator("xpath=ancestor::form[1]")
        user_loc = form_loc.locator(user_sel).first
        await user_loc.fill(username_str, timeout=10_000)
        await pw_loc.fill(password_str, timeout=10_000)

        masked_shot = await page.screenshot(type="png", mask=[pw_loc, user_loc])

        if submit_form:
            submit_loc = form_loc.locator(
                "button[type='submit'], button:not([type]), input[type='submit']"
            ).first
            await submit_loc.click(timeout=10_000)
            await page.wait_for_load_state("domcontentloaded", timeout=10_000)

        with session_factory() as session:
            row = repos.get_credential_by_handle(session, project_id, handle_label)
            if row is not None:
                row.last_used_at = clock.now_iso()
                session.commit()
        return True, masked_shot
    finally:
        for i in range(len(user_buf)):
            user_buf[i] = 0
        for i in range(len(pass_buf)):
            pass_buf[i] = 0
