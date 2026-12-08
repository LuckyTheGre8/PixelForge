"""Tests for Milestone 1/Priority 1: Protecting source images during staging."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest
from PIL import Image

from pixelforge.config import WorkflowPaths
from pixelforge.staging import (
    SourceValidationError,
    cleanup_staged,
    is_ignored_temp_file,
    is_supported_image,
    quarantine_failed_copy,
    sha256_file,
    stage_source_file,
    validate_incoming_path,
)


def _create_png(path: Path, color: tuple[int, int, int] = (120, 45, 200)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (32, 32), color=color).save(path, format="PNG")
    return path


def test_stage_source_copies_without_modifying_original(tmp_path: Path) -> None:
    paths = WorkflowPaths.from_root(tmp_path)
    paths.ensure_all()

    src = _create_png(paths.incoming / "nested" / "sample.png")
    original_bytes = src.read_bytes()
    original_mtime = src.stat().st_mtime_ns

    staged = stage_source_file(paths, src)

    assert staged.staged_path.parent == paths.processing
    assert staged.staged_path.read_bytes() == original_bytes
    assert staged.relative_path == Path("nested") / "sample.png"
    assert staged.sha256 == sha256_file(src)

    # Original in incoming/ remains completely untouched.
    assert src.exists()
    assert src.read_bytes() == original_bytes
    assert src.stat().st_mtime_ns == original_mtime

    # Cleanup removes only processing/ copy.
    cleanup_staged(staged)
    assert not staged.staged_path.exists()
    assert src.exists()


def test_stage_readonly_source_remains_protected_and_staged_is_writable(tmp_path: Path) -> None:
    paths = WorkflowPaths.from_root(tmp_path)
    paths.ensure_all()
    src = _create_png(paths.incoming / "readonly.png")

    os.chmod(src, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    try:
        staged = stage_source_file(paths, src)
        assert staged.staged_path.exists()
        assert staged.staged_path.stat().st_mode & stat.S_IWUSR
        assert src.exists()
    finally:
        # Restore write permission so tmp_path cleanup succeeds on Windows.
        os.chmod(src, stat.S_IRUSR | stat.S_IWUSR)


def test_rejects_path_traversal_outside_incoming(tmp_path: Path) -> None:
    paths = WorkflowPaths.from_root(tmp_path)
    paths.ensure_all()
    outside = _create_png(tmp_path / "outside.png")

    with pytest.raises(SourceValidationError, match="escapes root"):
        validate_incoming_path(paths.incoming, outside)

    traversal = paths.incoming / ".." / "outside.png"
    with pytest.raises(SourceValidationError, match="escapes root"):
        validate_incoming_path(paths.incoming, traversal)


def test_rejects_symlink_source_by_default(tmp_path: Path) -> None:
    paths = WorkflowPaths.from_root(tmp_path)
    paths.ensure_all()
    target = _create_png(tmp_path / "outside.png")
    link = paths.incoming / "linked.png"

    try:
        os.symlink(target, link)
    except OSError as exc:
        pytest.skip(f"Symlink creation unavailable in this environment: {exc}")

    with pytest.raises(SourceValidationError, match="Symlink"):
        validate_incoming_path(paths.incoming, link, allow_symlinks=False)


def test_rejects_symlink_detection_portably(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = WorkflowPaths.from_root(tmp_path)
    paths.ensure_all()
    src = _create_png(paths.incoming / "fake_link.png")

    original_is_symlink = Path.is_symlink

    def fake_is_symlink(self: Path) -> bool:
        if self == src:
            return True
        return original_is_symlink(self)

    monkeypatch.setattr(Path, "is_symlink", fake_is_symlink)
    with pytest.raises(SourceValidationError, match="Symlink"):
        validate_incoming_path(paths.incoming, src, allow_symlinks=False)


def test_ignores_temp_files_unsupported_and_empty_files(tmp_path: Path) -> None:
    paths = WorkflowPaths.from_root(tmp_path)
    paths.ensure_all()

    tmp_file = paths.incoming / "photo.png.part"
    tmp_file.write_bytes(b"partial")
    assert is_ignored_temp_file(tmp_file)
    assert not is_supported_image(tmp_file)

    dot_file = paths.incoming / ".DS_Store"
    dot_file.write_bytes(b"123")
    assert is_ignored_temp_file(dot_file)

    txt_file = paths.incoming / "notes.txt"
    txt_file.write_text("hello", encoding="utf-8")
    with pytest.raises(SourceValidationError, match="Unsupported"):
        validate_incoming_path(paths.incoming, txt_file)

    empty_png = paths.incoming / "empty.png"
    empty_png.write_bytes(b"")
    with pytest.raises(SourceValidationError, match="empty"):
        validate_incoming_path(paths.incoming, empty_png)


def test_quarantine_preserves_original_and_writes_report(tmp_path: Path) -> None:
    paths = WorkflowPaths.from_root(tmp_path)
    paths.ensure_all()
    corrupt = paths.incoming / "corrupt.jpg"
    corrupt.write_bytes(b"not-a-jpeg")

    report_path = quarantine_failed_copy(
        paths,
        corrupt,
        ValueError("corrupt image header"),
        relative_path=Path("corrupt.jpg"),
    )

    assert corrupt.exists()
    assert corrupt.read_bytes() == b"not-a-jpeg"
    assert report_path.exists()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["error_type"] == "ValueError"
    assert "corrupt image header" in report["error_message"]
    assert (report_path.parent / "corrupt.jpg").read_bytes() == b"not-a-jpeg"
