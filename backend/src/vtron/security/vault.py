"""Single-blob AES-256-GCM Credential Vault with HKDF(SHA256) and canonical AAD ([PY-07])."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from vtron.errors import ErrorCode, VtronError

AAD_VERSION = 1
IV_LEN_BYTES = 12
TAG_LEN_BYTES = 16
SALT_LEN_BYTES = 32


def _zero_bytearray(buf: bytearray) -> None:
    for i in range(len(buf)):
        buf[i] = 0


def build_aad_bytes(
    *,
    aad_version: int,
    project_id: str,
    environment_id: str,
    entry_id: str,
    handle_label: str,
    key_version: int,
) -> bytes:
    """Build canonical JSON-array GCM AAD binding tenant, environment, entry, label, version."""
    arr = [aad_version, project_id, environment_id, entry_id, handle_label, key_version]
    return json.dumps(arr, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


@dataclass(frozen=True, slots=True)
class EncryptedVaultBlob:
    ciphertext_hex: str
    iv_hex: str
    auth_tag_hex: str
    kdf_salt_hex: str
    aad_version: int
    key_version: int


class CredentialVault:
    """AES-256-GCM single-blob vault deriving per-entry keys via HKDF(SHA256)."""

    def __init__(self, master_key_bytes: bytes, *, key_version: int = 1) -> None:
        if len(master_key_bytes) != 32:
            raise ValueError("Vault master key must be exactly 32 bytes.")
        self._master_key = bytearray(master_key_bytes)
        self._key_version = key_version

    @property
    def key_version(self) -> int:
        return self._key_version

    def _derive_entry_key(self, project_id: str, key_version: int, salt: bytes) -> bytearray:
        info = f"vtron-vault-v1|{project_id}|{key_version}".encode()
        hkdf = HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            info=info,
        )
        return bytearray(hkdf.derive(bytes(self._master_key)))

    def encrypt_secret_blob(
        self,
        *,
        project_id: str,
        environment_id: str,
        entry_id: str,
        handle_label: str,
        payload: dict[str, object],
        key_version: int | None = None,
    ) -> EncryptedVaultBlob:
        if not environment_id:
            raise ValueError("environment_id is required (NOT NULL) for vault encryption.")
        active_ver = key_version if key_version is not None else self._key_version
        salt = os.urandom(SALT_LEN_BYTES)
        iv = os.urandom(IV_LEN_BYTES)
        assert len(iv) == IV_LEN_BYTES

        aad = build_aad_bytes(
            aad_version=AAD_VERSION,
            project_id=project_id,
            environment_id=environment_id,
            entry_id=entry_id,
            handle_label=handle_label,
            key_version=active_ver,
        )
        plaintext = bytearray(
            json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        )
        derived = self._derive_entry_key(project_id, active_ver, salt)
        try:
            aesgcm = AESGCM(bytes(derived))
            sealed = aesgcm.encrypt(iv, bytes(plaintext), aad)
            ciphertext = sealed[:-TAG_LEN_BYTES]
            tag = sealed[-TAG_LEN_BYTES:]
            if len(tag) != TAG_LEN_BYTES:
                raise RuntimeError("Unexpected GCM authentication tag length.")
            return EncryptedVaultBlob(
                ciphertext_hex=ciphertext.hex(),
                iv_hex=iv.hex(),
                auth_tag_hex=tag.hex(),
                kdf_salt_hex=salt.hex(),
                aad_version=AAD_VERSION,
                key_version=active_ver,
            )
        finally:
            _zero_bytearray(plaintext)
            _zero_bytearray(derived)

    def decrypt_secret_blob(
        self,
        *,
        project_id: str,
        environment_id: str,
        entry_id: str,
        handle_label: str,
        blob: EncryptedVaultBlob,
    ) -> dict[str, object]:
        iv = bytes.fromhex(blob.iv_hex)
        tag = bytes.fromhex(blob.auth_tag_hex)
        salt = bytes.fromhex(blob.kdf_salt_hex)
        ciphertext = bytes.fromhex(blob.ciphertext_hex)

        if len(iv) != IV_LEN_BYTES:
            raise VtronError(
                ErrorCode.SCHEMA_VALIDATION_FAILED,
                "Vault IV length invalid (expected 12 bytes).",
                "Reject corrupted vault record.",
            )
        if len(tag) != TAG_LEN_BYTES:
            raise VtronError(
                ErrorCode.SCHEMA_VALIDATION_FAILED,
                "Vault GCM tag length invalid (expected 16 bytes).",
                "Reject corrupted vault record.",
            )

        aad = build_aad_bytes(
            aad_version=blob.aad_version,
            project_id=project_id,
            environment_id=environment_id,
            entry_id=entry_id,
            handle_label=handle_label,
            key_version=blob.key_version,
        )
        derived = self._derive_entry_key(project_id, blob.key_version, salt)
        decrypted_buf: bytearray | None = None
        try:
            aesgcm = AESGCM(bytes(derived))
            decrypted_buf = bytearray(aesgcm.decrypt(iv, ciphertext + tag, aad))
            parsed = json.loads(decrypted_buf.decode("utf-8"))
            if not isinstance(parsed, dict):
                raise ValueError("Vault secret blob did not decode to a JSON object.")
            return {str(k): v for k, v in parsed.items()}
        except InvalidTag as exc:
            raise VtronError(
                ErrorCode.CREDENTIAL_ORIGIN_MISMATCH,
                "Vault decryption failed integrity/AAD verification.",
                "Verify the credential belongs to the requested project and environment.",
            ) from exc
        finally:
            _zero_bytearray(derived)
            if decrypted_buf is not None:
                _zero_bytearray(decrypted_buf)

    def close(self) -> None:
        _zero_bytearray(self._master_key)
