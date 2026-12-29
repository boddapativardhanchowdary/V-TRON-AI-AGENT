"""Traversal-safe local ArtifactStore with pre-realpath Windows guards ([PY-03])."""

from __future__ import annotations

import hashlib
import os
import stat
import uuid
from dataclasses import dataclass
from pathlib import Path

from vtron.errors import ErrorCode, VtronError

_FILE_ATTRIBUTE_REPARSE_POINT = 0x0400

_RESERVED_DOS_NAMES: frozenset[str] = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        "CONIN$",
        "CONOUT$",
        "CLOCK$",
        *(f"COM{i}" for i in range(0, 10)),
        *(f"LPT{i}" for i in range(0, 10)),
    }
)

# Strict magic-byte signatures for inline raster serving only
_RASTER_MAGIC: tuple[tuple[str, bytes, str], ...] = (
    ("image/png", b"\x89PNG\r\n\x1a\n", ".png"),
    ("image/jpeg", b"\xff\xd8\xff", ".jpg"),
)


def detect_safe_raster_mime(data: bytes) -> str | None:
    """Verify magic bytes for PNG, JPEG, or WebP inline-renderable raster images."""
    for mime, sig, _ext in _RASTER_MAGIC:
        if data.startswith(sig):
            return mime
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _reject_path(msg: str) -> VtronError:
    return VtronError(
        ErrorCode.ARTIFACT_PATH_INVALID,
        msg,
        "Supply a valid UUIDv4 project_id and safe relative artifact filename.",
    )


def validate_uuid4_project_id(project_id: str) -> str:
    try:
        parsed = uuid.UUID(project_id)
    except ValueError as exc:
        raise _reject_path("project_id is not a valid UUID.") from exc
    if parsed.version != 4 or str(parsed) != project_id.lower():
        raise _reject_path("project_id must be a canonical UUIDv4.")
    return str(parsed)


def validate_raw_relative_name(raw_name: str) -> str:
    """Reject UNC prefixes, backslashes, NUL bytes, ADS colons, and traversal BEFORE realpath."""
    if not raw_name or not isinstance(raw_name, str):
        raise _reject_path("Artifact path must be a non-empty string.")
    if "\x00" in raw_name:
        raise _reject_path("Artifact path contains NUL byte.")
    if "\\" in raw_name:
        raise _reject_path("Backslashes are forbidden in artifact paths.")
    if raw_name.startswith("//") or raw_name.startswith("/"):
        raise _reject_path("Absolute or UNC paths are forbidden in artifact paths.")
    if ":" in raw_name:
        raise _reject_path("Drive prefixes and NTFS Alternate Data Streams (:) are forbidden.")

    parts = raw_name.split("/")
    for part in parts:
        if not part or part in {".", ".."}:
            raise _reject_path("Empty or traversal path segment is forbidden.")
        if part.endswith(".") or part.endswith(" "):
            raise _reject_path("Trailing dot or space in artifact path segment is forbidden.")
        stem = part.split(".", 1)[0].upper()
        if stem in _RESERVED_DOS_NAMES or part.upper() in _RESERVED_DOS_NAMES:
            raise _reject_path(f"Reserved Windows device name forbidden: {part}")
    return raw_name


def _is_reparse_or_symlink(path: str) -> bool:
    """Return True if path is a symlink/NTFS reparse point; fail closed on unexpected OSError."""
    try:
        if os.path.islink(path):
            return True
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError:
        # Fail closed on permission/stat errors so we never traverse an uninspectable link
        return True
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & _FILE_ATTRIBUTE_REPARSE_POINT)


@dataclass(frozen=True, slots=True)
class StoredArtifact:
    storage_path: str
    mime_type: str
    byte_size: int
    sha256_hash: str


class LocalArtifactStore:
    """Project-scoped local filesystem store enforcing quota, pre-realpath guards, and SHA-256."""

    def __init__(self, artifacts_root: Path, *, max_project_disk_bytes: int) -> None:
        self._root = artifacts_root
        self._root.mkdir(parents=True, exist_ok=True)
        self._root_real = os.path.realpath(str(self._root), strict=True)
        self._max_project_disk_bytes = max_project_disk_bytes

    def _project_dir(self, project_id: str, *, create: bool = False) -> str:
        safe_id = validate_uuid4_project_id(project_id)
        candidate = os.path.join(self._root_real, safe_id)
        if os.path.lexists(candidate) and _is_reparse_or_symlink(candidate):
            raise _reject_path("Project artifact directory cannot be a symlink or junction.")
        if create and not os.path.exists(candidate):
            os.mkdir(candidate)
        if not os.path.exists(candidate):
            return candidate
        real_proj = os.path.realpath(candidate, strict=True)
        self._assert_contained(self._root_real, real_proj)
        return real_proj

    @staticmethod
    def _assert_contained(root_real: str, target_real: str, *, allow_equal: bool = False) -> None:
        root_norm = os.path.normcase(root_real)
        target_norm = os.path.normcase(target_real)
        if os.path.commonpath([root_norm, target_norm]) != root_norm:
            raise _reject_path("Resolved path escapes the project artifact directory.")
        if not allow_equal and target_norm == root_norm:
            raise _reject_path("Target path must point to a file inside the project directory.")

    def _project_usage_bytes(self, proj_dir: str) -> int:
        if not os.path.isdir(proj_dir):
            return 0
        total = 0
        for dirpath, dirnames, filenames in os.walk(proj_dir, topdown=True, followlinks=False):
            safe_dirs: list[str] = []
            for dname in dirnames:
                dp = os.path.join(dirpath, dname)
                if not _is_reparse_or_symlink(dp):
                    safe_dirs.append(dname)
            dirnames[:] = safe_dirs
            for name in filenames:
                fp = os.path.join(dirpath, name)
                if not _is_reparse_or_symlink(fp):
                    try:
                        total += os.path.getsize(fp)
                    except OSError:
                        pass
        return total

    def write_bytes(
        self,
        project_id: str,
        relative_name: str,
        data: bytes,
        *,
        declared_mime: str,
    ) -> StoredArtifact:
        safe_rel = validate_raw_relative_name(relative_name)
        proj_dir = self._project_dir(project_id, create=True)
        usage = self._project_usage_bytes(proj_dir)
        if usage + len(data) > self._max_project_disk_bytes:
            raise VtronError(
                ErrorCode.DISK_QUOTA_EXCEEDED,
                "Project artifact storage quota exceeded.",
                "Delete unused artifacts or increase VTRON_MAX_PROJECT_DISK_BYTES.",
            )

        segments = safe_rel.split("/")
        # Walk every parent directory segment checking symlink/junction BEFORE creating/descending
        cur = proj_dir
        for seg in segments[:-1]:
            cur = os.path.join(cur, seg)
            if os.path.lexists(cur):
                if _is_reparse_or_symlink(cur):
                    raise _reject_path(
                        "Artifact subdirectory cannot be a symlink or reparse point."
                    )
                if not os.path.isdir(cur):
                    raise _reject_path("Artifact parent segment is not a directory.")
            else:
                os.mkdir(cur)
            real_cur = os.path.realpath(cur, strict=True)
            self._assert_contained(proj_dir, real_cur)
            cur = real_cur

        target_join = os.path.join(cur, segments[-1])
        if os.path.lexists(target_join) and _is_reparse_or_symlink(target_join):
            raise _reject_path("Artifact target cannot be a symlink or reparse point.")

        tmp_path = os.path.join(cur, f".{segments[-1]}.{uuid.uuid4().hex}.tmp")
        try:
            with open(tmp_path, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, target_join)
        except Exception:
            try:
                if os.path.lexists(tmp_path):
                    os.unlink(tmp_path)
            except OSError:
                pass
            raise

        real_file = os.path.realpath(target_join, strict=True)
        self._assert_contained(proj_dir, real_file)

        digest = hashlib.sha256(data).hexdigest()
        return StoredArtifact(
            storage_path=safe_rel,
            mime_type=declared_mime,
            byte_size=len(data),
            sha256_hash=digest,
        )

    def read_bytes(
        self,
        project_id: str,
        storage_path: str,
        *,
        expected_sha256: str | None = None,
        expected_byte_size: int | None = None,
    ) -> bytes:
        safe_rel = validate_raw_relative_name(storage_path)
        proj_dir = self._project_dir(project_id, create=False)
        if not os.path.isdir(proj_dir):
            raise _reject_path("Project artifact directory does not exist.")
        current = proj_dir
        for segment in safe_rel.split("/"):
            current = os.path.join(current, segment)
            if not os.path.lexists(current):
                raise _reject_path("Artifact file not found.")
            if _is_reparse_or_symlink(current):
                raise _reject_path("Symlinks and NTFS reparse points are forbidden.")
        real_file = os.path.realpath(current, strict=True)
        self._assert_contained(proj_dir, real_file)
        with open(real_file, "rb") as handle:
            raw = handle.read()
        if expected_byte_size is not None and len(raw) != expected_byte_size:
            raise _reject_path("Artifact byte size failed integrity verification.")
        if expected_sha256 is not None and hashlib.sha256(raw).hexdigest() != expected_sha256:
            raise _reject_path("Artifact SHA-256 checksum failed integrity verification.")
        return raw

    def delete_project_dir(self, project_id: str) -> None:
        """Safely remove project artifact dir without descending into symlinks or junctions."""
        safe_id = validate_uuid4_project_id(project_id)
        candidate = os.path.join(self._root_real, safe_id)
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

        # Top-down pass to unlink files, detach junction/symlink dirs, and prune before descending
        subdirs_to_remove: list[str] = []
        for dirpath, dirnames, filenames in os.walk(real_proj, topdown=True, followlinks=False):
            for name in filenames:
                fp = os.path.join(dirpath, name)
                os.unlink(fp)
            safe_dirs: list[str] = []
            for dname in dirnames:
                dp = os.path.join(dirpath, dname)
                if _is_reparse_or_symlink(dp):
                    try:
                        os.rmdir(dp)
                    except OSError:
                        os.unlink(dp)
                else:
                    safe_dirs.append(dname)
                    subdirs_to_remove.append(dp)
            dirnames[:] = safe_dirs

        for dp in reversed(subdirs_to_remove):
            os.rmdir(dp)
        os.rmdir(real_proj)
