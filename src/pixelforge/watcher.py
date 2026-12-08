"""Cross-platform debounced filesystem watcher for ``incoming/``."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from pixelforge.staging import is_supported_image


@dataclass(frozen=True, slots=True)
class FileSignature:
    """Observed file metadata snapshot for stability tracking."""

    size: int
    mtime_ns: int


@dataclass(slots=True)
class _TrackedEntry:
    signature: FileSignature
    last_change_time: float
    stable_ticks: int = 0
    dispatched_signature: FileSignature | None = None


def _is_readable(path: Path) -> bool:
    """Return True if ``path`` can be opened for reading without a sharing violation."""
    try:
        with path.open("rb") as handle:
            handle.read(1)
        return True
    except OSError:
        return False


class DebouncedWatcher:
    """Tracks ``incoming/`` recursively and emits files only once stable."""

    def __init__(
        self,
        incoming_dir: Path,
        *,
        debounce_seconds: float = 0.75,
        stability_checks: int = 2,
        allow_symlinks: bool = False,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.incoming_dir = incoming_dir.resolve()
        self.debounce_seconds = debounce_seconds
        self.stability_checks = stability_checks
        self.allow_symlinks = allow_symlinks
        self._clock = clock
        self._tracked: dict[Path, _TrackedEntry] = {}

    def _iter_candidate_files(self) -> list[Path]:
        """Walk ``incoming_dir`` safely without descending into symlinks by default."""
        candidates: list[Path] = []
        if not self.incoming_dir.exists():
            return candidates

        for root, dirnames, filenames in os.walk(
            self.incoming_dir,
            followlinks=self.allow_symlinks,
        ):
            root_path = Path(root)
            if not self.allow_symlinks:
                # Prune symlinked directories before os.walk descends into them.
                dirnames[:] = [
                    d
                    for d in sorted(dirnames)
                    if not (root_path / d).is_symlink() and not d.startswith(".")
                ]
            else:
                dirnames[:] = [d for d in sorted(dirnames) if not d.startswith(".")]

            for filename in sorted(filenames):
                candidate = root_path / filename
                if not self.allow_symlinks and candidate.is_symlink():
                    continue
                if is_supported_image(candidate):
                    candidates.append(candidate)

        return sorted(candidates)

    def poll_ready(self) -> list[Path]:
        """Scan ``incoming_dir`` once and return paths that are stable and ready."""
        now = self._clock()
        seen: set[Path] = set()
        ready: list[Path] = []

        for path in self._iter_candidate_files():
            seen.add(path)
            try:
                stat_result = path.stat()
            except OSError:
                continue

            if stat_result.st_size <= 0:
                self._tracked.pop(path, None)
                continue

            sig = FileSignature(
                size=stat_result.st_size,
                mtime_ns=stat_result.st_mtime_ns,
            )
            entry = self._tracked.get(path)

            if entry is None:
                self._tracked[path] = _TrackedEntry(
                    signature=sig,
                    last_change_time=now,
                    stable_ticks=1 if self.debounce_seconds == 0 else 0,
                )
                entry = self._tracked[path]
                if (
                    self.debounce_seconds == 0
                    and self.stability_checks <= 1
                    and _is_readable(path)
                ):
                    entry.dispatched_signature = sig
                    ready.append(path)
                continue

            if entry.signature != sig:
                entry.signature = sig
                entry.last_change_time = now
                entry.stable_ticks = 0
                continue

            if entry.dispatched_signature == sig:
                continue

            if (now - entry.last_change_time) < self.debounce_seconds:
                continue

            if not _is_readable(path):
                # File is still locked by writer (common on Windows during copy/export).
                entry.last_change_time = now
                entry.stable_ticks = 0
                continue

            entry.stable_ticks += 1
            if entry.stable_ticks >= self.stability_checks:
                entry.dispatched_signature = sig
                ready.append(path)

        # Prune files removed from incoming/.
        for stale_path in [p for p in self._tracked if p not in seen]:
            del self._tracked[stale_path]

        return ready

    def reset_path(self, path: Path) -> None:
        """Clear dispatched state for ``path`` (e.g. to allow retry after transient error)."""
        self._tracked.pop(path, None)
