"""Command-line entrypoint for PixelForge."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Sequence

from pixelforge.config import PixelForgeConfig


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser for PixelForge."""
    parser = argparse.ArgumentParser(
        prog="pixelforge",
        description="PixelForge local incoming -> processing -> output WebP workflow.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser(
        "init",
        help="Initialize incoming, processing, output, failed, and state directories.",
    )
    init_parser.add_argument(
        "--root",
        type=Path,
        default=Path("."),
        help="Workspace root directory (default: current directory).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the PixelForge CLI."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "init":
        config = PixelForgeConfig(root_dir=args.root)
        config.paths.ensure_all()
        return 0

    parser.error(f"Unknown command: {args.command}")
    return 2
