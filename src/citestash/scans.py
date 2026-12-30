import json
import os
import sqlite3
import stat
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import asdict, dataclass
from functools import partial
from pathlib import Path

from .hashing import ExtractionFingerprint
from .revisions import Passage, record_revision


@dataclass(frozen=True)
class ExtractionNotice:
    message: str


@dataclass(frozen=True)
class Extractor:
    profile: ExtractionFingerprint
    extract: Callable[[bytes], Iterable[Passage | ExtractionNotice]]

    def passages(self, data: bytes, *, notices: list[str]) -> Iterator[Passage]:
        for item in self.extract(data):
            if isinstance(item, ExtractionNotice):
                notices.append(item.message)
            else:
                yield item


@dataclass
class FileCounts:
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    skipped: int = 0
    failed: int = 0
    deleted: int = 0


@dataclass(frozen=True)
class ScanResult:
    scan_id: int
    complete: bool
    seen: int
    errors: int
    counts: FileCounts

    @property
    def deleted(self) -> int:
        return self.counts.deleted


def _identity(root: Path) -> tuple[str, str]:
    info = root.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or not info.st_ino
        or any(p.is_symlink() or p.is_junction() for p in (root, *root.parents))
        or root.resolve(strict=True) != root
    ):
        raise OSError("Unverified root")
    return str(info.st_dev), str(info.st_ino)


def _files(root: Path) -> Iterator[tuple[Path, str | None]]:
    device = root.stat().st_dev
    pending = [root]
    while pending:
        directory = pending.pop()
        before = directory.lstat()
        if (
            not stat.S_ISDIR(before.st_mode)
            or directory.is_junction()
            or before.st_dev != device
            or directory.resolve(strict=True) != directory
        ):
            raise OSError("Directory changed during scan")
        if (directory / "vault.sqlite3").exists(follow_symlinks=False):
            yield directory, "CiteStash vault directory"
            continue
        with os.scandir(directory) as entries:
            for entry in entries:
                path = Path(entry.path)
                mode = path.lstat().st_mode
                if stat.S_ISLNK(mode) or path.is_junction():
                    yield path, "symbolic link or junction"
                elif stat.S_ISDIR(mode):
                    if path.is_mount():
                        yield path, "nested mount"
                    else:
                        pending.append(path)
                elif stat.S_ISREG(mode):
                    yield path, None
                else:
                    yield path, "not a regular file"
        after = directory.lstat()
        if (
            not os.path.samestat(before, after)
            or before.st_mtime_ns != after.st_mtime_ns
        ):
            raise OSError("Directory changed during scan")


def _start(db: sqlite3.Connection, root: Path) -> tuple[int, int, tuple | None]:
    vault = Path(db.execute("PRAGMA database_list").fetchone()[2]).resolve().parent
    if root.is_relative_to(vault) or vault.is_relative_to(root):
        raise ValueError("Root overlaps the vault")
    with db:
        db.execute("BEGIN IMMEDIATE")
        root_id = None
        for key, name in db.execute("SELECT id, canonical_path FROM roots"):
            other = Path(name)
            if root == other:
                root_id = key
            elif root.is_relative_to(other) or other.is_relative_to(root):
                raise ValueError("Overlapping source roots")
        if root_id is None:
            root_id = db.execute(
                "INSERT INTO roots(canonical_path, alias) VALUES (?, ?)",
                (str(root), root.name),
            ).lastrowid
        bound = db.execute(
            "SELECT device, inode FROM root_identities WHERE root_id=?", (root_id,)
        ).fetchone()

        db.execute(
            """UPDATE scans SET status='incomplete', ended_at=CURRENT_TIMESTAMP
               WHERE root_id=? AND status='running'""",
            (root_id,),
        )
        scan_id = db.execute(
            "INSERT INTO scans(root_id) VALUES (?)", (root_id,)
        ).lastrowid
    return root_id, scan_id, bound


def _bind_root(
    db: sqlite3.Connection, root_id: int, scan_id: int, identity: tuple[str, str]
) -> bool:

    if db.execute(
        """SELECT 1 FROM sources WHERE root_id=? AND state<>'deleted'
           AND last_seen_scan_id IS NOT ? LIMIT 1""",
        (root_id, scan_id),
    ).fetchone():
        return False
    db.execute("INSERT INTO root_identities VALUES (?,?,?)", (root_id, *identity))
    return True


def _require_running(db: sqlite3.Connection, scan_id: int) -> None:
    if not db.execute(
        "SELECT 1 FROM scans WHERE id=? AND status='running'", (scan_id,)
    ).fetchone():
        raise OSError("Superseded scan")


def _observe(
    db: sqlite3.Connection, root_id: int, scan_id: int, relative: str, supported: bool
) -> int | None:
    key = os.path.normcase(relative)
    with db:
        db.execute("BEGIN IMMEDIATE")
        _require_running(db, scan_id)
        row = db.execute(
            "SELECT id, last_seen_scan_id FROM sources WHERE root_id=? AND path_key=?",
            (root_id, key),
        ).fetchone()
        if row is None:
            if not supported:
                return None
            return db.execute(
                """INSERT INTO sources(root_id,relative_path,path_key,last_seen_scan_id)
                   VALUES (?,?,?,?)""",
                (root_id, relative, key, scan_id),
            ).lastrowid
        source_id, last_seen = row
        if last_seen == scan_id:
            raise OSError("Ambiguous source paths")
        db.execute(
            """UPDATE sources SET last_seen_scan_id=?, relative_path=?,
               state=CASE WHEN state='deleted' THEN 'pending' ELSE state END,
               deleted_at=NULL WHERE id=?""",
            (scan_id, relative, source_id),
        )
        return source_id


def _error(
    db: sqlite3.Connection, scan_id: int, relative: str, stage: str, exc: Exception
):
    with db:
        db.execute(
            """INSERT INTO import_errors(scan_id,relative_path,stage,code,diagnostic)
               VALUES (?,?,?,?,?)""",
            (
                scan_id,
                relative,
                stage,
                type(exc).__name__,
                "Scan could not verify source",
            ),
        )


def _confirm_missing(db: sqlite3.Connection, root: Path, root_id: int, scan_id: int):

    for (relative,) in db.execute(
        """SELECT relative_path FROM sources WHERE root_id=? AND state<>'deleted'
           AND last_seen_scan_id IS NOT ?""",
        (root_id, scan_id),
    ):
        child = Path(relative)
        if child.anchor or ".." in child.parts:
            raise OSError("Invalid stored source path")
        path = root
        for part in child.parts:
            path /= part
            try:
                info = path.lstat()
            except FileNotFoundError:
                break
            if stat.S_ISLNK(info.st_mode) or path.is_junction() or path.is_mount():
                raise OSError("Cannot verify absence through a link or mount")
        else:
            raise OSError("Unobserved path still exists")


def scan_root(
    db: sqlite3.Connection,
    root: Path,
    extractors: Mapping[str, Extractor | Callable[[], Extractor]],
    *,
    max_bytes: int,
    report: Callable[[str, str, str | Exception], None] | None = None,
    progress: FileCounts | None = None,
) -> ScanResult:
    """Use lowercase suffixes including the dot. Interruptions propagate after cleanup."""
    if db.in_transaction or max_bytes < 0:
        raise ValueError("Expected an idle connection and a nonnegative size limit")
    if not root.is_absolute() or ".." in root.parts or root.drive.startswith("\\"):
        raise ValueError("Expected an absolute local source directory")
    if any(p.is_symlink() or p.is_junction() for p in (root, *root.parents)):
        raise ValueError("Linked source roots are unsupported")
    root = root.resolve()
    root_id, scan_id, bound = _start(db, root)
    seen = errors = 0
    counts = progress if progress is not None else FileCounts()
    complete = False
    try:
        identity = _identity(root)
        if bound is not None and identity != bound:
            raise OSError("Root identity changed")
        if bound is None:
            with db:
                db.execute("BEGIN IMMEDIATE")
                _require_running(db, scan_id)
                if _bind_root(db, root_id, scan_id, identity):
                    bound = identity
        for path, skip_reason in _files(root):
            relative = path.relative_to(root).as_posix()
            if skip_reason:
                counts.skipped += 1
                if report:
                    report("skipped", relative, skip_reason)
                continue
            parser = extractors.get(path.suffix.lower())
            source_id = _observe(db, root_id, scan_id, relative, parser is not None)
            if parser is None:
                counts.skipped += 1
                if report:
                    report("skipped", relative, "unsupported extension")
                continue
            seen += 1
            notices = []
            try:
                if callable(parser):
                    parser = parser()
                if path.resolve(strict=True) != path:
                    raise OSError("File changed before open")
                with path.open("rb") as source:
                    revision = record_revision(
                        db,
                        source_id,
                        source,
                        parser.profile,
                        partial(parser.passages, notices=notices),
                        max_bytes=max_bytes,
                        scan_id=scan_id,
                    )
            except sqlite3.Error:
                raise
            except Exception as exc:  # noqa: BLE001 - isolate parser failures without logging contents
                errors += 1
                counts.failed += 1
                _error(db, scan_id, relative, "read-or-extract", exc)
                if report:
                    report("failed", relative, exc)
            else:
                if report:
                    for message in notices:
                        report("warning", relative, message)
                if revision.outcome == "initial":
                    counts.added += 1
                elif revision.outcome == "skipped":
                    counts.unchanged += 1
                else:
                    counts.updated += 1

        if not errors:
            _confirm_missing(db, root, root_id, scan_id)
            with db:
                db.execute("BEGIN IMMEDIATE")
                _require_running(db, scan_id)
                if bound is None and not _bind_root(db, root_id, scan_id, identity):
                    raise OSError("Cannot establish baseline with missing sources")
                counts.deleted = db.execute(
                    """UPDATE sources SET state='deleted', deleted_at=CURRENT_TIMESTAMP
                       WHERE root_id=? AND state<>'deleted' AND last_seen_scan_id IS NOT ?""",
                    (root_id, scan_id),
                ).rowcount
                db.execute(
                    "UPDATE roots SET last_complete_scan_id=? WHERE id=?",
                    (scan_id, root_id),
                )
                db.execute(
                    """UPDATE scans SET status='complete', ended_at=CURRENT_TIMESTAMP,
                       counters=? WHERE id=?""",
                    (
                        json.dumps({"seen": seen, **asdict(counts), "errors": 0}),
                        scan_id,
                    ),
                )
                if _identity(root) != identity:
                    raise OSError("Root changed before completion")
            complete = True
    except OSError as exc:
        errors += 1
        _error(db, scan_id, "", "enumeration", exc)
        if report:
            location = "."
            if exc.filename and Path(exc.filename).is_relative_to(root):
                location = Path(exc.filename).relative_to(root).as_posix()
            report("incomplete", location, exc)
    finally:
        if not complete:
            counts.deleted = 0
            with db:
                db.execute(
                    """UPDATE scans SET status='incomplete', ended_at=CURRENT_TIMESTAMP,
                       counters=? WHERE id=? AND status='running'""",
                    (
                        json.dumps({"seen": seen, **asdict(counts), "errors": errors}),
                        scan_id,
                    ),
                )
    return ScanResult(scan_id, complete, seen, errors, counts)
