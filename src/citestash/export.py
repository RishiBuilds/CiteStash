import json
import sqlite3
from pathlib import Path
from typing import TextIO

from .output import stage_output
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
        with stage_output(db, vault, output, overwrite) as (stream, _):
            return _write(db, stream, fmt, history)
