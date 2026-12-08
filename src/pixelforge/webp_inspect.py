"""Pure-Python RIFF/WebP container inspection to prevent lossy recompression."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class WebPInfo:
    """Structural summary of a WebP RIFF container."""

    is_webp: bool
    chunks: tuple[str, ...]
    has_lossy_vp8: bool
    has_lossless_vp8l: bool
    is_animated: bool

    @property
    def is_already_lossy(self) -> bool:
        """Return True when the WebP bitstream contains lossy VP8 image data."""
        return self.is_webp and self.has_lossy_vp8

    @property
    def requires_passthrough(self) -> bool:
        """Return True when the file should be copied rather than re-encoded."""
        return self.is_webp and (
            self.has_lossy_vp8 or self.has_lossless_vp8l or self.is_animated
        )


def _walk_chunks(data: bytes, start: int, end: int) -> list[tuple[str, int, int]]:
    """Parse RIFF chunks in ``data[start:end]`` returning ``(fourcc, payload_start, payload_end)``."""
    found: list[tuple[str, int, int]] = []
    offset = start
    while offset + 8 <= end:
        fourcc = data[offset : offset + 4].decode("ascii", errors="replace")
        chunk_size = struct.unpack_from("<I", data, offset + 4)[0]
        payload_start = offset + 8
        payload_end = min(payload_start + chunk_size, end)
        found.append((fourcc, payload_start, payload_end))
        # RIFF chunks are padded to an even byte boundary.
        padded_size = chunk_size + (chunk_size & 1)
        next_offset = payload_start + padded_size
        if next_offset <= offset:
            break
        offset = next_offset
    return found


def inspect_webp_bytes(data: bytes) -> WebPInfo:
    """Inspect raw bytes and classify WebP bitstream chunks (VP8, VP8L, ANIM)."""
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return WebPInfo(
            is_webp=False,
            chunks=(),
            has_lossy_vp8=False,
            has_lossless_vp8l=False,
            is_animated=False,
        )

    riff_size = struct.unpack_from("<I", data, 4)[0]
    container_end = min(len(data), 8 + riff_size)
    top_chunks = _walk_chunks(data, 12, container_end)

    chunk_names: list[str] = []
    has_lossy = False
    has_lossless = False
    is_animated = False

    for fourcc, p_start, p_end in top_chunks:
        chunk_names.append(fourcc)
        if fourcc == "VP8 ":
            has_lossy = True
        elif fourcc == "VP8L":
            has_lossless = True
        elif fourcc == "ANIM":
            is_animated = True
        elif fourcc == "ANMF" and p_end - p_start > 16:
            is_animated = True
            # ANMF payload begins with a 16-byte frame header followed by frame chunks.
            for sub_fourcc, _, _ in _walk_chunks(data, p_start + 16, p_end):
                if sub_fourcc == "VP8 ":
                    has_lossy = True
                elif sub_fourcc == "VP8L":
                    has_lossless = True

    return WebPInfo(
        is_webp=True,
        chunks=tuple(chunk_names),
        has_lossy_vp8=has_lossy,
        has_lossless_vp8l=has_lossless,
        is_animated=is_animated,
    )


def inspect_webp_file(path: Path) -> WebPInfo:
    """Inspect a WebP container by seeking across RIFF chunk headers without reading payloads."""
    with path.open("rb") as handle:
        header = handle.read(12)
        if len(header) < 12 or header[:4] != b"RIFF" or header[8:12] != b"WEBP":
            return WebPInfo(
                is_webp=False,
                chunks=(),
                has_lossy_vp8=False,
                has_lossless_vp8l=False,
                is_animated=False,
            )

        handle.seek(0, 2)
        file_size = handle.tell()
        riff_size = struct.unpack_from("<I", header, 4)[0]
        container_end = min(file_size, 8 + riff_size)

        chunk_names: list[str] = []
        has_lossy = False
        has_lossless = False
        is_animated = False

        offset = 12
        while offset + 8 <= container_end:
            handle.seek(offset)
            chunk_hdr = handle.read(8)
            if len(chunk_hdr) < 8:
                break
            fourcc = chunk_hdr[:4].decode("ascii", errors="replace")
            chunk_size = struct.unpack_from("<I", chunk_hdr, 4)[0]
            payload_start = offset + 8
            payload_end = min(payload_start + chunk_size, container_end)
            chunk_names.append(fourcc)

            if fourcc == "VP8 ":
                has_lossy = True
            elif fourcc == "VP8L":
                has_lossless = True
            elif fourcc == "ANIM":
                is_animated = True
            elif fourcc == "ANMF" and payload_end - payload_start > 16:
                is_animated = True
                sub_offset = payload_start + 16
                while sub_offset + 8 <= payload_end:
                    handle.seek(sub_offset)
                    sub_hdr = handle.read(8)
                    if len(sub_hdr) < 8:
                        break
                    sub_fourcc = sub_hdr[:4].decode("ascii", errors="replace")
                    sub_size = struct.unpack_from("<I", sub_hdr, 4)[0]
                    if sub_fourcc == "VP8 ":
                        has_lossy = True
                    elif sub_fourcc == "VP8L":
                        has_lossless = True
                    next_sub = sub_offset + 8 + sub_size + (sub_size & 1)
                    if next_sub <= sub_offset:
                        break
                    sub_offset = next_sub

            next_offset = payload_start + chunk_size + (chunk_size & 1)
            if next_offset <= offset:
                break
            offset = next_offset

    return WebPInfo(
        is_webp=True,
        chunks=tuple(chunk_names),
        has_lossy_vp8=has_lossy,
        has_lossless_vp8l=has_lossless,
        is_animated=is_animated,
    )
