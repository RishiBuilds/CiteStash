import hashlib
import json
import os
import shutil
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO

from .output import stage_output
from .vault import APPLICATION_ID, SCHEMA_VERSION, VaultError, _connect, open_vault

FORMAT_VERSION = 1


def _check_snapshot(path: Path) -> None:
    with closing(_connect(path)) as db:
        if (
            db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID
            or db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION
        ):
            raise VaultError("Unexpected snapshot application or schema version")
        if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise VaultError("Snapshot failed SQLite integrity check")
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise VaultError("Snapshot failed foreign key check")
        db.execute(
            "INSERT INTO passage_fts(passage_fts, rank) VALUES ('integrity-check', 1)"
        )
        db.rollback()


def _verify(stream: BinaryIO, header: bytes, checksum: str) -> None:
    stream.flush()
    os.fsync(stream.fileno())
    stream.seek(0)
    if stream.read(len(header)) != header:
        raise VaultError("Backup manifest verification failed")
    digest = hashlib.sha256()
    while chunk := stream.read(1024 * 1024):
        digest.update(chunk)
    if digest.hexdigest() != checksum:
        raise VaultError("Backup checksum verification failed")


def _write(snapshot: Path, stream: BinaryIO) -> None:
    with snapshot.open("rb") as source:
        checksum = hashlib.file_digest(source, "sha256").hexdigest()
        manifest = {
            "format_version": FORMAT_VERSION,
            "schema_version": SCHEMA_VERSION,
            "sha256": checksum,
        }
        header = (json.dumps(manifest, sort_keys=True) + "\n").encode("ascii")
        stream.write(header)
        source.seek(0)
        shutil.copyfileobj(source, stream, length=1024 * 1024)
    _verify(stream, header, checksum)


def backup_vault(vault: Path, output: Path, *, overwrite: bool = False) -> None:
    with open_vault(vault, read_only=True) as db:
        db.execute("BEGIN")
        with (
            stage_output(db, vault, output, overwrite, binary=True) as (stream, parent),
            TemporaryDirectory(dir=parent) as private,
        ):
            snapshot = Path(private) / "snapshot.sqlite3"
            snapshot.touch(mode=0o600, exist_ok=False)
            with closing(_connect(snapshot)) as target:
                db.backup(target, pages=256)
                db.rollback()
                if target.execute("PRAGMA journal_mode=DELETE").fetchone() != (
                    "delete",
                ):
                    raise VaultError("Could not create a standalone snapshot")
            _check_snapshot(snapshot)
            _write(snapshot, stream)
