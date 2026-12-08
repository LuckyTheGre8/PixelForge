"""Baseline tests for PixelForge package structure and workflow layout."""

from pathlib import Path

import pytest

from pixelforge import PixelForgeConfig, WorkflowPaths
from pixelforge.cli import main


def test_workflow_paths_creation(tmp_path: Path) -> None:
    paths = WorkflowPaths.from_root(tmp_path)
    paths.ensure_all()

    assert paths.incoming.is_dir()
    assert paths.processing.is_dir()
    assert paths.output.is_dir()
    assert paths.failed.is_dir()
    assert paths.state.is_dir()


def test_config_validation() -> None:
    defaults = PixelForgeConfig()
    assert defaults.lossy_quality == 75
    assert defaults.webp_method == 2

    with pytest.raises(ValueError, match="lossy_quality"):
        PixelForgeConfig(lossy_quality=0)

    with pytest.raises(ValueError, match="webp_method"):
        PixelForgeConfig(webp_method=7)

    with pytest.raises(ValueError, match="stability_checks"):
        PixelForgeConfig(stability_checks=0)


def test_cli_init_creates_directories(tmp_path: Path) -> None:
    exit_code = main(["init", "--root", str(tmp_path)])
    assert exit_code == 0
    assert (tmp_path / "incoming").is_dir()
    assert (tmp_path / "processing").is_dir()
    assert (tmp_path / "output").is_dir()
