"""Configuration and directory layout for PixelForge."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def default_max_workers() -> int:
    """Choose a balanced default worker thread count for local CPU cores."""
    return max(1, min(8, os.cpu_count() or 2))


@dataclass(frozen=True, slots=True)
class WorkflowPaths:
    """Resolved filesystem paths for the incoming -> processing -> output pipeline."""

    root: Path
    incoming: Path
    processing: Path
    output: Path
    failed: Path
    state: Path

    @classmethod
    def from_root(cls, root: Path | str) -> WorkflowPaths:
        """Build resolved workflow directory paths rooted at ``root``."""
        resolved_root = Path(root).resolve()
        return cls(
            root=resolved_root,
            incoming=resolved_root / "incoming",
            processing=resolved_root / "processing",
            output=resolved_root / "output",
            failed=resolved_root / "failed",
            state=resolved_root / ".pixelforge",
        )

    def ensure_all(self) -> None:
        """Create all required workflow directories if they do not exist."""
        for directory in (
            self.incoming,
            self.processing,
            self.output,
            self.failed,
            self.state,
        ):
            directory.mkdir(parents=True, exist_ok=True)


@dataclass(frozen=True, slots=True)
class PixelForgeConfig:
    """Runtime settings for the local PixelForge WebP workflow."""

    root_dir: Path = Path(".")
    lossy_quality: int = 75
    webp_method: int = 2
    debounce_seconds: float = 0.75
    stability_checks: int = 2
    poll_interval_seconds: float = 0.25
    allow_symlinks: bool = False
    max_workers: int = field(default_factory=default_max_workers)

    def __post_init__(self) -> None:
        if not 1 <= self.lossy_quality <= 100:
            raise ValueError("lossy_quality must be between 1 and 100")
        if not 0 <= self.webp_method <= 6:
            raise ValueError("webp_method must be between 0 and 6")
        if self.debounce_seconds < 0:
            raise ValueError("debounce_seconds must be non-negative")
        if self.stability_checks < 1:
            raise ValueError("stability_checks must be at least 1")
        if self.poll_interval_seconds <= 0:
            raise ValueError("poll_interval_seconds must be positive")
        if self.max_workers < 1:
            raise ValueError("max_workers must be at least 1")

    @property
    def paths(self) -> WorkflowPaths:
        """Return resolved workflow paths for this configuration."""
        return WorkflowPaths.from_root(self.root_dir)
