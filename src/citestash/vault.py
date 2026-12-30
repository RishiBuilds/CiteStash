import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory

APPLICATION_ID = 0x43535453
SCHEMA_VERSION = 2


class VaultError(Exception):
    pass


def _connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=5)
    try:
        db.execute("PRAGMA trusted_schema = OFF")
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA recursive_triggers = ON")
    except sqlite3.Error:
        db.close()
        raise
    return db


def _upgrade_v1(db: sqlite3.Connection) -> None:
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("PRAGMA user_version").fetchone()[0] == 1:
            db.execute("""
                CREATE TABLE root_identities (
                    root_id INTEGER PRIMARY KEY REFERENCES roots(id),
                    device TEXT NOT NULL,
                    inode TEXT NOT NULL
                ) STRICT
            """)
            db.execute("PRAGMA user_version = 2")


def _initialize(path: Path) -> None:
    with TemporaryDirectory(dir=path.parent) as temporary:
        staged = Path(temporary) / path.name
        staged.touch(mode=0o600, exist_ok=False)
        with closing(_connect(staged)) as db:
            db.executescript(
                files("citestash").joinpath("schema.sql").read_text("utf-8")
            )
            _upgrade_v1(db)
        try:
            if os.name == "nt":
                staged.rename(path)
            else:
                path.hardlink_to(staged)
        except FileExistsError:
            pass


@contextmanager
def open_vault(directory: Path) -> Iterator[sqlite3.Connection]:
    if not directory.is_absolute() or ".." in directory.parts:
        raise VaultError("Expected an absolute vault directory without traversal")
    if os.name == "nt" and (
        directory.drive.startswith("\\")
        or any(os.path.isreserved(name) for name in directory.parts[1:])
    ):
        raise VaultError("Expected a local vault directory")
    if sqlite3.sqlite_version_info < (3, 44, 0):
        raise VaultError("SQLite 3.44 or newer is required for safe FTS5 triggers")
    for part in (directory, *directory.parents):
        if part.is_symlink() or part.is_junction():
            raise VaultError("Linked vault directories are unsupported")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / "vault.sqlite3"
    if not path.exists():
        _initialize(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise VaultError("Expected a regular, unlinked vault file")
    with closing(_connect(path)) as db:
        if db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
            raise VaultError("Unrecognized vault file")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 1:
            _upgrade_v1(db)
            version = db.execute("PRAGMA user_version").fetchone()[0]
        if version != SCHEMA_VERSION:
            raise VaultError(f"Unsupported vault schema version {version}")
        yield db
