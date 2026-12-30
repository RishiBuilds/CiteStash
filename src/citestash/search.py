import json
import sqlite3
from uuid import UUID

DEFAULT_LIMIT = 10
MAX_LIMIT = 100
JSON_PER_SOURCE = 3

_FIELDS = """
    r.alias AS root, s.relative_path AS source, s.state,
    s.current_version_id = v.id AS is_current,
    v.id AS version_id, v.sequence AS version, v.sha256,
    p.id AS passage_id, p.locator, p.method
"""
_EVIDENCE = """
    passages p
    JOIN versions v ON v.id = p.version_id
    JOIN sources s ON s.id = v.source_id
    JOIN roots r ON r.id = s.root_id
"""

_SEARCH = f"""
    WITH hits AS MATERIALIZED (
        SELECT p.row_id, v.source_id, p.method, bm25(passage_fts) AS score
        FROM passage_fts
        JOIN passages p ON p.row_id = passage_fts.rowid
        JOIN versions v ON v.id = p.version_id
        JOIN sources s ON s.id = v.source_id
        WHERE passage_fts MATCH :terms
          AND (:history OR (s.state = 'present' AND s.current_version_id = v.id))
    ), ranked AS (
        SELECT *, row_number() OVER (
            PARTITION BY source_id ORDER BY score, row_id
        ) AS position FROM hits
    ), selected AS MATERIALIZED (
        SELECT row_id, position, score FROM ranked
        WHERE method <> 'json' OR position <= :json_cap
        ORDER BY position, score, row_id LIMIT :limit
    )
    SELECT {_FIELDS},
        CASE WHEN length(p.body) <= 480 THEN p.body
             ELSE snippet(passage_fts, 0, '', '', '…', 40) END AS excerpt
    FROM {_EVIDENCE}
    JOIN selected ON p.row_id = selected.row_id
    CROSS JOIN passage_fts
    WHERE passage_fts.rowid = selected.row_id AND passage_fts MATCH :terms
    ORDER BY selected.position, selected.score, selected.row_id
"""


def _label(locator: dict) -> str:
    if locator["type"] in ("image", "pdf_ocr"):
        label = f"OCR · {locator['width']}×{locator['height']} px · region {locator['region']}"
        if locator["type"] == "pdf_ocr":
            return f"page {locator['page']} · {label} · {locator['dpi']} DPI"
        return label
    if locator["type"] == "cells":
        sheet = locator["sheet"].replace("'", "''")
        label = f"'{sheet}'!{locator['range']}"
        if locator["headers"]:
            prefix = "inferred headers" if locator["inferred_headers"] else "headers"
            label += f" · {prefix} " + ", ".join(locator["headers"])
        if locator["hidden"]:
            label += " [" + ", ".join(locator["hidden"]) + "]"
        return label
    if locator["type"] == "slide":
        return f"slide {locator['slide']}" + (" [hidden]" if locator["hidden"] else "")
    if locator["type"] == "paragraph":
        return " · ".join([*locator["headings"], f"paragraph {locator['paragraph']}"])
    if locator["type"] == "page":
        return f"page {locator['page']}"
    if locator["type"] == "jsonpath":
        return locator["path"]
    unit = {"lines": "line", "rows": "row"}[locator["type"]]
    start, end = locator["start"], locator["end"]
    if start == end:
        return f"{unit} {start}"
    return f"{unit}s {start}–{end}"


def _result(row: sqlite3.Row) -> dict:
    result = dict(row)
    locator = json.loads(row["locator"])
    result["locator"] = locator
    result["sha256"] = row["sha256"].hex()
    result["is_current"] = bool(row["is_current"])
    result["citation_id"] = f"citestash:v1:{row['version_id']}:{row['passage_id']}"
    result["citation"] = (
        f"{row['root']}/{row['source']} · v{row['version']} · {_label(locator)}"
    )
    if "excerpt" in result and len(result["excerpt"]) > 480:
        result["excerpt"] = result["excerpt"][:479] + "…"
    return result


def search(
    db: sqlite3.Connection,
    query: str,
    *,
    limit: int = DEFAULT_LIMIT,
    history: bool = False,
) -> list[dict]:
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"Limit must be between 1 and {MAX_LIMIT}")
    if not query.strip() or len(query) > 2048 or "\x00" in query:
        raise ValueError("Enter a non-empty query of at most 2048 characters")

    terms = [
        '"' + part.replace('"', '""') + '"'
        for part in query.split()
        if any(char.isalnum() for char in part)
    ]
    if not terms:
        return []
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    cursor.execute(
        _SEARCH,
        {
            "terms": " AND ".join(terms),
            "history": history,
            "json_cap": JSON_PER_SOURCE,
            "limit": limit,
        },
    )
    return [_result(row) for row in cursor]


def fetch_passage(db: sqlite3.Connection, citation_id: str) -> dict | None:
    parts = citation_id.split(":")
    if len(parts) != 4 or parts[:2] != ["citestash", "v1"]:
        raise ValueError("Invalid citation ID")
    if any(str(UUID(part)) != part for part in parts[2:]):
        raise ValueError("Invalid citation UUID")
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    row = cursor.execute(
        f"SELECT {_FIELDS}, p.body FROM {_EVIDENCE} WHERE v.id=? AND p.id=?",
        parts[2:],
    ).fetchone()
    return _result(row) if row else None
