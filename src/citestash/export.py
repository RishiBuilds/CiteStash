import json
import os
import sqlite3
import stat
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import TextIO
from uuid import uuid4

from .search import _FIELDS, _result
from .vault import open_vault

FORMAT_VERSION = 1

_ROWS = f"""
    SELECT {_FIELDS}, r.id AS root_id, p.ordinal, p.body AS text
    FROM roots r
    CROSS JOIN sources s ON s.root_id=r.id
    CROSS JOIN versions v ON v.source_id=s.id
    CROSS JOIN passages p ON p.version_id=v.id
    WHERE :history OR (s.state='present' AND s.current_version_id=v.id)
    ORDER BY r.canonical_path, s.path_key, v.sequence, p.ordinal
"""


def _write(db: sqlite3.Connection, out: TextIO, fmt: str, history: bool) -> int:
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    count = 0
    if fmt == "json":
        out.write('{"format_version":' + str(FORMAT_VERSION) + ',"passages":[')
    for row in cursor.execute(_ROWS, {"history": history}):
        try:
            record = _result(row)
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise ValueError("Invalid stored passage metadata") from exc
        record["format_version"] = FORMAT_VERSION
        record["source_path"] = record.pop("source")
        record["status"] = record.pop("state")
        if fmt == "json" and count:
            out.write(",")
        json.dump(
            record, out, allow_nan=False, ensure_ascii=False, separators=(",", ":")
        )
        if fmt == "jsonl":
            out.write("\n")
        count += 1
    if fmt == "json":
        out.write("]}\n")
    return count


def _destination(db, vault, output, overwrite):
    path = output.expanduser().absolute()
    if (
        not path.name
        or ".." in path.parts
        or str(path).startswith(("\\\\", "//"))
        or (os.name == "nt" and any(os.path.isreserved(p) for p in path.parts[1:]))
    ):
        raise ValueError("Expected a local output file without traversal")
    parent = path.parent
    if any(p.is_symlink() or p.is_junction() for p in (parent, *parent.parents)):
        raise ValueError("Linked output directories are unsupported")
    parent = parent.resolve(strict=True)
    if not parent.is_dir():
        raise ValueError("Output parent must be a directory")
    path = parent / path.name
    original = parent.stat()
    ancestors = {(str(original.st_dev), str(original.st_ino))}
    for folder in parent.parents:
        info = folder.stat()
        ancestors.add((str(info.st_dev), str(info.st_ino)))
    vault_info = vault.stat()
    if (
        parent.is_relative_to(vault)
        or (str(vault_info.st_dev), str(vault_info.st_ino)) in ancestors
        or path.name.casefold() == "vault.sqlite3"
        or path.name.casefold().startswith("vault.sqlite3-")
    ):
        raise ValueError("Cannot export into or over a vault")
    for root, device, inode in db.execute("""
        SELECT r.canonical_path,i.device,i.inode FROM roots r
        LEFT JOIN root_identities i ON i.root_id=r.id
    """):
        if parent.is_relative_to(Path(root)) or (device, inode) in ancestors:
            raise ValueError("Cannot export into an imported source folder")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return path, original
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or path.is_junction():
        raise ValueError("Expected an unlinked regular output file")
    if not overwrite:
        raise FileExistsError("Output exists. Use --overwrite to replace it.")
    return path, original


@contextmanager
def _stage(db, vault, output, overwrite):
    target, original = _destination(db, vault, output, overwrite)
    parent = target.parent
    stage = parent / f".citestash-{uuid4().hex}.tmp"
    directory = None
    identity = None
    try:
        if os.name != "nt":
            directory = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            if not os.path.samestat(original, os.fstat(directory)):
                raise OSError("Output directory changed")
            stage = Path(stage.name)
        fd = os.open(
            stage,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
            0o600,
            dir_fd=directory,
        )
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            identity = os.fstat(fd)
            if not os.path.samestat(original, parent.stat()):
                raise OSError("Output directory changed")
            yield stream
            stream.flush()
            os.fsync(fd)
        checked, info = _destination(db, vault, output, overwrite)
        if checked != target or not os.path.samestat(original, info):
            raise OSError("Output directory changed")
        current = os.stat(stage, dir_fd=directory, follow_symlinks=False)
        if current.st_nlink != 1 or not os.path.samestat(identity, current):
            raise OSError("Staged output changed")
        if overwrite:
            os.replace(
                stage,
                target if directory is None else target.name,
                src_dir_fd=directory,
                dst_dir_fd=directory,
            )
            identity = None
        elif directory is None:
            os.rename(stage, target)
            identity = None
        else:
            os.link(
                stage,
                target.name,
                src_dir_fd=directory,
                dst_dir_fd=directory,
                follow_symlinks=False,
            )
    finally:
        try:
            if identity is not None:
                with suppress(FileNotFoundError):
                    current = os.stat(stage, dir_fd=directory, follow_symlinks=False)
                    if os.path.samestat(identity, current):
                        os.unlink(stage, dir_fd=directory)
        finally:
            if directory is not None:
                os.close(directory)


def export_vault(
    vault: Path,
    output: Path,
    *,
    fmt: str | None = None,
    history: bool = False,
    overwrite: bool = False,
) -> int:
    if fmt is None:
        fmt = "jsonl" if output.suffix.lower() == ".jsonl" else "json"
    if fmt not in ("json", "jsonl"):
        raise ValueError("Expected json or jsonl")
    with open_vault(vault, read_only=True) as db:
        db.execute("BEGIN")
        with _stage(db, vault, output, overwrite) as stream:
            return _write(db, stream, fmt, history)
