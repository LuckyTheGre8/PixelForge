"""Command-line entrypoint for PixelForge."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Sequence

from pixelforge.config import PixelForgeConfig
from pixelforge.pipeline import PixelForgePipeline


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

    run_parser = subparsers.add_parser(
        "run",
        help="Run the incoming -> processing -> output WebP workflow.",
    )
    run_parser.add_argument(
        "--root",
        type=Path,
        default=Path("."),
        help="Workspace root directory (default: current directory).",
    )
    run_parser.add_argument(
        "--once",
        action="store_true",
        help="Process current incoming files once and exit.",
    )
    run_parser.add_argument(
        "--quality",
        type=int,
        default=75,
        help="Lossy WebP quality for photographic images (1-100, default: 75).",
    )
    run_parser.add_argument(
        "--method",
        type=int,
        default=2,
        help="WebP compression effort method (0=fastest, 6=smallest, default: 2).",
    )
    run_parser.add_argument(
        "--debounce",
        type=float,
        default=0.75,
        help="Debounce window in seconds while watching (default: 0.75).",
    )
    run_parser.add_argument(
        "--workers",
        type=int,
        default=None,
        help="Worker threads for parallel conversion (default: auto).",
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

    if args.command == "run":
        config_kwargs = {
            "root_dir": args.root,
            "lossy_quality": args.quality,
            "webp_method": args.method,
            "debounce_seconds": args.debounce,
        }
        if args.workers is not None:
            config_kwargs["max_workers"] = args.workers
        config = PixelForgeConfig(**config_kwargs)
        pipeline = PixelForgePipeline(config)
        if args.once:
            outcomes = pipeline.run_once()
            has_failure = any(o.status == "failed" for o in outcomes)
            return 1 if has_failure else 0
        try:
            pipeline.watch()
        except KeyboardInterrupt:
            return 0
        return 0

    parser.error(f"Unknown command: {args.command}")
    return 2
