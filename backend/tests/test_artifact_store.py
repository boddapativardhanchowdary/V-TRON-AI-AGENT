"""Tests for LocalArtifactStore pre-realpath Windows guards ([PY-03]) and magic bytes."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from vtron.errors import ErrorCode, VtronError
from vtron.security.artifact_store import LocalArtifactStore, detect_safe_raster_mime


def test_artifact_store_write_read_and_delete(tmp_path: Path) -> None:
    store = LocalArtifactStore(tmp_path / "artifacts", max_project_disk_bytes=1024 * 1024)
    pid = str(uuid.uuid4())
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    saved = store.write_bytes(pid, "probe.png", png, declared_mime="image/png")
    assert saved.byte_size == len(png)
    assert store.read_bytes(pid, saved.storage_path) == png
    store.delete_project_dir(pid)
    with pytest.raises(VtronError):
        store.read_bytes(pid, saved.storage_path)


@pytest.mark.parametrize(
    "bad_name",
    [
        "../escape.png",
        "sub/../../escape.png",
        "\\\\server\\share\\file.png",
        "//server/share/file.png",
        "/abs/path.png",
        "C:ads.txt",
        "file.png:hidden_stream",
        "sub\\file.png",
        "evil\x00.png",
        "CON.png",
        "NUL",
        "COM1.txt",
        "trailingdot.",
        "trailingspace ",
    ],
)
def test_artifact_store_rejects_windows_and_traversal_paths(tmp_path: Path, bad_name: str) -> None:
    store = LocalArtifactStore(tmp_path / "artifacts", max_project_disk_bytes=1024 * 1024)
    pid = str(uuid.uuid4())
    with pytest.raises(VtronError) as exc_info:
        store.write_bytes(pid, bad_name, b"data", declared_mime="application/octet-stream")
    assert exc_info.value.error_code == ErrorCode.ARTIFACT_PATH_INVALID


def test_artifact_store_rejects_invalid_uuid_and_quota(tmp_path: Path) -> None:
    store = LocalArtifactStore(tmp_path / "artifacts", max_project_disk_bytes=16)
    with pytest.raises(VtronError) as exc1:
        store.write_bytes("not-a-uuid", "a.txt", b"hi", declared_mime="text/plain")
    assert exc1.value.error_code == ErrorCode.ARTIFACT_PATH_INVALID

    pid = str(uuid.uuid4())
    with pytest.raises(VtronError) as exc2:
        store.write_bytes(pid, "big.bin", b"X" * 32, declared_mime="application/octet-stream")
    assert exc2.value.error_code == ErrorCode.DISK_QUOTA_EXCEEDED


def test_magic_byte_raster_verification() -> None:
    assert detect_safe_raster_mime(b"\x89PNG\r\n\x1a\n1234") == "image/png"
    assert detect_safe_raster_mime(b"\xff\xd8\xff\xe01234") == "image/jpeg"
    assert detect_safe_raster_mime(b"RIFF1234WEBP") == "image/webp"
    assert detect_safe_raster_mime(b"<svg onload=alert(1)>") is None
    assert detect_safe_raster_mime(b"<html><script>alert(1)</script></html>") is None
