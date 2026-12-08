"""Tests for Priority 4: Reliable filesystem event handling and debouncing."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from PIL import Image

from pixelforge.watcher import DebouncedWatcher


class FakeClock:
    def __init__(self, initial: float = 100.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _save_png(path: Path, color: tuple[int, int, int] = (10, 20, 30)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (24, 24), color).save(path, format="PNG")


def test_debounces_burst_writes_until_stable(tmp_path: Path) -> None:
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    clock = FakeClock()

    watcher = DebouncedWatcher(
        incoming,
        debounce_seconds=1.0,
        stability_checks=2,
        clock=clock,
    )

    target = incoming / "burst.png"
    target.write_bytes(b"partial-1")
    os.utime(target, ns=(1_000_000_000, 1_000_000_000))

    # First observation starts debounce timer.
    assert watcher.poll_ready() == []

    # File changes before debounce elapses -> timer resets.
    clock.advance(0.6)
    _save_png(target)
    os.utime(target, ns=(2_000_000_000, 2_000_000_000))
    assert watcher.poll_ready() == []

    # Still within debounce window after the rewrite.
    clock.advance(0.5)
    assert watcher.poll_ready() == []

    # Debounce elapsed -> first stability check passes (1/2).
    clock.advance(0.6)
    assert watcher.poll_ready() == []

    # Second stability check passes (2/2) -> dispatched once.
    clock.advance(0.1)
    assert watcher.poll_ready() == [target.resolve()]

    # Subsequent poll without file changes does not re-emit.
    clock.advance(1.0)
    assert watcher.poll_ready() == []


def test_ignores_temp_files_and_detects_atomic_rename(tmp_path: Path) -> None:
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    clock = FakeClock()
    watcher = DebouncedWatcher(
        incoming,
        debounce_seconds=0.5,
        stability_checks=1,
        clock=clock,
    )

    part_file = incoming / "upload.png.part"
    _save_png(part_file)
    assert watcher.poll_ready() == []

    final_file = incoming / "upload.png"
    part_file.replace(final_file)
    assert watcher.poll_ready() == []

    clock.advance(0.6)
    assert watcher.poll_ready() == [final_file.resolve()]


def test_waits_when_file_is_locked_by_writer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    clock = FakeClock()
    watcher = DebouncedWatcher(
        incoming,
        debounce_seconds=0.5,
        stability_checks=1,
        clock=clock,
    )

    target = incoming / "locked.png"
    _save_png(target)
    assert watcher.poll_ready() == []

    # Simulate Windows sharing violation during active copy.
    monkeypatch.setattr("pixelforge.watcher._is_readable", lambda _p: False)
    clock.advance(0.6)
    assert watcher.poll_ready() == []

    # Once writer releases handle, debounce restarts and succeeds.
    monkeypatch.setattr("pixelforge.watcher._is_readable", lambda _p: True)
    clock.advance(0.6)
    assert watcher.poll_ready() == [target.resolve()]
