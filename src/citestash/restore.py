import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from .backup import _check_snapshot
from .snapshot import check_structure, validated_snapshot
from .vault import VaultError, _connect, open_vault


def _local(path: Path) -> Path:
    path = path.expanduser().absolute()
    if (
        not path.name
        or ".." in path.parts
        or str(path).startswith(("\\\\", "//"))
        or (os.name == "nt" and any(os.path.isreserved(p) for p in path.parts[1:]))
        or any(p.is_symlink() or p.is_junction() for p in (path, *path.parents))
    ):
        raise VaultError("Expected a local path without links or traversal")
    return path.parent.resolve(strict=True) / path.name


def _destination(vault: Path, overwrite: bool):
    if any((p / "vault.sqlite3").exists(follow_symlinks=False) for p in vault.parents):
        raise VaultError("Cannot restore inside another vault")
    if not vault.exists():
        return None
    if not vault.is_dir():
        raise VaultError("Expected a vault directory")
    path = vault / "vault.sqlite3"
    if not any(vault.iterdir()):
        return None
    if not overwrite:
        raise VaultError("Destination exists. Use --overwrite to replace a vault")
    if any(p.name.casefold().startswith("vault.sqlite3-") for p in vault.iterdir()):
        raise VaultError(
            "Close the destination vault and resolve any SQLite sidecars first"
        )
    with open_vault(vault, read_only=True) as old:
        check_structure(old)
        if old.execute("PRAGMA journal_mode").fetchone() != ("delete",):
            raise VaultError("Destination must use standalone journal mode")
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _rebuild(source: sqlite3.Connection, stage: Path):
    with open_vault(stage) as db, db:
        db.execute("BEGIN")
        db.execute("PRAGMA defer_foreign_keys=ON")
        for table in (
            "roots",
            "scans",
            "sources",
            "versions",
            "passages",
            "import_errors",
        ):
            with closing(
                source.execute(f"SELECT * FROM {table} ORDER BY rowid")
            ) as rows:
                parameters = ",".join("?" for _ in rows.description)
                db.executemany(f"INSERT INTO {table} VALUES ({parameters})", rows)
    path = stage / "vault.sqlite3"
    _check_snapshot(path)
    return path


def _install(staged: Path, vault: Path, replace: bool):
    path = vault / "vault.sqlite3"
    if os.name == "nt":
        if replace:
            os.replace(staged, path)
        else:
            staged.rename(path)
        return
    info = vault.lstat()
    directory = os.open(vault, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if not os.path.samestat(info, os.fstat(directory)) or _local(vault) != vault:
            raise VaultError("Destination directory changed")
        if replace:
            os.replace(staged, path.name, dst_dir_fd=directory)
        else:
            os.link(staged, path.name, dst_dir_fd=directory, follow_symlinks=False)
    finally:
        os.close(directory)


def _publish(staged: Path, vault: Path, existing):
    path = vault / "vault.sqlite3"
    if existing is not None:
        with closing(_connect(path)) as db:
            db.execute("PRAGMA busy_timeout=0")
            db.execute("BEGIN EXCLUSIVE")
            db.rollback()
        if _local(vault) != vault or _destination(vault, True) != existing:
            raise VaultError("Destination changed during restore")
        _install(staged, vault, True)
        return
    created = not vault.exists()
    if created:
        vault.mkdir(mode=0o700)
    try:
        if _local(vault) != vault or any(vault.iterdir()):
            raise VaultError("Destination changed during restore")
        _install(staged, vault, False)
    except BaseException:
        if created and not vault.is_symlink() and not any(vault.iterdir()):
            vault.rmdir()
        raise


def restore_vault(
    backup: Path, vault: Path | None = None, *, overwrite: bool = False
) -> Path:
    backup = _local(backup)
    vault = _local(vault if vault is not None else backup.with_suffix(".restored"))
    parent = vault.parent.stat()
    existing = _destination(vault, overwrite)
    with (
        validated_snapshot(backup, vault) as source,
        TemporaryDirectory(dir=vault.parent) as private,
    ):
        staged = _rebuild(source, Path(private))
        if (
            _local(vault) != vault
            or not os.path.samestat(parent, vault.parent.stat())
            or _destination(vault, existing is not None) != existing
        ):
            raise VaultError("Destination changed during restore")
        _publish(staged, vault, existing)
    return vault
