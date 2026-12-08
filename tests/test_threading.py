"""Tests for multi-threaded pipeline execution and concurrency safety."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from PIL import Image

from pixelforge.cli import main
from pixelforge.config import PixelForgeConfig
from pixelforge.pipeline import PixelForgePipeline


def test_config_rejects_invalid_max_workers() -> None:
    with pytest.raises(ValueError, match="max_workers"):
        PixelForgeConfig(max_workers=0)


def test_threaded_run_once_processes_batch_in_parallel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = PixelForgeConfig(root_dir=tmp_path, max_workers=4)
    pipeline = PixelForgePipeline(config)

    for idx in range(12):
        img = Image.new("RGB", (64, 64), ((idx * 20) % 256, 80, 140))
        fmt = "JPEG" if idx % 2 == 0 else "PNG"
        ext = "jpg" if fmt == "JPEG" else "png"
        img.save(pipeline.paths.incoming / f"batch_{idx:02d}.{ext}", format=fmt)

    # Also test concurrent stem collision across two threads.
    Image.new("RGB", (40, 40), (1, 2, 3)).save(
        pipeline.paths.incoming / "collision.png", format="PNG"
    )
    Image.new("RGB", (40, 40), (4, 5, 6)).save(
        pipeline.paths.incoming / "collision.jpg", format="JPEG"
    )

    seen_threads: set[int] = set()
    lock = threading.Lock()
    original_process = pipeline.process_file

    def _tracked_process(path: Path):
        with lock:
            seen_threads.add(threading.get_ident())
        time.sleep(0.01)
        return original_process(path)

    monkeypatch.setattr(pipeline, "process_file", _tracked_process)

    outcomes = pipeline.run_once()
    assert len(outcomes) == 14
    assert all(o.status == "encoded" for o in outcomes)
    assert len(seen_threads) > 1
    assert len({o.output_path for o in outcomes}) == 14
    assert list(pipeline.paths.processing.iterdir()) == []


def test_threaded_watch_drains_concurrent_batches_without_duplicates(
    tmp_path: Path,
) -> None:
    config = PixelForgeConfig(
        root_dir=tmp_path,
        debounce_seconds=0.05,
        stability_checks=1,
        poll_interval_seconds=0.02,
        max_workers=4,
    )
    pipeline = PixelForgePipeline(config)
    for idx in range(6):
        Image.new("RGBA", (32, 32), (idx * 30, 100, 200, 255)).save(
            pipeline.paths.incoming / f"watch_{idx}.png", format="PNG"
        )

    outcomes = pipeline.watch(max_cycles=6)
    assert len(outcomes) == 6
    assert all(o.status == "encoded" for o in outcomes)
    for idx in range(6):
        assert (pipeline.paths.output / f"watch_{idx}.webp").is_file()


def test_cli_accepts_workers_and_method_flags(tmp_path: Path) -> None:
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    Image.new("RGB", (32, 32), (20, 40, 60)).save(incoming / "a.jpg", format="JPEG")
    Image.new("RGB", (32, 32), (80, 100, 120)).save(incoming / "b.png", format="PNG")

    exit_code = main(
        [
            "run",
            "--root",
            str(tmp_path),
            "--once",
            "--quality",
            "75",
            "--method",
            "2",
            "--workers",
            "2",
        ]
    )
    assert exit_code == 0
    assert (tmp_path / "output" / "a.webp").is_file()
    assert (tmp_path / "output" / "b.webp").is_file()
