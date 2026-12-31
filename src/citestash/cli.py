import argparse
import json
import logging
import os
import sqlite3
import sys
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path

from .backup import backup_vault
from .csv_extract import CSV_EXTRACTORS, MalformedCSVError
from .docx_extract import DOCX_EXTRACTORS, DOCXError
from .export import export_vault
from .image_ocr import EXTENSIONS, OCRError, ocr_resolver
from .json_extract import (
    JSON_EXTRACTORS,
    DuplicateKeyError,
    JSONDepthError,
    NonFiniteNumberError,
)
from .pdf_extract import PDFError, pdf_extractor
from .pptx_extract import PPTX_EXTRACTORS, PPTXError
from .restore import restore_vault
from .retrieval import retrieve
from .scans import FileCounts, scan_root
from .search import DEFAULT_LIMIT, MAX_LIMIT, search
from .text import TEXT_EXTRACTORS
from .vault import VaultError, open_vault
from .xlsx_extract import XLSX_EXTRACTORS, XLSXError

MAX_BYTES = 16 * 1024 * 1024


def _default_vault() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
        return Path(base) / "CiteStash" / "vault"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "CiteStash" / "vault"
    base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return Path(base) / "citestash" / "vault"


def _local_directory(path: Path, *, existing: bool) -> Path:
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


def _failure_reason(exc: Exception) -> str:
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


def _report(status: str, relative: str, reason: str | Exception) -> None:
    if isinstance(reason, Exception):
        reason = _failure_reason(reason)
    print(f"{status} {relative!a}: {reason}", file=sys.stderr)


def _import(folder: Path, vault: Path) -> int:
    counts = FileCounts()
    complete = False
    try:
        root = _local_directory(folder, existing=True)
        directory = _local_directory(vault, existing=False)
        if root.is_relative_to(directory) or directory.is_relative_to(root):
            raise ValueError("Source and vault directories must not overlap")
        if (root / "vault.sqlite3").exists(follow_symlinks=False):
            raise ValueError("Cannot import a vault directory")
        with open_vault(directory) as db:
            ocr = ocr_resolver(root, _default_vault().parent / "tools" / "ocr")
            result = scan_root(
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
                report=_report,
                progress=counts,
            )
            complete = result.complete
    except (OSError, ValueError, VaultError, sqlite3.Error) as exc:
        _report("incomplete", str(folder), str(exc))
    except KeyboardInterrupt:
        _report("incomplete", str(folder), "interrupted")
        return 130
    finally:
        status = "complete" if complete else "incomplete"
        print(status, *(f"{key}={value}" for key, value in asdict(counts).items()))
    return 0 if complete and not counts.failed else 1


def _display(text: str) -> str:
    return "".join(char if char.isprintable() else " " for char in text)


def _search(args: argparse.Namespace) -> int:
    try:
        directory = _local_directory(args.vault or _default_vault(), existing=False)
        with open_vault(directory, read_only=True) as db:
            results = search(db, args.query, limit=args.limit, history=args.history)
    except (OSError, ValueError, VaultError, sqlite3.Error) as exc:
        print(f"Search failed: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(results, allow_nan=False))
    elif not results:
        print("No matches.")
    else:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        for hit in results:
            label = _display(hit["citation"])
            if not hit["is_current"]:
                label += " [historical]"
            if hit["state"] != "present":
                label += f" [{hit['state']}]"
            print(label)
            print(hit["citation_id"])
            print(_display(hit["excerpt"]))
            print()
    return 0


def _ask(args: argparse.Namespace) -> int:
    try:
        directory = _local_directory(args.vault or _default_vault(), existing=False)
        with open_vault(directory, read_only=True) as db:
            db.execute("BEGIN")
            result = retrieve(db, args.question)
    except (OSError, ValueError, VaultError, sqlite3.Error) as exc:
        print(f"Ask failed: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(result, allow_nan=False))
    elif not result["passages"]:
        print(result["status"])
    else:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        print("Evidence")
        for number, passage in enumerate(result["passages"], 1):
            print()
            print(f"[{number}] {_display(passage['citation'])}")
            print(passage["citation_id"])
            for line in passage["body"].splitlines():
                print(f"> {_display(line)}")
    return 0


def _export(args: argparse.Namespace) -> int:
    try:
        vault = _local_directory(args.vault or _default_vault(), existing=False)
        count = export_vault(
            vault,
            args.output,
            fmt=args.format,
            history=args.history,
            overwrite=args.overwrite,
        )
    except (OSError, ValueError, VaultError, sqlite3.Error) as exc:
        print(f"Export failed: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Export interrupted", file=sys.stderr)
        return 130
    print(f"Exported {count} passages")
    return 0


def _backup(args: argparse.Namespace) -> int:
    try:
        vault = _local_directory(args.vault or _default_vault(), existing=False)
        backup_vault(vault, args.output, overwrite=args.overwrite)
    except (OSError, ValueError, VaultError, sqlite3.Error) as exc:
        print(f"Backup failed: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Backup interrupted", file=sys.stderr)
        return 130
    print("Backup verified")
    return 0


def _restore(args: argparse.Namespace) -> int:
    try:
        destination = restore_vault(args.backup, args.vault, overwrite=args.overwrite)
    except sqlite3.Error:
        print("Restore failed: invalid or busy database", file=sys.stderr)
        return 1
    except (OSError, ValueError, VaultError) as exc:
        print(f"Restore failed: {_display(str(exc))}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Restore interrupted", file=sys.stderr)
        return 130
    print(f"Restored vault at {_display(str(destination))}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="citestash", description="Local evidence vault"
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {version('citestash')}"
    )
    commands = parser.add_subparsers(dest="command")
    ingest = commands.add_parser(
        "import",
        help="Import documents, spreadsheets and standalone images",
        description="Import TXT, Markdown, CSV, JSON, PDF, DOCX, PPTX, XLSX and images up to 16 MiB each. Images and textless PDF pages need local Tesseract.",
    )
    ingest.add_argument("folder", type=Path)
    ingest.add_argument(
        "--vault",
        type=Path,
        help="Vault directory (default: per-user application data)",
    )
    find = commands.add_parser(
        "search",
        help="Find cited passages in the vault",
        description="Match all terms literally. Show each file's best hit before repeats, with up to three per JSON file.",
    )
    find.add_argument(
        "query", help="Search text (quote multiword queries in your shell)"
    )
    find.add_argument("--vault", type=Path, help="Vault directory")
    find.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_LIMIT,
        help=f"Maximum results, 1 to {MAX_LIMIT} (default: {DEFAULT_LIMIT})",
    )
    find.add_argument("--json", action="store_true", help="Print a JSON array")
    find.add_argument(
        "--history",
        action="store_true",
        help="Include older versions and evidence from deleted or failed sources",
    )
    ask = commands.add_parser(
        "ask",
        help="Retrieve cited evidence for a question",
        description="Show cited passages or 'insufficient evidence'. No answer is generated.",
    )
    ask.add_argument("question", help="Question to look up in the vault")
    ask.add_argument("--vault", type=Path, help="Vault directory")
    ask.add_argument(
        "--json", action="store_true", help="Print status and cited passages as JSON"
    )
    export = commands.add_parser(
        "export",
        help="Write cited evidence to a JSON or JSONL file",
        description="Export current evidence from present files. Output contains plaintext.",
    )
    export.add_argument(
        "output",
        type=Path,
        help="Output file outside the vault and all imported folders",
    )
    export.add_argument("--vault", type=Path, help="Vault directory")
    export.add_argument(
        "--format",
        choices=("json", "jsonl"),
        help="Default to JSONL for .jsonl files, JSON otherwise",
    )
    export.add_argument(
        "--history",
        action="store_true",
        help="Include old versions and deleted or failed sources",
    )
    export.add_argument(
        "--overwrite",
        action="store_true",
        help="Atomically replace an existing regular file",
    )
    backup = commands.add_parser(
        "backup", help="Create and verify a plaintext snapshot of the complete vault"
    )
    backup.add_argument(
        "output", type=Path, help="Backup file outside the vault and imported folders"
    )
    backup.add_argument("--vault", type=Path, help="Vault directory")
    backup.add_argument(
        "--overwrite", action="store_true", help="Replace an existing regular file"
    )
    restore = commands.add_parser(
        "restore",
        help="Verify a backup and restore its evidence without scanning sources",
    )
    restore.add_argument("backup", type=Path, help="CiteStash backup file")
    restore.add_argument(
        "--vault",
        type=Path,
        help="Destination directory (default: BACKUP stem + .restored)",
    )
    restore.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace an existing closed vault after verification",
    )
    mcp = commands.add_parser(
        "mcp", help="Serve read-only evidence tools over MCP stdio"
    )
    mcp.add_argument("--vault", type=Path, help="Existing vault directory")
    args = parser.parse_args()
    if args.command == "mcp":
        try:
            vault = _local_directory(args.vault or _default_vault(), existing=True)
            with open_vault(vault, read_only=True):
                pass
        except (OSError, ValueError, VaultError, sqlite3.Error):
            print("Cannot open the existing vault read-only", file=sys.stderr)
            return 1
        from .mcp_server import run

        run(vault)
        return 0
    if args.command == "restore":
        return _restore(args)
    if args.command == "backup":
        return _backup(args)
    if args.command == "export":
        return _export(args)
    if args.command == "ask":
        return _ask(args)
    if args.command == "search":
        return _search(args)
    if args.command == "import":
        logging.getLogger("pypdf").setLevel(logging.CRITICAL + 1)
        logging.getLogger("citestash.revisions").addHandler(logging.NullHandler())
        return _import(args.folder, args.vault or _default_vault())
    parser.print_help()
    return 0
