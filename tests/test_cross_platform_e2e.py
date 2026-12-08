"""End-to-end cross-platform tests (Windows & Linux) for PixelForge."""

from __future__ import annotations

import socket
import threading
import time
from pathlib import Path

import pytest
from PIL import Image

from pixelforge.config import PixelForgeConfig
from pixelforge.pipeline import PixelForgePipeline


def test_watch_loop_processes_newly_dropped_unicode_file(tmp_path: Path) -> None:
    config = PixelForgeConfig(
        root_dir=tmp_path,
        debounce_seconds=0.05,
        stability_checks=1,
        poll_interval_seconds=0.02,
    )
    pipeline = PixelForgePipeline(config)
    stop_event = threading.Event()
    results = []

    def _run_watch() -> None:
        results.extend(pipeline.watch(stop_event=stop_event, max_cycles=50))

    worker = threading.Thread(target=_run_watch, daemon=True)
    worker.start()

    try:
        target = pipeline.paths.incoming / "Vacation 2026" / "café & beach.PNG"
        target.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (40, 40), (90, 160, 220)).save(target, format="PNG")

        expected_out = pipeline.paths.output / "Vacation 2026" / "café & beach.webp"
        deadline = time.monotonic() + 5.0
        while not expected_out.is_file() and time.monotonic() < deadline:
            time.sleep(0.02)

        assert expected_out.is_file()
    finally:
        stop_event.set()
        worker.join(timeout=3.0)

    assert any(o.status == "encoded" for o in results)


def test_end_to_end_lossy_webp_passthrough_and_uppercase_extensions(
    tmp_path: Path,
) -> None:
    config = PixelForgeConfig(root_dir=tmp_path)
    pipeline = PixelForgePipeline(config)

    lossy_src = pipeline.paths.incoming / "existing.WebP"
    Image.new("RGB", (64, 64), (10, 20, 240)).save(
        lossy_src, format="WEBP", lossless=False, quality=65
    )
    original_bytes = lossy_src.read_bytes()

    jpg_src = pipeline.paths.incoming / "camera.JPG"
    Image.new("RGB", (64, 64), (200, 100, 50)).save(jpg_src, format="JPEG", quality=90)

    outcomes = pipeline.run_once()
    by_name = {o.relative_path.name: o for o in outcomes}

    assert by_name["existing.WebP"].status == "passthrough_webp"
    assert (pipeline.paths.output / "existing.webp").read_bytes() == original_bytes
    assert by_name["camera.JPG"].status == "encoded"
    assert (pipeline.paths.output / "camera.webp").is_file()


def test_pipeline_operates_completely_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _block_network(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Network access is forbidden in PixelForge")

    monkeypatch.setattr(socket, "create_connection", _block_network)

    config = PixelForgeConfig(root_dir=tmp_path)
    pipeline = PixelForgePipeline(config)
    src = pipeline.paths.incoming / "offline.png"
    Image.new("RGBA", (32, 32), (10, 200, 100, 180)).save(src, format="PNG")

    outcomes = pipeline.run_once()
    assert len(outcomes) == 1
    assert outcomes[0].status == "encoded"
    assert (pipeline.paths.output / "offline.webp").is_file()
