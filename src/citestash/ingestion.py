import json
import os
import stat
import sys
from contextlib import contextmanager
from pathlib import Path

from .csv_extract import CSV_EXTRACTORS, MalformedCSVError
from .docx_extract import DOCX_EXTRACTORS, DOCXError
from .image_ocr import EXTENSIONS, OCRError, ocr_resolver
from .json_extract import (
    JSON_EXTRACTORS,
    DuplicateKeyError,
    JSONDepthError,
    NonFiniteNumberError,
)
from .pdf_extract import PDFError, pdf_extractor
from .pptx_extract import PPTX_EXTRACTORS, PPTXError
from .scans import FileCounts, ScanResult, scan_root
from .text import TEXT_EXTRACTORS
from .vault import VaultError, open_vault
from .xlsx_extract import XLSX_EXTRACTORS, XLSXError

MAX_BYTES = 16 * 1024 * 1024


class ImportBusy(VaultError):
    pass


@contextmanager
def _import_lock(directory: Path):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / ".import.lock"
    if path.is_symlink() or path.is_junction():
        raise VaultError("Invalid import lock")
    flags = (
        os.O_CREAT
        | os.O_RDWR
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
    )
    fd = os.open(path, flags, 0o600)
    try:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or info.st_size
            or not os.path.samestat(info, path.lstat())
        ):
            raise VaultError("Invalid import lock")
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, PermissionError) as exc:
            raise ImportBusy("Import already running for this vault") from exc
        yield
    finally:
        os.close(fd)


def default_vault() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
        return Path(base) / "CiteStash" / "vault"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "CiteStash" / "vault"
    base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return Path(base) / "citestash" / "vault"


def local_directory(path: Path, *, existing: bool) -> Path:
    path = path.expanduser().absolute()
    if (
        ".." in path.parts
        or path.drive.startswith("\\")
        or (
            os.name == "nt" and any(os.path.isreserved(part) for part in path.parts[1:])
        )
    ):
        raise ValueError("Expected a local directory without traversal")
    for part in reversed((path, *path.parents)):
        if part.is_symlink() or part.is_junction():
            raise ValueError("Linked directories are not allowed")
    resolved = path.resolve(strict=existing)
    if existing and not resolved.is_dir():
        raise ValueError("Import source must be a directory")
    return resolved


def failure_reason(exc: Exception) -> str:
    if isinstance(exc, UnicodeDecodeError):
        return "invalid UTF-8"
    if isinstance(exc, UnicodeEncodeError):
        return "invalid Unicode character"
    if isinstance(exc, json.JSONDecodeError):
        return f"invalid JSON at line {exc.lineno}, column {exc.colno}"
    if isinstance(
        exc,
        (
            MalformedCSVError,
            DuplicateKeyError,
            JSONDepthError,
            NonFiniteNumberError,
            PDFError,
            DOCXError,
            PPTXError,
            XLSXError,
            OCRError,
        ),
    ):
        return str(exc)
    if isinstance(exc, OSError):
        return exc.strerror or str(exc)
    if type(exc) is ValueError and str(exc) == "Source exceeds size limit":
        return "file exceeds 16 MiB limit"
    return type(exc).__name__


def validate_root(folder: Path, vault: Path) -> Path:
    root = local_directory(folder, existing=True)
    if root.is_relative_to(vault) or vault.is_relative_to(root):
        raise ValueError("Source and vault directories must not overlap")
    if (root / "vault.sqlite3").exists(follow_symlinks=False):
        raise ValueError("Cannot import a vault directory")
    return root


def import_folder(
    folder: Path, vault: Path, *, report, progress: FileCounts
) -> ScanResult:
    directory = local_directory(vault, existing=False)
    root = validate_root(folder, directory)
    with _import_lock(directory), open_vault(directory) as db:
        ocr = ocr_resolver(root, default_vault().parent / "tools" / "ocr")
        return scan_root(
            db,
            root,
            TEXT_EXTRACTORS
            | CSV_EXTRACTORS
            | JSON_EXTRACTORS
            | {".pdf": lambda: pdf_extractor(ocr())}
            | DOCX_EXTRACTORS
            | PPTX_EXTRACTORS
            | XLSX_EXTRACTORS
            | dict.fromkeys(EXTENSIONS, lambda: ocr().image()),
            max_bytes=MAX_BYTES,
            report=report,
            progress=progress,
        )
