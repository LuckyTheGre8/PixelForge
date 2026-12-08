"""Smart image classification to pick lossless vs lossy WebP encoding."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from PIL import Image

from pixelforge.webp_inspect import inspect_webp_file

ImageCategory = Literal["passthrough_webp", "animated", "graphic", "photo"]


@dataclass(frozen=True, slots=True)
class ImageProfile:
    """Classification metadata guiding WebP encoding choices."""

    format_name: str
    mode: str
    width: int
    height: int
    has_meaningful_alpha: bool
    is_animated: bool
    unique_sample_colors: int
    category: ImageCategory
    recommended_lossless: bool
    reason: str


def _has_meaningful_alpha(img: Image.Image) -> bool:
    """Return True if the image carries non-opaque transparency."""
    if img.mode == "P" and "transparency" in img.info:
        return True
    if "A" not in img.getbands():
        return False
    alpha_band = img.getchannel("A")
    min_alpha, _ = alpha_band.getextrema()
    return min_alpha < 255


def _count_sample_colors(img: Image.Image, max_dim: int = 128) -> int:
    """Count unique RGB colors on a bounded thumbnail for fast graphics detection."""
    if hasattr(img, "draft"):
        try:
            img.draft("RGB", (max_dim, max_dim))
        except Exception:
            pass
    sample = img.copy()
    sample.thumbnail((max_dim, max_dim), Image.Resampling.NEAREST)
    rgb = sample.convert("RGB")
    colors = rgb.getcolors(maxcolors=257)
    if colors is None:
        return 257
    return len(colors)


def classify_image(path: Path) -> ImageProfile:
    """Inspect and classify an image file as passthrough WebP, animated, graphic, or photo."""
    webp_info = inspect_webp_file(path)
    with Image.open(path) as raw_img:
        fmt = (raw_img.format or path.suffix.lstrip(".") or "UNKNOWN").upper()
        width, height = raw_img.size

        if webp_info.requires_passthrough:
            return ImageProfile(
                format_name=fmt,
                mode=raw_img.mode,
                width=width,
                height=height,
                has_meaningful_alpha="A" in raw_img.getbands(),
                is_animated=webp_info.is_animated,
                unique_sample_colors=0,
                category="passthrough_webp",
                recommended_lossless=not webp_info.is_already_lossy,
                reason="Existing WebP preserved verbatim to avoid repeated compression",
            )

        n_frames = getattr(raw_img, "n_frames", 1)
        is_animated = bool(getattr(raw_img, "is_animated", False) and n_frames > 1)
        alpha = _has_meaningful_alpha(raw_img)

        if is_animated:
            sample_colors = _count_sample_colors(raw_img)
            return ImageProfile(
                format_name=fmt,
                mode=raw_img.mode,
                width=width,
                height=height,
                has_meaningful_alpha=alpha,
                is_animated=True,
                unique_sample_colors=sample_colors,
                category="animated",
                recommended_lossless=fmt == "GIF" or alpha or sample_colors <= 256,
                reason="Multi-frame animated image",
            )

        if fmt in {"JPEG", "JPG"} and not alpha:
            return ImageProfile(
                format_name=fmt,
                mode=raw_img.mode,
                width=width,
                height=height,
                has_meaningful_alpha=False,
                is_animated=False,
                unique_sample_colors=257,
                category="photo",
                recommended_lossless=False,
                reason="Continuous-tone photographic image",
            )

        is_palette_or_bilevel = raw_img.mode in {"1", "P", "PA"}
        is_small_non_jpeg = max(width, height) <= 256 and fmt not in {"JPEG", "JPG"}
        if alpha or is_palette_or_bilevel or is_small_non_jpeg:
            return ImageProfile(
                format_name=fmt,
                mode=raw_img.mode,
                width=width,
                height=height,
                has_meaningful_alpha=alpha,
                is_animated=False,
                unique_sample_colors=0,
                category="graphic",
                recommended_lossless=True,
                reason="Sharp graphics, transparency, or low-color artwork",
            )

        sample_colors = _count_sample_colors(raw_img)
        if sample_colors <= 256 and fmt not in {"JPEG", "JPG"}:
            return ImageProfile(
                format_name=fmt,
                mode=raw_img.mode,
                width=width,
                height=height,
                has_meaningful_alpha=False,
                is_animated=False,
                unique_sample_colors=sample_colors,
                category="graphic",
                recommended_lossless=True,
                reason="Sharp graphics, transparency, or low-color artwork",
            )

        return ImageProfile(
            format_name=fmt,
            mode=raw_img.mode,
            width=width,
            height=height,
            has_meaningful_alpha=False,
            is_animated=False,
            unique_sample_colors=sample_colors,
            category="photo",
            recommended_lossless=False,
            reason="Continuous-tone photographic image",
        )
