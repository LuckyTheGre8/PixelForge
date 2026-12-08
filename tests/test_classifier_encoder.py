"""Tests for Priority 3: Smart image classification and WebP encoding."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from pixelforge.classifier import classify_image
from pixelforge.config import PixelForgeConfig
from pixelforge.encoder import encode_to_webp
from pixelforge.webp_inspect import inspect_webp_file


def _create_photo_jpeg(path: Path, size: tuple[int, int] = (320, 320)) -> Path:
    img = Image.new("RGB", size)
    pixels = img.load()
    for y in range(size[1]):
        for x in range(size[0]):
            pixels[x, y] = (
                (x * 3 + y) % 256,
                (x + y * 5) % 256,
                (x * 7 + y * 2) % 256,
            )
    img.save(path, format="JPEG", quality=92)
    return path


def test_classifies_and_encodes_graphic_png_as_lossless(tmp_path: Path) -> None:
    src = tmp_path / "ui_badge.png"
    img = Image.new("RGBA", (120, 120), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rectangle([10, 10, 110, 110], fill=(20, 120, 240, 255))
    img.save(src, format="PNG")

    profile = classify_image(src)
    assert profile.category == "graphic"
    assert profile.has_meaningful_alpha is True
    assert profile.recommended_lossless is True

    out = tmp_path / "out" / "ui_badge.webp"
    result = encode_to_webp(src, out, PixelForgeConfig(root_dir=tmp_path))
    assert result.encoding_mode == "lossless"
    assert out.is_file()
    assert inspect_webp_file(out).has_lossless_vp8l is True


def test_classifies_and_encodes_photo_jpeg_as_lossy(tmp_path: Path) -> None:
    src = _create_photo_jpeg(tmp_path / "landscape.jpg")
    profile = classify_image(src)
    assert profile.category == "photo"
    assert profile.recommended_lossless is False

    out = tmp_path / "out" / "landscape.webp"
    result = encode_to_webp(src, out, PixelForgeConfig(root_dir=tmp_path, lossy_quality=80))
    assert result.encoding_mode == "lossy"
    assert out.is_file()
    assert inspect_webp_file(out).has_lossy_vp8 is True


def test_passthrough_lossy_webp_is_byte_identical(tmp_path: Path) -> None:
    src = tmp_path / "already_lossy.webp"
    Image.new("RGB", (64, 64), (10, 180, 90)).save(src, format="WEBP", lossless=False, quality=60)
    original_bytes = src.read_bytes()

    out = tmp_path / "out" / "already_lossy.webp"
    result = encode_to_webp(src, out, PixelForgeConfig(root_dir=tmp_path))
    assert result.encoding_mode == "passthrough_webp"
    assert out.read_bytes() == original_bytes


def test_applies_exif_orientation_during_encoding(tmp_path: Path) -> None:
    src = tmp_path / "rotated.jpg"
    # Non-square image (80x40) tagged with EXIF Orientation=6 (90 deg CW -> 40x80 visual).
    img = Image.new("RGB", (80, 40), (200, 50, 50))
    exif = Image.Exif()
    exif[274] = 6  # Orientation = Rotate 90 CW
    img.save(src, format="JPEG", exif=exif.tobytes())

    out = tmp_path / "out" / "rotated.webp"
    encode_to_webp(src, out, PixelForgeConfig(root_dir=tmp_path))
    with Image.open(out) as encoded:
        assert encoded.size == (40, 80)


def test_encodes_animated_gif_to_animated_webp(tmp_path: Path) -> None:
    src = tmp_path / "anim.gif"
    frames = [
        Image.new("RGB", (32, 32), (255, 0, 0)),
        Image.new("RGB", (32, 32), (0, 0, 255)),
    ]
    frames[0].save(src, format="GIF", save_all=True, append_images=frames[1:], duration=80, loop=0)

    out = tmp_path / "out" / "anim.webp"
    result = encode_to_webp(src, out, PixelForgeConfig(root_dir=tmp_path))
    assert result.encoding_mode.startswith("animated_")
    info = inspect_webp_file(out)
    assert info.is_animated is True


def test_classifier_fast_paths_skip_color_sampling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _fail_if_called(*_args: object, **_kwargs: object) -> int:
        raise AssertionError("_count_sample_colors should be skipped on fast path")

    jpg = _create_photo_jpeg(tmp_path / "fast_photo.jpg")
    webp = tmp_path / "fast_webp.webp"
    Image.new("RGB", (64, 64), (10, 20, 30)).save(webp, format="WEBP", quality=75)

    monkeypatch.setattr("pixelforge.classifier._count_sample_colors", _fail_if_called)
    assert classify_image(jpg).category == "photo"
    assert classify_image(webp).category == "passthrough_webp"
