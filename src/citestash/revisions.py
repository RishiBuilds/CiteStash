import json
import logging
import os
import sqlite3
import stat
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import BinaryIO
from uuid import uuid4

from .hashing import ExtractionFingerprint, hash_content

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Passage:
    body: str
    locator: dict[str, object]
    method: str
    confidence: float | None = None


@dataclass(frozen=True)
class Revision:
    version_id: str
    sequence: int
    outcome: str


class RevisionConflict(Exception):
    pass


def _check_file(source: BinaryIO, before: os.stat_result) -> None:
    after = os.fstat(source.fileno())
    if (
        not os.path.samestat(before, os.stat(source.name, follow_symlinks=False))
        or before.st_size != after.st_size
        or before.st_mtime_ns != after.st_mtime_ns
    ):
        raise RevisionConflict("Source changed during extraction")


def _prepare(passages: Iterable[Passage]) -> list[tuple]:
    return [
        (
            str(uuid4()),
            ordinal,
            passage.body,
            json.dumps(passage.locator, allow_nan=False),
            passage.method,
            passage.confidence,
        )
        for ordinal, passage in enumerate(passages)
    ]


def record_revision(
    db: sqlite3.Connection,
    source_id: int,
    source: BinaryIO,
    profile: ExtractionFingerprint,
    extract: Callable[[bytes], Iterable[Passage]],
    *,
    max_bytes: int,
    scan_id: int | None = None,
) -> Revision:
    if db.in_transaction:
        raise ValueError("Revision writes require an idle connection")
    if max_bytes < 0 or source.writable():
        raise ValueError("Expected a read-only source and a nonnegative size limit")
    current = db.execute(
        """
        SELECT r.canonical_path, s.relative_path, s.current_version_id,
               coalesce(v.sequence, 0), v.sha256, v.fingerprint
        FROM sources s JOIN roots r ON r.id = s.root_id
        LEFT JOIN versions v ON v.id = s.current_version_id
        WHERE s.id = ?
        """,
        (source_id,),
    ).fetchone()
    if current is None:
        raise ValueError("Unknown source")
    root, relative, previous, sequence, old_hash, old_profile = current
    path = Path(source.name)
    registered_root = Path(root)

    if (
        not path.is_absolute()
        or not registered_root.is_absolute()
        or Path(relative).anchor
        or ".." in path.parts
        or ".." in registered_root.parts
        or ".." in Path(relative).parts
        or any(
            p.is_symlink() or p.is_junction()
            for p in {path, *path.parents, registered_root, *registered_root.parents}
        )
        or path.resolve(strict=True) != registered_root.resolve(strict=True) / relative
    ):
        raise ValueError("File does not match the registered source")

    try:
        before = os.fstat(source.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise ValueError("Expected a regular file")
        _check_file(source, before)
        if before.st_size > max_bytes:
            raise ValueError("Source exceeds size limit")
        source.seek(0)
        data = source.read(before.st_size + 1)
        if len(data) != before.st_size:
            raise RevisionConflict("Source size changed during read")
        content = hash_content(BytesIO(data))
        if previous is None:
            outcome = "initial"
        elif old_hash != content.sha256:
            outcome = "changed"
        elif old_profile != profile.fingerprint:
            outcome = "re-extraction"
        else:
            outcome = "skipped"

        if outcome != "skipped":
            rows = _prepare(extract(data))
            _check_file(source, before)
            if hash_content(source) != content:
                raise RevisionConflict("Source bytes changed during extraction")
        _check_file(source, before)
    except Exception:
        with db:
            db.execute(
                """UPDATE sources SET state = 'failed', deleted_at = NULL
                   WHERE id = ? AND current_version_id IS ? AND state <> 'deleted'
                   AND (? IS NULL OR last_seen_scan_id IN
                       (SELECT id FROM scans WHERE id=? AND status='running'))""",
                (source_id, previous, scan_id, scan_id),
            )
        logger.warning("Revision preparation failed for source %d", source_id)
        raise

    with db:
        db.execute("BEGIN IMMEDIATE")
        _check_file(source, before)
        if (
            scan_id is not None
            and not db.execute(
                """SELECT 1 FROM sources s JOIN scans c ON s.last_seen_scan_id=c.id
               WHERE s.id=? AND c.id=? AND c.status='running'""",
                (source_id, scan_id),
            ).fetchone()
        ):
            raise RevisionConflict("Scan superseded")
        if db.execute(
            "SELECT current_version_id FROM sources WHERE id = ?", (source_id,)
        ).fetchone() != (previous,):
            raise RevisionConflict("Another writer advanced this source")

        version_id = previous
        if outcome != "skipped":
            version_id = str(uuid4())
            sequence += 1
            db.execute(
                """INSERT INTO versions
                   (id, source_id, sequence, sha256, byte_count, fingerprint, manifest, reason)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    version_id,
                    source_id,
                    sequence,
                    content.sha256,
                    content.byte_count,
                    profile.fingerprint,
                    profile.manifest,
                    outcome,
                ),
            )
            db.executemany(
                """INSERT INTO passages
                   (version_id, id, ordinal, body, locator, method, confidence)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                ((version_id, *row) for row in rows),
            )
        db.execute(
            """UPDATE sources SET current_version_id = ?, state = 'present',
               deleted_at = NULL WHERE id = ?""",
            (version_id, source_id),
        )
        _check_file(source, before)
    return Revision(version_id, sequence, outcome)
