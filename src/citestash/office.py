from collections.abc import Iterator
from dataclasses import dataclass
from io import BytesIO
from xml.etree.ElementTree import Element, ParseError
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile
from zlib import error as ZlibError

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

MAX_BYTES = 32 * 1024 * 1024
MAX_XML = 8 * 1024 * 1024
MAX_ENTRIES = 2048
MAX_DEPTH = 96
MAX_ELEMENTS = 250_000

LIMITS = {
    "max_bytes": MAX_BYTES,
    "max_xml": MAX_XML,
    "max_entries": MAX_ENTRIES,
    "max_depth": MAX_DEPTH,
    "max_elements": MAX_ELEMENTS,
}


@dataclass(frozen=True)
class Package:
    kind: str
    main: str
    content_type: str
    unsafe: type[ValueError]
    encrypted: type[ValueError]
    corrupt: type[ValueError]


def _xml(data: bytes, spec: Package) -> Element:
    depth = count = 0
    events = ElementTree.iterparse(
        BytesIO(data),
        events=("start", "end"),
        forbid_dtd=True,
        forbid_entities=True,
        forbid_external=True,
    )
    for event, _node in events:
        if event == "start":
            depth += 1
            count += 1
            if depth > MAX_DEPTH or count > MAX_ELEMENTS:
                raise spec.unsafe(f"{spec.kind} XML exceeds structural limits")
        else:
            depth -= 1
    return events.root


def _read(data: bytes, spec: Package) -> Iterator[tuple[str, Element]]:
    if data.startswith(bytes.fromhex("d0cf11e0a1b11ae1")):
        raise spec.encrypted("encrypted or unsupported OLE document")
    parts = {}
    seen = set()
    remaining = MAX_BYTES
    with ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_ENTRIES or sum(e.file_size for e in entries) > MAX_BYTES:
            raise spec.unsafe(f"{spec.kind} exceeds archive expansion limits")
        for entry in entries:
            name = entry.orig_filename
            if entry.flag_bits & 1:
                raise spec.encrypted(f"encrypted {spec.kind}")
            if (
                name.casefold() in seen
                or "\\" in name
                or ":" in name
                or "\0" in name
                or any(
                    part in ("", ".", "..")
                    for part in name.removesuffix("/").split("/")
                )
                or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
            ):
                raise spec.unsafe(f"unsafe or unsupported {spec.kind} archive entry")
            seen.add(name.casefold())
            xml = name.lower().endswith((".xml", ".rels"))
            limit = min(remaining, MAX_XML) if xml else remaining
            if entry.file_size > limit:
                raise spec.unsafe(f"{spec.kind} part exceeds decompressed size limit")
            with archive.open(entry) as stream:
                raw = stream.read(limit + 1)
            if len(raw) != entry.file_size or len(raw) > limit:
                raise spec.corrupt(f"invalid {spec.kind} entry size")
            remaining -= len(raw)
            if xml:
                root = _xml(raw, spec)
                if name in ("[Content_Types].xml", "_rels/.rels", spec.main):
                    parts[name] = root
                yield name, root

    if not {spec.main, "[Content_Types].xml", "_rels/.rels"} <= parts.keys():
        raise spec.corrupt(f"missing required {spec.kind} parts")
    if not any(
        node.tag
        == "{http://schemas.openxmlformats.org/package/2006/content-types}Override"
        and node.get("PartName") == "/" + spec.main
        and node.get("ContentType") == spec.content_type
        for node in parts["[Content_Types].xml"]
    ) or not any(
        node.tag
        == "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"
        and node.get("Type", "").endswith("/officeDocument")
        and node.get("Target") in (spec.main, "/" + spec.main)
        and node.get("TargetMode", "Internal") == "Internal"
        for node in parts["_rels/.rels"]
    ):
        raise spec.corrupt(f"invalid {spec.kind} main part")


def read_parts(data: bytes, spec: Package) -> Iterator[tuple[str, Element]]:
    try:
        yield from _read(data, spec)
    except (spec.unsafe, spec.encrypted, spec.corrupt):
        raise
    except DefusedXmlException as exc:
        raise spec.unsafe(f"unsafe {spec.kind} XML") from exc
    except (
        BadZipFile,
        ParseError,
        ZlibError,
        ValueError,
        LookupError,
        EOFError,
        NotImplementedError,
    ) as exc:
        raise spec.corrupt(f"corrupt or unsupported {spec.kind}") from exc
