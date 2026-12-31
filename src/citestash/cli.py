import argparse
import json
import logging
import sqlite3
import sys
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path

from .backup import backup_vault
from .export import export_vault
from .ingestion import default_vault, failure_reason, import_folder, local_directory
from .restore import restore_vault
from .retrieval import retrieve
from .scans import FileCounts
from .search import DEFAULT_LIMIT, MAX_LIMIT, search
from .vault import VaultError, open_vault


def _report(status: str, relative: str, reason: str | Exception) -> None:
    if isinstance(reason, Exception):
        reason = failure_reason(reason)
    print(f"{status} {relative!a}: {reason}", file=sys.stderr)


def _import(folder: Path, vault: Path) -> int:
    counts = FileCounts()
    complete = False
    try:
        complete = import_folder(
            folder, vault, report=_report, progress=counts
        ).complete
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
        directory = local_directory(args.vault or default_vault(), existing=False)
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
        directory = local_directory(args.vault or default_vault(), existing=False)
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
        vault = local_directory(args.vault or default_vault(), existing=False)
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
        vault = local_directory(args.vault or default_vault(), existing=False)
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
    serve = commands.add_parser("serve", help="Run the local JSON API on 127.0.0.1")
    serve.add_argument("--vault", type=Path, help="Vault directory")
    serve.add_argument(
        "--root",
        type=Path,
        action="append",
        default=[],
        help="Authorize an import folder for this session (repeatable)",
    )
    serve.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Local port (0 selects an available port)",
    )
    args = parser.parse_args()
    if args.command == "serve":
        from .web import serve

        try:
            serve(args.vault or default_vault(), args.root, args.port)
        except (OSError, ValueError, VaultError, sqlite3.Error) as exc:
            print(f"Could not start local API: {_display(str(exc))}", file=sys.stderr)
            return 1
        return 0
    if args.command == "mcp":
        try:
            vault = local_directory(args.vault or default_vault(), existing=True)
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
        return _import(args.folder, args.vault or default_vault())
    parser.print_help()
    return 0
