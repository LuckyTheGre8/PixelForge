"""Non-destructive source validation and staging into ``processing/``."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import tempfile
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from pixelforge.config import WorkflowPaths

SUPPORTED_IMAGE_EXTENSIONS: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".gif"}
)
IGNORED_TEMP_SUFFIXES: tuple[str, ...] = (
    ".tmp",
    ".temp",
    ".part",
    ".crdownload",
    ".download",
    ".partial",
)


class SourceValidationError(ValueError):
    """Raised when an incoming path fails safety or format validation."""


@dataclass(frozen=True, slots=True)
class StagedSource:
    """Represents a source image safely copied into ``processing/``."""

    job_id: str
    source_path: Path
    relative_path: Path
    staged_path: Path
    sha256: str
    size_bytes: int


def is_ignored_temp_file(path: Path) -> bool:
    """Return True for editor/download temp files and hidden dotfiles."""
    name = path.name
    lowered = name.lower()
    if name.startswith(".") or name.startswith("~$"):
        return True
    return lowered.endswith(IGNORED_TEMP_SUFFIXES)


def is_supported_image(path: Path) -> bool:
    """Return True if ``path`` has a supported image extension and is not a temp file."""
    if is_ignored_temp_file(path):
        return False
    return path.suffix.lower() in SUPPORTED_IMAGE_EXTENSIONS


def sha256_file(path: Path, chunk_size: int = 65536) -> str:
    """Compute SHA-256 hex digest of ``path`` using bounded memory."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def _ensure_within_root(root: Path, resolved_target: Path) -> Path:
    """Ensure ``resolved_target`` is strictly inside ``root``."""
    resolved_root = root.resolve()
    try:
        relative = resolved_target.relative_to(resolved_root)
    except ValueError as exc:
        raise SourceValidationError(
            f"Path escapes root directory: {resolved_target}"
        ) from exc
    if relative == Path("."):
        raise SourceValidationError("Target path cannot be the root directory itself")
    return relative


def _check_symlink_components(root: Path, target: Path) -> None:
    """Reject symlinks anywhere along ``target`` relative to ``root``."""
    resolved_root = root.resolve()
    # Check both the candidate itself and intermediate directories under root.
    if target.is_symlink():
        raise SourceValidationError(f"Symlink source files are not allowed: {target}")
    try:
        rel_parts = target.relative_to(root).parts
    except ValueError:
        try:
            rel_parts = target.relative_to(resolved_root).parts
            root = resolved_root
        except ValueError:
            return
    current = root
    for part in rel_parts[:-1]:
        current = current / part
        if current.is_symlink():
            raise SourceValidationError(f"Symlink directory is not allowed: {current}")


def validate_incoming_path(
    incoming_root: Path,
    candidate: Path,
    *,
    allow_symlinks: bool = False,
) -> tuple[Path, Path]:
    """Validate an incoming file path and return ``(resolved_path, relative_path)``.

    Never modifies or deletes ``candidate``.
    """
    resolved_root = incoming_root.resolve()
    if not allow_symlinks:
        _check_symlink_components(incoming_root, candidate)

    resolved_candidate = candidate.resolve()
    relative_path = _ensure_within_root(resolved_root, resolved_candidate)

    if not resolved_candidate.exists():
        raise SourceValidationError(f"Source file does not exist: {candidate}")
    if not resolved_candidate.is_file():
        raise SourceValidationError(f"Source path is not a regular file: {candidate}")
    if not is_supported_image(resolved_candidate):
        raise SourceValidationError(
            f"Unsupported or temporary file ignored: {resolved_candidate.name}"
        )
    if resolved_candidate.stat().st_size == 0:
        raise SourceValidationError(f"Source file is empty (0 bytes): {candidate}")

    return resolved_candidate, relative_path


def _make_writable(path: Path) -> None:
    """Ensure staged copy in ``processing/`` is user-writable without touching original."""
    try:
        mode = path.stat().st_mode
        if not (mode & stat.S_IWUSR):
            os.chmod(path, mode | stat.S_IWUSR)
    except OSError:
        pass


def stage_source_file(
    paths: WorkflowPaths,
    source_path: Path,
    *,
    allow_symlinks: bool = False,
) -> StagedSource:
    """Safely copy an incoming image into ``processing/`` without altering the original."""
    paths.ensure_all()
    resolved_source, relative_path = validate_incoming_path(
        paths.incoming,
        source_path,
        allow_symlinks=allow_symlinks,
    )

    job_id = uuid.uuid4().hex[:12]
    file_hash = sha256_file(resolved_source)
    size_bytes = resolved_source.stat().st_size

    safe_name = f"{job_id}__{resolved_source.name}"
    final_staged = paths.processing / safe_name

    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{job_id}_",
        suffix=".stage.tmp",
        dir=paths.processing,
    )
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        shutil.copy2(resolved_source, tmp_path)
        _make_writable(tmp_path)
        os.replace(tmp_path, final_staged)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    return StagedSource(
        job_id=job_id,
        source_path=resolved_source,
        relative_path=relative_path,
        staged_path=final_staged,
        sha256=file_hash,
        size_bytes=size_bytes,
    )


def cleanup_staged(staged: StagedSource) -> None:
    """Remove only the temporary copy in ``processing/``, never the original source."""
    staged.staged_path.unlink(missing_ok=True)


def quarantine_failed_copy(
    paths: WorkflowPaths,
    source_path: Path,
    error: Exception,
    *,
    relative_path: Path | None = None,
) -> Path:
    """Copy a failing input into ``failed/`` with an error report, preserving ``incoming/``."""
    paths.ensure_all()
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    unique = uuid.uuid4().hex[:8]
    base_name = source_path.name or "unknown"
    target_dir = paths.failed / f"{timestamp}_{unique}"
    target_dir.mkdir(parents=True, exist_ok=True)

    copied_path = target_dir / base_name
    if source_path.is_file():
        shutil.copy2(source_path, copied_path)
        _make_writable(copied_path)

    report = {
        "source_path": str(source_path),
        "relative_path": str(relative_path) if relative_path else None,
        "error_type": type(error).__name__,
        "error_message": str(error),
        "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    report_path = target_dir / f"{base_name}.error.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report_path
