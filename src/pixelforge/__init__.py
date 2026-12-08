"""PixelForge local Image WebP workflow package."""

from pixelforge.classifier import ImageCategory, ImageProfile, classify_image
from pixelforge.config import PixelForgeConfig, WorkflowPaths
from pixelforge.encoder import EncodeResult, encode_to_webp
from pixelforge.manifest import ManifestRecord, ProcessingManifest
from pixelforge.pipeline import PixelForgePipeline, ProcessOutcome, RecoveryReport
from pixelforge.staging import (
    SourceValidationError,
    StagedSource,
    cleanup_staged,
    is_ignored_temp_file,
    is_supported_image,
    quarantine_failed_copy,
    sha256_file,
    stage_source_file,
    validate_incoming_path,
)
from pixelforge.watcher import DebouncedWatcher, FileSignature
from pixelforge.webp_inspect import WebPInfo, inspect_webp_bytes, inspect_webp_file

__all__ = [
    "DebouncedWatcher",
    "EncodeResult",
    "FileSignature",
    "ImageCategory",
    "ImageProfile",
    "ManifestRecord",
    "PixelForgeConfig",
    "PixelForgePipeline",
    "ProcessOutcome",
    "ProcessingManifest",
    "RecoveryReport",
    "SourceValidationError",
    "StagedSource",
    "WebPInfo",
    "WorkflowPaths",
    "classify_image",
    "cleanup_staged",
    "encode_to_webp",
    "inspect_webp_bytes",
    "inspect_webp_file",
    "is_ignored_temp_file",
    "is_supported_image",
    "quarantine_failed_copy",
    "sha256_file",
    "stage_source_file",
    "validate_incoming_path",
]
__version__ = "0.1.0"
