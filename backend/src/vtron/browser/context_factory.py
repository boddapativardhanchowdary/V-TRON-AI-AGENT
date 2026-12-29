"""Isolated Playwright BrowserContext factory & encrypted storage_state persistence."""

from __future__ import annotations

import asyncio
import json
import os
import secrets
from pathlib import Path
from typing import Any

from vtron.errors import ErrorCode, VtronError
from vtron.schemas.enums import EnvironmentType
from vtron.security.artifact_store import _is_reparse_or_symlink, validate_uuid4_project_id
from vtron.security.egress_proxy import AuthenticatingEgressProxy
from vtron.security.vault import CredentialVault, EncryptedVaultBlob

MAX_OPEN_PAGES = 2
MAX_SESSION_FILE_BYTES = 5 * 1024 * 1024
SESSION_VAULT_HANDLE = "__vtron_session_state__"


class EncryptedSessionStore:
    """Stores AES-256-GCM encrypted Playwright storage_state under data/sessions/<project_id>/."""

    def __init__(self, sessions_root: Path, vault: CredentialVault) -> None:
        self._root = sessions_root
        self._root.mkdir(parents=True, exist_ok=True)
        self._root_real = os.path.realpath(str(self._root), strict=True)
        self._vault = vault

    @staticmethod
    def _assert_contained(root_real: str, target_real: str) -> None:
        root_norm = os.path.normcase(root_real)
        target_norm = os.path.normcase(target_real)
        if os.path.commonpath([root_norm, target_norm]) != root_norm or target_norm == root_norm:
            raise VtronError(
                ErrorCode.ARTIFACT_PATH_INVALID,
                "Session path escapes data/sessions root directory.",
                "Provide valid UUIDv4 project_id and environment_id.",
            )

    def _session_file_path(self, project_id: str, environment_id: str, *, create_dir: bool) -> str:
        safe_proj = validate_uuid4_project_id(project_id)
        safe_env = validate_uuid4_project_id(environment_id)
        proj_dir = os.path.join(self._root_real, safe_proj)
        if os.path.lexists(proj_dir) and _is_reparse_or_symlink(proj_dir):
            raise VtronError(
                ErrorCode.ARTIFACT_PATH_INVALID,
                "Session project directory cannot be a symlink or NTFS junction.",
                "Remove the symlink/junction and retry.",
            )
        if create_dir and not os.path.exists(proj_dir):
            os.mkdir(proj_dir)
        if os.path.exists(proj_dir):
            real_proj = os.path.realpath(proj_dir, strict=True)
            self._assert_contained(self._root_real, real_proj)
            proj_dir = real_proj
        target = os.path.join(proj_dir, f"{safe_env}.session.enc")
        if os.path.lexists(target) and _is_reparse_or_symlink(target):
            raise VtronError(
                ErrorCode.ARTIFACT_PATH_INVALID,
                "Session file cannot be a symlink or NTFS junction.",
                "Remove the symlink/junction and retry.",
            )
        return target

    def save_storage_state(
        self,
        *,
        project_id: str,
        environment_id: str,
        storage_state: dict[str, Any],
    ) -> None:
        target = self._session_file_path(project_id, environment_id, create_dir=True)
        blob = self._vault.encrypt_secret_blob(
            project_id=project_id,
            environment_id=environment_id,
            entry_id=environment_id,
            handle_label=SESSION_VAULT_HANDLE,
            payload=storage_state,
        )
        envelope = {
            "ciphertext_hex": blob.ciphertext_hex,
            "iv_hex": blob.iv_hex,
            "auth_tag_hex": blob.auth_tag_hex,
            "kdf_salt_hex": blob.kdf_salt_hex,
            "aad_version": blob.aad_version,
            "key_version": blob.key_version,
        }
        tmp_path = f"{target}.{secrets.token_hex(8)}.tmp"
        raw_bytes = bytearray(json.dumps(envelope, separators=(",", ":")).encode("utf-8"))
        try:
            fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(raw_bytes)
                handle.flush()
                os.fsync(handle.fileno())
            if os.path.lexists(target) and _is_reparse_or_symlink(target):
                raise VtronError(
                    ErrorCode.ARTIFACT_PATH_INVALID,
                    "Session target cannot be a symlink or NTFS junction.",
                )
            os.replace(tmp_path, target)
            real_target = os.path.realpath(target, strict=True)
            self._assert_contained(self._root_real, real_target)
        finally:
            for i in range(len(raw_bytes)):
                raw_bytes[i] = 0
            if os.path.lexists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    def load_storage_state(
        self,
        *,
        project_id: str,
        environment_id: str,
    ) -> dict[str, Any] | None:
        target = self._session_file_path(project_id, environment_id, create_dir=False)
        if not os.path.isfile(target):
            return None
        real_target = os.path.realpath(target, strict=True)
        self._assert_contained(self._root_real, real_target)
        file_size = os.path.getsize(real_target)
        if file_size > MAX_SESSION_FILE_BYTES:
            raise VtronError(
                ErrorCode.RESPONSE_TOO_LARGE,
                "Encrypted session file exceeds 5 MB limit.",
            )
        with open(real_target, "rb") as handle:
            raw = handle.read(MAX_SESSION_FILE_BYTES + 1)
        if len(raw) > MAX_SESSION_FILE_BYTES:
            raise VtronError(
                ErrorCode.RESPONSE_TOO_LARGE,
                "Encrypted session file exceeds 5 MB limit.",
            )
        envelope = json.loads(raw.decode("utf-8"))
        blob = EncryptedVaultBlob(
            ciphertext_hex=str(envelope["ciphertext_hex"]),
            iv_hex=str(envelope["iv_hex"]),
            auth_tag_hex=str(envelope["auth_tag_hex"]),
            kdf_salt_hex=str(envelope["kdf_salt_hex"]),
            aad_version=int(envelope["aad_version"]),
            key_version=int(envelope["key_version"]),
        )
        return self._vault.decrypt_secret_blob(
            project_id=project_id,
            environment_id=environment_id,
            entry_id=environment_id,
            handle_label=SESSION_VAULT_HANDLE,
            blob=blob,
        )

    def delete_project_sessions(self, project_id: str) -> None:
        safe_proj = validate_uuid4_project_id(project_id)
        candidate = os.path.join(self._root_real, safe_proj)
        if not os.path.lexists(candidate):
            return
        if _is_reparse_or_symlink(candidate):
            try:
                os.rmdir(candidate)
            except OSError:
                os.unlink(candidate)
            return
        real_proj = os.path.realpath(candidate, strict=True)
        self._assert_contained(self._root_real, real_proj)
        for name in os.listdir(real_proj):
            fp = os.path.join(real_proj, name)
            if _is_reparse_or_symlink(fp) or os.path.isfile(fp):
                os.unlink(fp)
        os.rmdir(real_proj)


async def create_isolated_context(
    browser: Any,
    *,
    proxy: AuthenticatingEgressProxy,
    env_type: EnvironmentType,
    allow_self_signed_tls: bool,
    storage_state: dict[str, Any] | None = None,
    viewport: tuple[int, int] = (1280, 720),
    max_open_pages: int = MAX_OPEN_PAGES,
) -> tuple[Any, Any]:
    """Create a hardened isolated BrowserContext + primary Page enforcing dialog/popup caps."""
    ignore_https = allow_self_signed_tls and env_type in {
        EnvironmentType.LOCAL,
        EnvironmentType.DEV,
    }
    ctx_kwargs: dict[str, Any] = {
        "proxy": {
            "server": proxy.server_url,
            "username": proxy.username,
            "password": proxy.password,
            "bypass": "<-loopback>",
        },
        "service_workers": "block",
        "accept_downloads": False,
        "ignore_https_errors": ignore_https,
        "viewport": {"width": viewport[0], "height": viewport[1]},
        "device_scale_factor": 1,
    }
    if storage_state is not None:
        ctx_kwargs["storage_state"] = storage_state

    context = await browser.new_context(**ctx_kwargs)
    page = await context.new_page()

    def _on_dialog(dialog: Any) -> None:
        asyncio.create_task(dialog.dismiss())

    def _on_page(new_page: Any) -> None:
        new_page.on("dialog", _on_dialog)
        if len(getattr(context, "pages", [])) > max(1, max_open_pages):
            asyncio.create_task(new_page.close())

    page.on("dialog", _on_dialog)
    context.on("page", _on_page)
    return context, page
