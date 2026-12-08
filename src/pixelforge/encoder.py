"""Atomic, smart WebP encoder preserving EXIF orientation, ICC profiles, and alpha."""

from __future__ import annotations

import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps, ImageSequence

from pixelforge.classifier import ImageProfile, classify_image
from pixelforge.config import PixelForgeConfig


@dataclass(frozen=True, slots=True)
class EncodeResult:
    """Outcome of encoding or passing through a staged image into ``output/``."""

    output_path: Path
    encoding_mode: str
    output_size: int
    profile: ImageProfile


def _atomic_write_temp_and_replace(
    destination_path: Path,
    writer_fn: Any,
) -> int:
    """Write via a temp file in ``destination_path.parent`` then atomically replace."""
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{destination_path.stem}_",
        suffix=".webp.tmp",
        dir=destination_path.parent,
    )
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        writer_fn(tmp_path)
        with tmp_path.open("r+b") as handle:
            os.fsync(handle.fileno())
        os.replace(tmp_path, destination_path)
        return destination_path.stat().st_size
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _needs_exif_transpose(raw_img: Image.Image) -> bool:
    """Return True only when EXIF orientation tag (274) indicates non-identity rotation."""
    try:
        orientation = raw_img.getexif().get(274, 1)
        return orientation not in (1, None)
    except Exception:
        return False


def _encode_static_image(
    staged_path: Path,
    tmp_path: Path,
    profile: ImageProfile,
    config: PixelForgeConfig,
) -> None:
    with Image.open(staged_path) as raw_img:
        icc_profile = raw_img.info.get("icc_profile")
        img = (
            ImageOps.exif_transpose(raw_img)
            if _needs_exif_transpose(raw_img)
            else raw_img
        )
        target_mode = "RGBA" if profile.has_meaningful_alpha else "RGB"
        if img.mode != target_mode:
            img = img.convert(target_mode)

        save_kwargs: dict[str, Any] = {
            "format": "WEBP",
            "method": config.webp_method,
        }
        if icc_profile:
            save_kwargs["icc_profile"] = icc_profile
        if profile.recommended_lossless:
            save_kwargs["lossless"] = True
            save_kwargs["quality"] = 100
        else:
            save_kwargs["lossless"] = False
            save_kwargs["quality"] = config.lossy_quality

        img.save(tmp_path, **save_kwargs)


def _encode_animated_image(
    staged_path: Path,
    tmp_path: Path,
    profile: ImageProfile,
    config: PixelForgeConfig,
) -> None:
    with Image.open(staged_path) as raw_img:
        icc_profile = raw_img.info.get("icc_profile")
        target_mode = "RGBA" if profile.has_meaningful_alpha else "RGB"
        frames: list[Image.Image] = []
        durations: list[int] = []
        for frame in ImageSequence.Iterator(raw_img):
            durations.append(int(frame.info.get("duration", 100)))
            converted = frame.convert(target_mode)
            frames.append(converted)

        save_kwargs: dict[str, Any] = {
            "format": "WEBP",
            "save_all": True,
            "append_images": frames[1:],
            "duration": durations,
            "loop": int(raw_img.info.get("loop", 0)),
            "lossless": profile.recommended_lossless,
            "quality": 100 if profile.recommended_lossless else config.lossy_quality,
            "method": config.webp_method,
        }
        if icc_profile:
            save_kwargs["icc_profile"] = icc_profile
        frames[0].save(tmp_path, **save_kwargs)


def encode_to_webp(
    staged_path: Path,
    destination_path: Path,
    config: PixelForgeConfig,
) -> EncodeResult:
    """Encode ``staged_path`` to WebP at ``destination_path`` using smart classification."""
    profile = classify_image(staged_path)

    if profile.category == "passthrough_webp":
        size = _atomic_write_temp_and_replace(
            destination_path,
            lambda tmp: shutil.copy2(staged_path, tmp),
        )
        return EncodeResult(
            output_path=destination_path,
            encoding_mode="passthrough_webp",
            output_size=size,
            profile=profile,
        )

    if profile.category == "animated":
        size = _atomic_write_temp_and_replace(
            destination_path,
            lambda tmp: _encode_animated_image(staged_path, tmp, profile, config),
        )
        mode = "animated_lossless" if profile.recommended_lossless else "animated_lossy"
        return EncodeResult(
            output_path=destination_path,
            encoding_mode=mode,
            output_size=size,
            profile=profile,
        )

    size = _atomic_write_temp_and_replace(
        destination_path,
        lambda tmp: _encode_static_image(staged_path, tmp, profile, config),
    )
    mode = "lossless" if profile.recommended_lossless else "lossy"
    return EncodeResult(
        output_path=destination_path,
        encoding_mode=mode,
        output_size=size,
        profile=profile,
    )
