"""Tests for Priority 5: Crash recovery and idempotent processing."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from pixelforge.cli import main
from pixelforge.config import PixelForgeConfig
from pixelforge.pipeline import PixelForgePipeline


def _save_png(path: Path, color: tuple[int, int, int] = (40, 100, 180)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGBA", (48, 48), (*color, 255)).save(path, format="PNG")
    return path


def test_pipeline_is_idempotent_and_preserves_incoming(tmp_path: Path) -> None:
    config = PixelForgeConfig(root_dir=tmp_path)
    pipeline = PixelForgePipeline(config)

    src = _save_png(pipeline.paths.incoming / "albums" / "cover.png")
    src_bytes = src.read_bytes()

    first_run = pipeline.run_once()
    assert len(first_run) == 1
    assert first_run[0].status == "encoded"
    expected_out = pipeline.paths.output / "albums" / "cover.webp"
    assert expected_out.is_file()
    out_mtime = expected_out.stat().st_mtime_ns

    # Second run skips already completed work without rewriting output or touching incoming.
    second_run = pipeline.run_once()
    assert len(second_run) == 1
    assert second_run[0].status == "skipped_existing"
    assert expected_out.stat().st_mtime_ns == out_mtime
    assert src.read_bytes() == src_bytes
    assert list(pipeline.paths.processing.iterdir()) == []


def test_duplicate_hash_under_new_name_reuses_output_without_reencode(
    tmp_path: Path,
) -> None:
    config = PixelForgeConfig(root_dir=tmp_path)
    pipeline = PixelForgePipeline(config)

    first = _save_png(pipeline.paths.incoming / "first.png", (12, 34, 56))
    pipeline.run_once()

    duplicate = pipeline.paths.incoming / "second.png"
    duplicate.write_bytes(first.read_bytes())

    outcomes = pipeline.run_once()
    by_name = {o.relative_path.name: o for o in outcomes}
    assert by_name["first.png"].status == "skipped_existing"
    assert by_name["second.png"].status == "reused_hash"
    assert (pipeline.paths.output / "second.webp").read_bytes() == (
        pipeline.paths.output / "first.webp"
    ).read_bytes()


def test_stem_collision_does_not_overwrite_different_source_output(
    tmp_path: Path,
) -> None:
    config = PixelForgeConfig(root_dir=tmp_path)
    pipeline = PixelForgePipeline(config)

    _save_png(pipeline.paths.incoming / "asset.png", (255, 0, 0))
    jpg = pipeline.paths.incoming / "asset.jpg"
    Image.new("RGB", (48, 48), (0, 255, 0)).save(jpg, format="JPEG", quality=90)

    outcomes = pipeline.run_once()
    outputs = {o.output_path for o in outcomes if o.output_path is not None}
    assert len(outputs) == 2
    assert all(p.is_file() for p in outputs)


def test_startup_recovery_cleans_stale_artifacts_and_resumes_interrupted_jobs(
    tmp_path: Path,
) -> None:
    config = PixelForgeConfig(root_dir=tmp_path)
    pipeline = PixelForgePipeline(config)

    src = _save_png(pipeline.paths.incoming / "interrupted.png")
    # Simulate an interrupted prior run: stale file in processing/, orphaned .webp.tmp in output/,
    # and an in_progress row in manifest.db.
    (pipeline.paths.processing / "deadbeef__interrupted.png").write_bytes(b"partial")
    (pipeline.paths.output / ".interrupted_xyz.webp.tmp").write_bytes(b"half-webp")
    pipeline.manifest.mark_in_progress(
        relative_path=Path("interrupted.png"),
        source_sha256="stalehash",
        source_size=src.stat().st_size,
    )

    outcomes = pipeline.run_once()
    assert len(outcomes) == 1
    assert outcomes[0].status == "encoded"
    assert (pipeline.paths.output / "interrupted.webp").is_file()
    assert list(pipeline.paths.processing.iterdir()) == []
    assert list(pipeline.paths.output.glob("*.webp.tmp")) == []


def test_corrupt_image_quarantines_without_blocking_valid_images_or_deleting_incoming(
    tmp_path: Path,
) -> None:
    config = PixelForgeConfig(root_dir=tmp_path)
    pipeline = PixelForgePipeline(config)

    bad = pipeline.paths.incoming / "broken.png"
    bad.write_bytes(b"not-a-valid-png")
    good = _save_png(pipeline.paths.incoming / "healthy.png")

    outcomes = pipeline.run_once()
    by_name = {o.relative_path.name: o for o in outcomes}

    assert by_name["broken.png"].status == "failed"
    assert by_name["healthy.png"].status == "encoded"
    assert (pipeline.paths.output / "healthy.webp").is_file()
    assert bad.exists() and bad.read_bytes() == b"not-a-valid-png"
    assert good.exists()
    assert any(pipeline.paths.failed.rglob("broken.png.error.json"))


def test_cli_run_once_exit_codes(tmp_path: Path) -> None:
    incoming = tmp_path / "incoming"
    incoming.mkdir()
    _save_png(incoming / "ok.png")

    assert main(["run", "--root", str(tmp_path), "--once"]) == 0
    assert (tmp_path / "output" / "ok.webp").is_file()
