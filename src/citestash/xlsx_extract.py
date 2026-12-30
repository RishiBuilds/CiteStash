import posixpath
from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from dataclasses import dataclass
from importlib.metadata import version

from openpyxl.utils.cell import get_column_letter, range_boundaries

from .hashing import extraction_fingerprint
from .office import LIMITS, MAX_BYTES, Package, read_parts
from .revisions import Passage
from .scans import Extractor
from .xlsx_cells import CellReader, X, formats, string

R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
RID = "{" + R + "}id"
TRUE = ("1", "true")


class XLSXError(ValueError):
    pass


class CorruptXLSXError(XLSXError):
    pass


class EncryptedXLSXError(XLSXError):
    pass


class UnsafeXLSXError(XLSXError):
    pass


XLSX = Package(
    "XLSX",
    "xl/workbook.xml",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
    UnsafeXLSXError,
    EncryptedXLSXError,
    CorruptXLSXError,
)


def _links(parts, source):
    folder, name = posixpath.split(source)
    root = parts[posixpath.join(folder, "_rels", name + ".rels")]
    links = {}
    for node in root.findall(REL + "Relationship"):
        key = node.attrib["Id"]
        if not key or key in links:
            raise ValueError("duplicate relationship")
        kind = node.attrib["Type"].removeprefix(R + "/")
        if kind not in ("worksheet", "chartsheet", "sharedStrings", "styles", "table"):
            continue
        target = node.attrib["Target"]
        if (
            node.get("TargetMode", "Internal") != "Internal"
            or any(c in target for c in "\\:#?%")
            or target.startswith("//")
        ):
            raise UnsafeXLSXError("unsafe XLSX relationship")
        path = posixpath.normpath(posixpath.join(folder, target)).removeprefix("/")
        if not path.startswith("xl/") or (
            ".." in target.split("/")
            and not (
                kind == "table"
                and target.startswith("../tables/")
                and target.count("..") == 1
            )
        ):
            raise UnsafeXLSXError("unsafe XLSX target")
        links[key] = (kind, path)
    return links


def _bounds(ref: str):
    left, top, right, bottom = range_boundaries(ref)
    if not (1 <= left <= right <= 16384 and 1 <= top <= bottom <= 1048576):
        raise ValueError("invalid cell range")
    return left, top, right, bottom


def _address(col, row):
    return f"{get_column_letter(col)}{row}"


def _header_ranges(parts, path, root):
    ranges = []
    auto = root.find(X + "autoFilter")
    if auto is not None and auto.get("ref"):
        ranges.append((*_bounds(auto.get("ref")), True))
    tables = root.findall(X + "tableParts/" + X + "tablePart")
    if len(tables) > 256:
        raise UnsafeXLSXError("too many XLSX tables")
    if tables:
        links = _links(parts, path)
        for table in tables:
            kind, target = links[table.attrib[RID]]
            if kind != "table" or parts[target].tag != X + "table":
                raise ValueError("invalid table")
            node = parts[target]
            ranges.append(
                (*_bounds(node.attrib["ref"]), node.get("headerRowCount", "1") != "0")
            )
    return ranges


@dataclass
class Row:
    number: int
    values: dict[int, str]
    textual: bool


def _rows(root, reader, hidden, default_hidden):
    previous = 0
    remaining = MAX_BYTES
    for row in root.find(X + "sheetData"):
        if row.tag != X + "row":
            continue
        number = int(row.get("r", previous + 1))
        if not previous < number <= 1048576:
            raise ValueError("invalid row")
        previous = number
        if row.get("hidden", default_hidden) in TRUE:
            hidden.add(number)
        values = {}
        textual = True
        col = 0
        for cell in row.findall(X + "c"):
            ref = cell.get("r") or _address(col + 1, number)
            index, n, end, last = _bounds(ref)
            if index <= col or index != end or n != number or n != last:
                raise ValueError("invalid cell order")
            col = index
            text, is_text = reader.value(cell, ref)
            if text.strip():
                remaining -= len(text)
                if remaining < 0:
                    raise UnsafeXLSXError("XLSX cell text exceeds size limit")
                values[col] = text
                textual &= is_text
        if values:
            yield Row(number, values, textual)


def _groups(row, merged):
    group = {}
    for col, text in row.values.items():
        end = merged.get((col, row.number))
        if group and (end or col != next(reversed(group)) + 1):
            yield group, max(group), row.number
            group = {}
        if end:
            yield {col: text}, *end
        else:
            group[col] = text
    if group:
        yield group, max(group), row.number


def _infer_header(row, following, merged):

    if not row.textual or following is None:
        return False
    overlap = row.values.keys() & following.values.keys()
    if any((col, row.number) in merged for col in overlap):
        return False
    return len(overlap) >= 2 or (
        len(overlap) == len(following.values) == 1 and not following.textual
    )


def _worksheet(parts, path, sheet, reader):
    root = parts[path]
    if root.tag != X + "worksheet" or root.find(X + "sheetData") is None:
        raise ValueError("invalid worksheet")
    name = sheet.attrib["name"]
    state = sheet.get("state", "visible")
    if not name or len(name) > 255 or state not in ("visible", "hidden", "veryHidden"):
        raise ValueError("invalid worksheet metadata")
    flags = {
        "visible": [],
        "hidden": ["hidden sheet"],
        "veryHidden": ["very hidden sheet"],
    }[state]
    hidden_cols = bytearray(16385)
    for col in root.findall(X + "cols/" + X + "col"):
        a, b = int(col.attrib["min"]), int(col.attrib["max"])
        if not 1 <= a <= b <= 16384:
            raise ValueError("invalid column")
        if col.get("hidden") in TRUE:
            hidden_cols[a : b + 1] = b"\1" * (b - a + 1)
    merged = {}
    for cell in root.findall(X + "mergeCells/" + X + "mergeCell"):
        a, n, b, m = _bounds(cell.attrib["ref"])
        merged[a, n] = (b, m)
    ranges = _header_ranges(parts, path, root)
    hidden = set()
    props = root.find(X + "sheetFormatPr")
    default = props.get("zeroHeight", "0") if props is not None else "0"
    rows = list(_rows(root, reader, hidden, default))
    hidden_rows = sorted(hidden)
    by_number = {r.number: r.values for r in rows}
    inferred = None
    for i, row in enumerate(rows):
        n = row.number
        if inferred is None or (i and n > rows[i - 1].number + 1):
            following = rows[i + 1] if i + 1 < len(rows) else None
            if _infer_header(row, following, merged):
                inferred = n
            elif row.textual and (next(iter(row.values)), n) in merged:
                inferred = None
        for group, right, bottom in _groups(row, merged):
            left = min(group)
            headers = {}
            guessed = False
            labels = flags.copy()
            if bisect_left(hidden_rows, n) < bisect_right(hidden_rows, bottom):
                labels.append("hidden row")
            if any(hidden_cols[left : right + 1]):
                labels.append("hidden column")
            lines = []
            for col, text in group.items():
                header = inferred
                fallback = True
                for a, top, b, end, enabled in reversed(ranges):
                    if a <= col <= b and top <= n <= end:
                        header = top if enabled else None
                        fallback = False
                        break
                ref = _address(col, n)
                if header and header < n and col in by_number.get(header, {}):
                    addr = _address(col, header)
                    title = by_number[header][col]
                    headers[addr] = title
                    guessed |= fallback
                    if header in hidden and "hidden header row" not in labels:
                        labels.append("hidden header row")
                    lines.append(f"{ref} ({addr} {title}): {text}")
                else:
                    lines.append(f"{ref}: {text}")
            locator = {
                "type": "cells",
                "sheet": name,
                "range": f"{_address(left, n)}:{_address(right, bottom)}",
                "headers": headers,
                "inferred_headers": guessed,
                "hidden": labels,
            }
            yield Passage("\n".join(lines), locator, "xlsx")


def extract_xlsx(data: bytes) -> Iterator[Passage]:
    try:
        parts = {
            name: node
            for name, node in read_parts(data, XLSX)
            if name.startswith("xl/")
        }
        book = parts[XLSX.main]
        if book.tag != X + "workbook" or book.find(X + "sheets") is None:
            raise ValueError("invalid workbook")
        links = _links(parts, XLSX.main)
        strings, styles = [], []
        resources = set()
        for kind, path in links.values():
            if kind in ("sharedStrings", "styles"):
                if kind in resources:
                    raise ValueError("duplicate workbook resource")
                resources.add(kind)
            if kind == "sharedStrings":
                strings = [string(node) for node in parts[path].findall(X + "si")]
            elif kind == "styles":
                styles = formats(parts[path])
        props = book.find(X + "workbookPr")
        mac = props is not None and props.get("date1904") in TRUE
        used = set()
        remaining = MAX_BYTES
        names = set()
        for sheet in book.findall(X + "sheets/" + X + "sheet"):
            name = sheet.attrib["name"].casefold()
            if name in names:
                raise ValueError("duplicate worksheet name")
            names.add(name)
            kind, path = links[sheet.attrib[RID]]
            if kind == "chartsheet":
                continue
            if kind != "worksheet" or path in used:
                raise ValueError("invalid worksheet relationship")
            used.add(path)
            reader = CellReader(strings, styles, mac)
            for passage in _worksheet(parts, path, sheet, reader):
                remaining -= len(passage.body.encode("utf-8"))
                if remaining < 0:
                    raise UnsafeXLSXError("XLSX evidence exceeds size limit")
                yield passage
    except XLSXError:
        raise
    except (ValueError, LookupError, TypeError, ArithmeticError) as exc:
        raise CorruptXLSXError("corrupt or unsupported XLSX") from exc


XLSX_EXTRACTORS = {
    ".xlsx": Extractor(
        extraction_fingerprint(
            file_format="xlsx",
            extractor=1,
            parsers={name: version(name) for name in ("defusedxml", "openpyxl")},
            normalization=1,
            chunking=1,
            locator=1,
            settings={
                "unit": "row-run",
                "formulas": "cached-only",
                "hidden": True,
                "headers": "table-filter-infer",
                **LIMITS,
            },
        ),
        extract_xlsx,
    )
}
