import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory

APPLICATION_ID = 0x43535453
SCHEMA_VERSION = 3


class VaultError(Exception):
    pass


def _connect(path: Path, *, read_only: bool = False) -> sqlite3.Connection:
    mode = "ro" if read_only else "rw"
    db = sqlite3.connect(path.as_uri() + f"?mode={mode}", uri=True, timeout=5)
    try:
        if read_only:
            db.execute("PRAGMA query_only = ON")
        db.execute("PRAGMA trusted_schema = OFF")
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA recursive_triggers = ON")
    except sqlite3.Error:
        db.close()
        raise
    return db


def _index_json_paths(db: sqlite3.Connection) -> None:
    db.execute("""
        CREATE VIEW passage_index_content AS
        SELECT row_id, body,
               CASE WHEN method = 'json' AND json_extract(locator, '$.type') = 'jsonpath'
                    THEN json_extract(locator, '$.path') ELSE '' END AS key_path
        FROM passages
    """)
    db.execute("DROP TRIGGER index_passage")
    db.execute("DROP TABLE passage_fts")
    db.execute("""
        CREATE VIRTUAL TABLE passage_fts USING fts5(
            body, key_path, content='passage_index_content', content_rowid='row_id'
        )
    """)
    db.execute("""
        CREATE TRIGGER index_passage AFTER INSERT ON passages BEGIN
            INSERT INTO passage_fts(rowid, body, key_path)
            SELECT row_id, body, key_path FROM passage_index_content
            WHERE row_id = new.row_id;
        END
    """)
    db.execute("INSERT INTO passage_fts(passage_fts) VALUES ('rebuild')")


def _upgrade(db: sqlite3.Connection) -> None:
    with db:
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 1:
            db.execute("""
                CREATE TABLE root_identities (
                    root_id INTEGER PRIMARY KEY REFERENCES roots(id),
                    device TEXT NOT NULL,
                    inode TEXT NOT NULL
                ) STRICT
            """)
            version = 2
        if version == 2:
            _index_json_paths(db)
            db.execute("PRAGMA user_version = 3")


def create_schema(db: sqlite3.Connection) -> None:
    db.executescript(files("citestash").joinpath("schema.sql").read_text("utf-8"))
    _upgrade(db)


def _initialize(path: Path) -> None:
    with TemporaryDirectory(dir=path.parent) as temporary:
        staged = Path(temporary) / path.name
        staged.touch(mode=0o600, exist_ok=False)
        with closing(_connect(staged)) as db:
            create_schema(db)
        try:
            if os.name == "nt":
                staged.rename(path)
            else:
                path.hardlink_to(staged)
        except FileExistsError:
            pass


@contextmanager
def open_vault(
    directory: Path, *, read_only: bool = False
) -> Iterator[sqlite3.Connection]:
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
    path = directory / "vault.sqlite3"
    if read_only:
        if not path.is_file():
            raise VaultError("Vault not found. Import a folder first.")
    else:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not path.exists():
            _initialize(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise VaultError("Expected a regular, unlinked vault file")
    with closing(_connect(path, read_only=read_only)) as db:
        if db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
            raise VaultError("Unrecognized vault file")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version in (1, 2) and not read_only:
            _upgrade(db)
            version = db.execute("PRAGMA user_version").fetchone()[0]
        if version != SCHEMA_VERSION:
            raise VaultError(f"Unsupported vault schema version {version}")
        yield db
