import csv
from collections.abc import Iterator
from io import StringIO

from .hashing import extraction_fingerprint
from .revisions import Passage
from .scans import Extractor

TARGET_CHARS = 2_000


class MalformedCSVError(ValueError):
    pass


def _records(text: str) -> Iterator[tuple[list[str], str]]:
    if "\x00" in text:
        raise MalformedCSVError("Unexpected NUL in CSV")
    with StringIO(text, newline="") as source:
        offset = 0
        try:
            for fields in csv.reader(source, dialect="excel", strict=True):
                end = source.tell()
                raw = text[offset:end]
                offset = end
                position = 0
                for field in fields:
                    if raw.startswith('"', position):
                        position += 2 + field.count('"')
                    elif '"' in field:
                        raise MalformedCSVError("Quote in unquoted CSV field")
                    position += len(field) + 1
                yield fields, raw
        except csv.Error as exc:
            raise MalformedCSVError("Invalid CSV record") from exc


def extract_csv(data: bytes) -> Iterator[Passage]:
    records = _records(data.decode("utf-8-sig", errors="strict"))
    first = next(records, None)
    if first is None:
        return
    columns, header = first
    if not columns:
        raise MalformedCSVError("Missing CSV header")

    budget = max(TARGET_CHARS, len(header))
    start = 2
    rows = []
    size = 0

    def passage() -> Passage:
        return Passage(
            body=header + "".join(rows),
            locator={
                "type": "rows",
                "start": start,
                "end": start + len(rows) - 1,
                "columns": columns.copy(),
            },
            method="csv",
        )

    for number, (fields, raw) in enumerate(records, start=2):
        if len(fields) != len(columns):
            raise MalformedCSVError("CSV record width differs from header")
        if rows and size + len(raw) > budget:
            yield passage()
            start = number
            rows = []
            size = 0
        rows.append(raw)
        size += len(raw)
    if rows:
        yield passage()


CSV_EXTRACTORS = {
    ".csv": Extractor(
        extraction_fingerprint(
            file_format="csv",
            extractor=1,
            parsers={"citestash.csv_extract": "1"},
            normalization=1,
            chunking=1,
            locator=1,
            settings={
                "encoding": "utf-8-sig",
                "dialect": "excel",
                "strict": True,
                "header_row": 1,
                "target_chars": TARGET_CHARS,
                "field_limit": csv.field_size_limit(),
            },
        ),
        extract_csv,
    )
}
