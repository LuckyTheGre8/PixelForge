# PixelForge

Local, non-destructive `incoming → processing → output` Image WebP workflow.

## Guarantees

1. **Source protection:** Originals in `incoming/` are never modified, moved, or deleted; files are staged into `processing/` via validated copies.
2. **No repeated lossy WebP recompression:** Existing WebP files (`VP8 `, `VP8L`, `ANIM`) are inspected via seek-based RIFF header parsing and passed through verbatim, while SHA-256 tracking prevents re-encoding unchanged or duplicate content.
3. **Smart, fast classification & encoding:** Graphics, UI assets, and transparent images use lossless WebP; photographic images use lossy WebP (`--quality 75`, `--method 2` by default) with fast JPEG/WebP classification shortcuts, lazy EXIF orientation checks, and ICC profile preservation.
4. **Threaded conversion:** Uses a `ThreadPoolExecutor` worker pool (`--workers`, auto-scaled up to 8 threads) backed by a thread-safe WAL SQLite manifest and collision-safe output path reservation.
5. **Reliable debounced watching:** Ignores partial/temp files (`.tmp`, `.part`, `.crdownload`, dotfiles) and waits for file size, mtime, and read-lock stability before processing.
6. **Crash recovery & idempotency:** Cleans interrupted `processing/` and `*.webp.tmp` files on startup, resets stale `in_progress` jobs, writes outputs atomically, and quarantines corrupt inputs in `failed/` without blocking valid files.
7. **100% local:** Zero cloud dependencies or external network calls.

## Usage

```bash
pip install -e ".[dev]"
pixelforge init --root .
pixelforge run --root . --once --quality 75 --method 2 --workers 4
pixelforge run --root .
```

## Tests

```bash
pytest -v
```
