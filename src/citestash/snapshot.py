import hashlib
import json
import os
import re
import sqlite3
import stat
from contextlib import closing, contextmanager
from pathlib import Path, PurePosixPath, PureWindowsPath
from tempfile import TemporaryDirectory
from uuid import UUID

from .backup import FORMAT_VERSION
from .search import _label
from .vault import APPLICATION_ID, SCHEMA_VERSION, VaultError, create_schema

MAX_BYTES = 16 * 1024**3
MAX_HEADER = 4096


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise VaultError("Duplicate manifest field")
    return result


def _manifest(line: bytes) -> str:
    if not line.endswith(b"\n") or len(line) > MAX_HEADER:
        raise VaultError("Invalid backup manifest length")
    try:
        fields = json.loads(line.decode("utf-8"), object_pairs_hook=_unique)
    except (ValueError, RecursionError) as exc:
        raise VaultError("Invalid backup manifest") from exc
    if not isinstance(fields, dict) or fields.keys() != {
        "format_version",
        "schema_version",
        "sha256",
    }:
        raise VaultError("Unexpected backup manifest fields")
    for key, expected in (
        ("format_version", FORMAT_VERSION),
        ("schema_version", SCHEMA_VERSION),
    ):
        if type(fields[key]) is not int or fields[key] != expected:
            raise VaultError(f"Unsupported backup {key}")
    digest = fields["sha256"]
    if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
        raise VaultError("Invalid backup checksum")
    return digest


def _unpack(backup: Path, path: Path):
    info = backup.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES + MAX_HEADER:
        raise VaultError("Expected a regular backup file within the size limit")
    with backup.open("rb") as source:
        if not os.path.samestat(info, os.fstat(source.fileno())):
            raise VaultError("Backup file changed")
        checksum = _manifest(source.readline(MAX_HEADER + 1))
        size = info.st_size - source.tell()
        header = source.read(100)
        if (
            len(header) != 100
            or not 512 <= size <= MAX_BYTES
            or header[:16] != b"SQLite format 3\0"
        ):
            raise VaultError("Invalid SQLite snapshot or size")
        page = int.from_bytes(header[16:18], "big")
        page = 65536 if page == 1 else page
        if (
            not 512 <= page <= 65536
            or page & (page - 1)
            or header[18:20] != b"\x01\x01"
            or header[24:28] != header[92:96]
            or page * int.from_bytes(header[28:32], "big") != size
        ):
            raise VaultError("Invalid snapshot size or page header")
        with path.open("xb") as dest:
            dest.write(header)
            remaining = size - len(header)
            while remaining:
                chunk = source.read(min(remaining, 1024**2))
                if not chunk:
                    raise VaultError("Truncated backup")
                dest.write(chunk)
                remaining -= len(chunk)
            if source.read(1):
                raise VaultError("Backup grew during restore")
    with path.open("rb") as saved:
        if hashlib.file_digest(saved, "sha256").hexdigest() != checksum:
            raise VaultError("Backup checksum mismatch")


def _schema(db):
    return db.execute("""SELECT type, name, tbl_name, sql FROM sqlite_schema
                         ORDER BY type, name""")


def check_structure(db):
    with (
        closing(sqlite3.connect(":memory:")) as reference,
        closing(_schema(db)) as actual,
    ):
        create_schema(reference)
        with closing(_schema(reference)) as expected:
            for row in expected:
                if actual.fetchone() != row:
                    raise VaultError(
                        "Database structure differs from the supported schema"
                    )
        if actual.fetchone() is not None:
            raise VaultError("Unexpected objects in database")


def _validate(db):
    db.setconfig(sqlite3.SQLITE_DBCONFIG_TRUSTED_SCHEMA, False)
    db.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
    db.setconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_TRIGGER, False)
    if hasattr(sqlite3, "SQLITE_DBCONFIG_ENABLE_LOAD_EXTENSION"):
        db.setconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_LOAD_EXTENSION, False)
    db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
    db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 128 * 1024**2)
    db.execute("PRAGMA mmap_size=0")
    db.execute("PRAGMA cell_size_check=ON")
    if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
        raise VaultError("Database integrity check failed")
    if (
        db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID
        or db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION
    ):
        raise VaultError("Wrong database application or schema version")
    check_structure(db)
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise VaultError("Foreign key check failed")
    db.execute("INSERT INTO passage_fts(passage_fts,rank) VALUES('integrity-check',1)")
    db.rollback()
    db.execute("PRAGMA query_only=ON")


def _child(name: str):
    if (
        not name
        or "\0" in name
        or ":" in name
        or "\\" in name
        or any(
            part in ("", ".", "..") or (os.name == "nt" and os.path.isreserved(part))
            for part in name.split("/")
        )
    ):
        raise VaultError("Unsafe relative path in backup")


def _metadata(db, vault: Path):
    for (name,) in db.execute("SELECT canonical_path FROM roots"):
        root = (
            PureWindowsPath(name)
            if PureWindowsPath(name).drive
            else PurePosixPath(name)
        )
        if (
            not root.is_absolute()
            or ".." in root.parts
            or "\0" in name
            or root.drive.startswith("\\")
            or any(":" in part or "\\" in part for part in root.parts[1:])
            or name.startswith("//")
            or str(root) != name
            or not root.name
        ):
            raise VaultError("Unsafe source root in backup")
        local = Path(name)
        if local.is_absolute() and (
            vault.is_relative_to(local) or local.is_relative_to(vault)
        ):
            raise VaultError("Restore destination overlaps an imported folder")
    for name, key in db.execute("SELECT relative_path,path_key FROM sources"):
        _child(name)
        if key not in (
            name,
            str(PureWindowsPath(name)).lower(),
            os.path.normcase(name),
        ):
            raise VaultError("Invalid source path key")
    for (name,) in db.execute("SELECT relative_path FROM import_errors"):
        if name not in ("", "."):
            _child(name)
    if db.execute("""
        SELECT 1 FROM sources s WHERE s.current_version_id IS NOT (
            SELECT id FROM versions WHERE source_id=s.id ORDER BY sequence DESC LIMIT 1
        ) LIMIT 1
    """).fetchone():
        raise VaultError("Invalid current version")
    try:
        for (key,) in db.execute(
            "SELECT id FROM versions UNION ALL SELECT id FROM passages"
        ):
            if str(UUID(key)) != key:
                raise ValueError
        for (raw,) in db.execute("SELECT locator FROM passages"):
            _label(json.loads(raw)).encode("utf-8")
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError) as exc:
        raise VaultError("Invalid citation ID or locator") from exc


@contextmanager
def validated_snapshot(backup: Path, vault: Path):
    with TemporaryDirectory() as private:
        path = Path(private) / "snapshot.sqlite3"
        _unpack(backup, path)
        with closing(sqlite3.connect(path)) as db:
            _validate(db)
            _metadata(db, vault)
            yield db
