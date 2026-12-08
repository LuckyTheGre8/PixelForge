"""End-to-end incoming -> processing -> output pipeline with crash recovery."""

from __future__ import annotations

import shutil
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pixelforge.config import PixelForgeConfig, WorkflowPaths
from pixelforge.encoder import _atomic_write_temp_and_replace, encode_to_webp
from pixelforge.manifest import ProcessingManifest
from pixelforge.staging import (
    cleanup_staged,
    quarantine_failed_copy,
    sha256_file,
    stage_source_file,
    validate_incoming_path,
)
from pixelforge.watcher import DebouncedWatcher

OutcomeStatus = Literal[
    "encoded",
    "passthrough_webp",
    "skipped_existing",
    "reused_hash",
    "failed",
]


@dataclass(frozen=True, slots=True)
class ProcessOutcome:
    """Result for a single incoming image processed by the pipeline."""

    relative_path: Path
    status: OutcomeStatus
    output_path: Path | None = None
    encoding_mode: str | None = None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class RecoveryReport:
    """Summary of startup crash-recovery cleanup actions."""

    removed_processing_files: int
    cleaned_output_temps: int
    interrupted_jobs_reset: int


class PixelForgePipeline:
    """Orchestrates incoming -> processing -> output with idempotency and recovery."""

    def __init__(self, config: PixelForgeConfig) -> None:
        self.config = config
        self.paths: WorkflowPaths = config.paths
        self.paths.ensure_all()
        self.manifest = ProcessingManifest(self.paths.state / "manifest.db")
        self._output_lock = threading.Lock()
        self._reserved_outputs: set[Path] = set()

    def recover_on_startup(self) -> RecoveryReport:
        """Clean interrupted artifacts in ``processing/`` and ``output/`` before running."""
        self.paths.ensure_all()

        removed_processing = 0
        for item in self.paths.processing.iterdir():
            if item.is_file() or item.is_symlink():
                item.unlink(missing_ok=True)
                removed_processing += 1
            elif item.is_dir():
                shutil.rmtree(item, ignore_errors=True)
                removed_processing += 1

        cleaned_temps = 0
        for tmp_file in self.paths.output.rglob("*.webp.tmp"):
            if tmp_file.is_file():
                tmp_file.unlink(missing_ok=True)
                cleaned_temps += 1

        interrupted_reset = self.manifest.reset_in_progress_to_interrupted()
        return RecoveryReport(
            removed_processing_files=removed_processing,
            cleaned_output_temps=cleaned_temps,
            interrupted_jobs_reset=interrupted_reset,
        )

    def _reserve_output_path(self, relative_path: Path, source_sha256: str) -> Path:
        """Reserve a collision-safe ``output/`` WebP path across concurrent workers."""
        with self._output_lock:
            existing = self.manifest.get_by_relative_path(relative_path)
            if existing is not None and existing.output_path is not None:
                target = Path(existing.output_path)
            else:
                default_target = (self.paths.output / relative_path).with_suffix(".webp")
                resolved_default = default_target.resolve()
                if not default_target.exists() and resolved_default not in self._reserved_outputs:
                    target = default_target
                else:
                    disambiguated_name = f"{relative_path.stem}__{source_sha256[:8]}.webp"
                    target = (self.paths.output / relative_path).with_name(disambiguated_name)
            self._reserved_outputs.add(target.resolve())
            return target

    def _release_output_path(self, target: Path | None) -> None:
        """Release an in-flight output path reservation."""
        if target is None:
            return
        with self._output_lock:
            self._reserved_outputs.discard(target.resolve())

    def process_file(self, source_path: Path) -> ProcessOutcome:
        """Process a single image from ``incoming/`` through ``processing/`` to ``output/``."""
        resolved_source, relative_path = validate_incoming_path(
            self.paths.incoming,
            source_path,
            allow_symlinks=self.config.allow_symlinks,
        )
        file_hash = sha256_file(resolved_source)
        source_size = resolved_source.stat().st_size

        existing = self.manifest.is_exact_completed(relative_path, file_hash)
        if existing is not None and existing.output_path is not None:
            return ProcessOutcome(
                relative_path=relative_path,
                status="skipped_existing",
                output_path=Path(existing.output_path),
                encoding_mode=existing.encoding_mode,
            )

        staged = stage_source_file(
            self.paths,
            resolved_source,
            allow_symlinks=self.config.allow_symlinks,
        )
        self.manifest.mark_in_progress(relative_path, staged.sha256, staged.size_bytes)
        destination: Path | None = None

        try:
            destination = self._reserve_output_path(relative_path, staged.sha256)

            reusable = self.manifest.find_completed_by_hash(staged.sha256)
            if reusable is not None and reusable.output_path is not None:
                reusable_src = Path(reusable.output_path)
                if reusable_src.resolve() != destination.resolve():
                    out_size = _atomic_write_temp_and_replace(
                        destination,
                        lambda tmp: shutil.copy2(reusable_src, tmp),
                    )
                else:
                    out_size = reusable_src.stat().st_size
                mode = reusable.encoding_mode or "reused_hash"
                self.manifest.mark_completed(
                    relative_path=relative_path,
                    source_sha256=staged.sha256,
                    output_path=destination,
                    encoding_mode=mode,
                    source_size=staged.size_bytes,
                    output_size=out_size,
                )
                return ProcessOutcome(
                    relative_path=relative_path,
                    status="reused_hash",
                    output_path=destination,
                    encoding_mode=mode,
                )

            result = encode_to_webp(staged.staged_path, destination, self.config)
            self.manifest.mark_completed(
                relative_path=relative_path,
                source_sha256=staged.sha256,
                output_path=result.output_path,
                encoding_mode=result.encoding_mode,
                source_size=staged.size_bytes,
                output_size=result.output_size,
            )
            status: OutcomeStatus = (
                "passthrough_webp"
                if result.encoding_mode == "passthrough_webp"
                else "encoded"
            )
            return ProcessOutcome(
                relative_path=relative_path,
                status=status,
                output_path=result.output_path,
                encoding_mode=result.encoding_mode,
            )
        except Exception as exc:
            self.manifest.mark_failed(
                relative_path=relative_path,
                source_sha256=staged.sha256,
                source_size=source_size,
                error_message=str(exc),
            )
            quarantine_failed_copy(
                self.paths,
                resolved_source,
                exc,
                relative_path=relative_path,
            )
            return ProcessOutcome(
                relative_path=relative_path,
                status="failed",
                error=str(exc),
            )
        finally:
            self._release_output_path(destination)
            cleanup_staged(staged)

    def run_once(self) -> list[ProcessOutcome]:
        """Recover from any prior crash and process all current ``incoming/`` images."""
        self.recover_on_startup()
        scanner = DebouncedWatcher(
            self.paths.incoming,
            debounce_seconds=0.0,
            stability_checks=1,
            allow_symlinks=self.config.allow_symlinks,
        )
        ready_paths = scanner.poll_ready()
        if not ready_paths:
            return []
        if self.config.max_workers == 1 or len(ready_paths) == 1:
            return [self.process_file(path) for path in ready_paths]

        worker_count = min(self.config.max_workers, len(ready_paths))
        with ThreadPoolExecutor(
            max_workers=worker_count,
            thread_name_prefix="pixelforge",
        ) as executor:
            return list(executor.map(self.process_file, ready_paths))

    def watch(
        self,
        *,
        stop_event: threading.Event | None = None,
        max_cycles: int | None = None,
    ) -> list[ProcessOutcome]:
        """Continuously watch ``incoming/`` and encode ready images in a worker pool."""
        self.recover_on_startup()
        watcher = DebouncedWatcher(
            self.paths.incoming,
            debounce_seconds=self.config.debounce_seconds,
            stability_checks=self.config.stability_checks,
            allow_symlinks=self.config.allow_symlinks,
        )
        outcomes: list[ProcessOutcome] = []
        in_flight: dict[Future[ProcessOutcome], Path] = {}
        cycles = 0

        def _collect_done() -> None:
            done_futures = [fut for fut in in_flight if fut.done()]
            for fut in done_futures:
                in_flight.pop(fut)
                outcomes.append(fut.result())

        with ThreadPoolExecutor(
            max_workers=self.config.max_workers,
            thread_name_prefix="pixelforge",
        ) as executor:
            while True:
                _collect_done()
                if stop_event is not None and stop_event.is_set():
                    break
                if max_cycles is not None and cycles >= max_cycles:
                    break

                active_paths = set(in_flight.values())
                for path in watcher.poll_ready():
                    if path not in active_paths:
                        future = executor.submit(self.process_file, path)
                        in_flight[future] = path
                        active_paths.add(path)

                cycles += 1
                if max_cycles is not None and cycles >= max_cycles:
                    break
                time.sleep(self.config.poll_interval_seconds)

            for fut in list(in_flight):
                outcomes.append(fut.result())
            in_flight.clear()

        return outcomes
