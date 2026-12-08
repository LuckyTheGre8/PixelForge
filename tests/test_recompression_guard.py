"""Tests for Priority 2: Preventing repeated lossy WebP recompression."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from PIL import Image

from pixelforge.manifest import ProcessingManifest
from pixelforge.webp_inspect import inspect_webp_bytes, inspect_webp_file


def _make_webp_bytes(*, lossless: bool, animated: bool = False) -> bytes:
    buf = BytesIO()
    if animated:
        frames = [
            Image.new("RGBA", (24, 24), (255, 0, 0, 255)),
            Image.new("RGBA", (24, 24), (0, 255, 0, 255)),
        ]
        frames[0].save(
            buf,
            format="WEBP",
            save_all=True,
            append_images=frames[1:],
            duration=100,
            loop=0,
            lossless=lossless,
        )
    else:
        img = Image.new("RGB", (32, 32), (30, 144, 255))
        img.save(buf, format="WEBP", lossless=lossless, quality=75)
    return buf.getvalue()


def test_detects_lossy_vp8_webp(tmp_path: Path) -> None:
    webp_path = tmp_path / "lossy.webp"
    webp_path.write_bytes(_make_webp_bytes(lossless=False))

    info = inspect_webp_file(webp_path)
    assert info.is_webp is True
    assert info.has_lossy_vp8 is True
    assert info.has_lossless_vp8l is False
    assert info.is_already_lossy is True
    assert info.requires_passthrough is True


def test_detects_lossless_vp8l_webp(tmp_path: Path) -> None:
    webp_path = tmp_path / "lossless.webp"
    webp_path.write_bytes(_make_webp_bytes(lossless=True))

    info = inspect_webp_file(webp_path)
    assert info.is_webp is True
    assert info.has_lossless_vp8l is True
    assert info.has_lossy_vp8 is False
    assert info.is_already_lossy is False
    assert info.requires_passthrough is True


def test_detects_animated_webp() -> None:
    raw = _make_webp_bytes(lossless=False, animated=True)
    info = inspect_webp_bytes(raw)
    assert info.is_webp is True
    assert info.is_animated is True
    assert info.requires_passthrough is True


def test_non_webp_bytes_not_flagged() -> None:
    buf = BytesIO()
    Image.new("RGB", (16, 16), (10, 20, 30)).save(buf, format="PNG")
    info = inspect_webp_bytes(buf.getvalue())
    assert info.is_webp is False
    assert info.requires_passthrough is False


def test_manifest_skips_exact_completed_and_reuses_matching_hash(tmp_path: Path) -> None:
    manifest = ProcessingManifest(tmp_path / ".pixelforge" / "manifest.db")
    output_file = tmp_path / "output" / "photo.webp"
    output_file.parent.mkdir(parents=True, exist_ok=True)
    output_file.write_bytes(_make_webp_bytes(lossless=False))

    manifest.mark_completed(
        relative_path=Path("photo.jpg"),
        source_sha256="abc123",
        output_path=output_file,
        encoding_mode="lossy",
        source_size=1000,
        output_size=output_file.stat().st_size,
    )

    exact = manifest.is_exact_completed(Path("photo.jpg"), "abc123")
    assert exact is not None
    assert exact.encoding_mode == "lossy"

    # Different filename with identical content hash can reuse encoded output without recompression.
    reusable = manifest.find_completed_by_hash("abc123")
    assert reusable is not None
    assert reusable.output_path == str(output_file)

    # If output was removed on disk, manifest does not falsely claim completion.
    output_file.unlink()
    assert manifest.is_exact_completed(Path("photo.jpg"), "abc123") is None
    assert manifest.find_completed_by_hash("abc123") is None
