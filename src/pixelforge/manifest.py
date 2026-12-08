"""Local SQLite manifest for hash-based deduplication and idempotent state."""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS jobs (
    relative_path TEXT PRIMARY KEY,
    source_sha256 TEXT NOT NULL,
    status TEXT NOT NULL,
    output_path TEXT,
    encoding_mode TEXT,
    source_size INTEGER NOT NULL,
    output_size INTEGER,
    error_message TEXT,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_jobs_sha256_status
    ON jobs (source_sha256, status);
"""


@dataclass(frozen=True, slots=True)
class ManifestRecord:
    """Persisted record of a processed or in-flight source image."""

    relative_path: str
    source_sha256: str
    status: str
    output_path: str | None
    encoding_mode: str | None
    source_size: int
    output_size: int | None
    error_message: str | None
    updated_at: str


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_to_record(row: sqlite3.Row) -> ManifestRecord:
    return ManifestRecord(
        relative_path=row["relative_path"],
        source_sha256=row["source_sha256"],
        status=row["status"],
        output_path=row["output_path"],
        encoding_mode=row["encoding_mode"],
        source_size=row["source_size"],
        output_size=row["output_size"],
        error_message=row["error_message"],
        updated_at=row["updated_at"],
    )


class ProcessingManifest:
    """Local ACID manifest tracking processed files and content hashes."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._lock = threading.RLock()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.executescript(SCHEMA_SQL)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(self.db_path, timeout=30.0)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def get_by_relative_path(self, relative_path: Path | str) -> ManifestRecord | None:
        """Fetch manifest record for ``relative_path`` if present."""
        key = Path(relative_path).as_posix()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE relative_path = ?",
                (key,),
            ).fetchone()
        return _row_to_record(row) if row is not None else None

    def find_completed_by_hash(self, source_sha256: str) -> ManifestRecord | None:
        """Return a completed record with ``source_sha256`` whose output file still exists."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM jobs
                WHERE source_sha256 = ? AND status = 'completed' AND output_path IS NOT NULL
                ORDER BY updated_at DESC
                """,
                (source_sha256,),
            ).fetchall()
        for row in rows:
            record = _row_to_record(row)
            if record.output_path and Path(record.output_path).is_file():
                return record
        return None

    def is_exact_completed(self, relative_path: Path | str, source_sha256: str) -> ManifestRecord | None:
        """Return record if ``relative_path`` with ``source_sha256`` is already completed on disk."""
        record = self.get_by_relative_path(relative_path)
        if (
            record is not None
            and record.status == "completed"
            and record.source_sha256 == source_sha256
            and record.output_path is not None
            and Path(record.output_path).is_file()
        ):
            return record
        return None

    def mark_in_progress(
        self,
        relative_path: Path | str,
        source_sha256: str,
        source_size: int,
    ) -> None:
        """Record a job as actively running in ``processing/``."""
        key = Path(relative_path).as_posix()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO jobs (
                    relative_path, source_sha256, status, output_path,
                    encoding_mode, source_size, output_size, error_message, updated_at
                )
                VALUES (?, ?, 'in_progress', NULL, NULL, ?, NULL, NULL, ?)
                ON CONFLICT(relative_path) DO UPDATE SET
                    source_sha256 = excluded.source_sha256,
                    status = 'in_progress',
                    error_message = NULL,
                    source_size = excluded.source_size,
                    updated_at = excluded.updated_at
                """,
                (key, source_sha256, source_size, _utc_now()),
            )

    def mark_completed(
        self,
        relative_path: Path | str,
        source_sha256: str,
        output_path: Path,
        encoding_mode: str,
        source_size: int,
        output_size: int,
    ) -> None:
        """Record successful output generation for ``relative_path``."""
        key = Path(relative_path).as_posix()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO jobs (
                    relative_path, source_sha256, status, output_path,
                    encoding_mode, source_size, output_size, error_message, updated_at
                )
                VALUES (?, ?, 'completed', ?, ?, ?, ?, NULL, ?)
                ON CONFLICT(relative_path) DO UPDATE SET
                    source_sha256 = excluded.source_sha256,
                    status = 'completed',
                    output_path = excluded.output_path,
                    encoding_mode = excluded.encoding_mode,
                    source_size = excluded.source_size,
                    output_size = excluded.output_size,
                    error_message = NULL,
                    updated_at = excluded.updated_at
                """,
                (
                    key,
                    source_sha256,
                    str(output_path),
                    encoding_mode,
                    source_size,
                    output_size,
                    _utc_now(),
                ),
            )

    def mark_failed(
        self,
        relative_path: Path | str,
        source_sha256: str,
        source_size: int,
        error_message: str,
    ) -> None:
        """Record a processing failure without altering incoming source files."""
        key = Path(relative_path).as_posix()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO jobs (
                    relative_path, source_sha256, status, output_path,
                    encoding_mode, source_size, output_size, error_message, updated_at
                )
                VALUES (?, ?, 'failed', NULL, NULL, ?, NULL, ?, ?)
                ON CONFLICT(relative_path) DO UPDATE SET
                    source_sha256 = excluded.source_sha256,
                    status = 'failed',
                    error_message = excluded.error_message,
                    source_size = excluded.source_size,
                    updated_at = excluded.updated_at
                """,
                (key, source_sha256, source_size, error_message, _utc_now()),
            )

    def list_in_progress(self) -> list[ManifestRecord]:
        """Return any jobs left in ``in_progress`` state (e.g. after a crash)."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs WHERE status = 'in_progress' ORDER BY updated_at ASC"
            ).fetchall()
        return [_row_to_record(row) for row in rows]

    def reset_in_progress_to_interrupted(self) -> int:
        """Mark stale ``in_progress`` records as ``interrupted`` during startup recovery."""
        with self._connect() as conn:
            cursor = conn.execute(
                """
                UPDATE jobs
                SET status = 'interrupted', updated_at = ?
                WHERE status = 'in_progress'
                """,
                (_utc_now(),),
            )
        return cursor.rowcount
