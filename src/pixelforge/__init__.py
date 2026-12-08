"""PixelForge local Image WebP workflow package."""

from pixelforge.config import PixelForgeConfig, WorkflowPaths
from pixelforge.manifest import ManifestRecord, ProcessingManifest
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
from pixelforge.webp_inspect import WebPInfo, inspect_webp_bytes, inspect_webp_file

__all__ = [
    "ManifestRecord",
    "PixelForgeConfig",
    "ProcessingManifest",
    "SourceValidationError",
    "StagedSource",
    "WebPInfo",
    "WorkflowPaths",
    "cleanup_staged",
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
