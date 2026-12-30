import re
from collections.abc import Iterator
from importlib.metadata import version
from io import BytesIO
from xml.etree.ElementTree import Element, ParseError
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile
from zlib import error as ZlibError

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from .hashing import extraction_fingerprint
from .revisions import Passage
from .scans import Extractor

MAX_BYTES = 32 * 1024 * 1024
MAX_XML = 8 * 1024 * 1024
MAX_ENTRIES = 2048
MAX_DEPTH = 96
MAX_ELEMENTS = 250_000
MAIN = "word/document.xml"
STYLES = "word/styles.xml"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
STRICT = "{http://purl.oclc.org/ooxml/wordprocessingml/main}"


class DOCXError(ValueError):
    pass


class UnsafeDOCXError(DOCXError):
    pass


class EncryptedDOCXError(DOCXError):
    pass


class CorruptDOCXError(DOCXError):
    pass


def _xml(data: bytes) -> Element:
    depth = count = 0
    events = ElementTree.iterparse(
        BytesIO(data),
        events=("start", "end"),
        forbid_dtd=True,
        forbid_entities=True,
        forbid_external=True,
    )
    for event, node in events:
        if event == "start":
            depth += 1
            count += 1
            if depth > MAX_DEPTH or count > MAX_ELEMENTS:
                raise UnsafeDOCXError("DOCX XML exceeds structural limits")
            if node.tag.startswith(STRICT):
                node.tag = node.tag.replace(STRICT, W, 1)
                node.attrib = {
                    key.replace(STRICT, W, 1): val for key, val in node.items()
                }
        else:
            depth -= 1
    return events.root


def _parts(data: bytes) -> dict[str, Element]:
    if data.startswith(bytes.fromhex("d0cf11e0a1b11ae1")):
        raise EncryptedDOCXError("encrypted or unsupported OLE document")
    parts = {}
    seen = set()
    remaining = MAX_BYTES
    with ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_ENTRIES or sum(e.file_size for e in entries) > MAX_BYTES:
            raise UnsafeDOCXError("DOCX exceeds archive expansion limits")
        for entry in entries:
            name = entry.orig_filename
            if entry.flag_bits & 1:
                raise EncryptedDOCXError("encrypted DOCX")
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
                raise UnsafeDOCXError("unsafe or unsupported DOCX archive entry")
            seen.add(name.casefold())
            xml = name.lower().endswith((".xml", ".rels"))
            limit = min(remaining, MAX_XML) if xml else remaining
            if entry.file_size > limit:
                raise UnsafeDOCXError("DOCX part exceeds decompressed size limit")
            with archive.open(entry) as stream:
                raw = stream.read(limit + 1)
            if len(raw) != entry.file_size or len(raw) > limit:
                raise CorruptDOCXError("invalid DOCX entry size")
            remaining -= len(raw)
            if xml:
                root = _xml(raw)
                if name in (MAIN, STYLES, "[Content_Types].xml", "_rels/.rels"):
                    parts[name] = root
    if not {MAIN, "[Content_Types].xml", "_rels/.rels"} <= parts.keys():
        raise CorruptDOCXError("missing required DOCX parts")
    if not any(
        node.tag
        == "{http://schemas.openxmlformats.org/package/2006/content-types}Override"
        and node.get("PartName") == "/" + MAIN
        and node.get("ContentType")
        == "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
        for node in parts["[Content_Types].xml"]
    ) or not any(
        node.tag
        == "{http://schemas.openxmlformats.org/package/2006/relationships}Relationship"
        and node.get("Type", "").endswith("/officeDocument")
        and node.get("Target") in (MAIN, "/" + MAIN)
        and node.get("TargetMode", "Internal") == "Internal"
        for node in parts["_rels/.rels"]
    ):
        raise CorruptDOCXError("invalid DOCX main part")
    if parts[MAIN].tag != W + "document" or parts[MAIN].find(W + "body") is None:
        raise CorruptDOCXError("invalid DOCX document body")
    return parts


def _value(node: Element, path: str) -> str:
    child = node.find(path)
    return child.get(W + "val", "") if child is not None else ""


def _level(paragraph: Element, styles: dict[str, Element]) -> int | None:
    node = paragraph
    style = _value(node, W + "pPr/" + W + "pStyle")
    visited = set()
    while True:
        outline = _value(node, W + "pPr/" + W + "outlineLvl")
        if outline:
            return int(outline) if re.fullmatch("[0-8]", outline) else None
        if node is not paragraph:
            match = re.fullmatch(
                r"heading\s*([1-9])", _value(node, W + "name") or style, re.IGNORECASE
            )
            if match:
                return int(match[1]) - 1
            style = _value(node, W + "basedOn")
        if not style or style in visited:
            return None
        if len(visited) >= 64:
            raise UnsafeDOCXError("DOCX style chain too deep")
        visited.add(style)
        if style not in styles:
            match = re.fullmatch(r"Heading([1-9])", style, re.IGNORECASE)
            return int(match[1]) - 1 if match else None
        node = styles[style]


def _paragraphs(node: Element) -> Iterator[Element]:
    for child in node:
        if child.tag == W + "p":
            yield child
        elif child.tag in BLOCKS:
            if (
                child.tag == W + "tr"
                and child.find(W + "trPr/" + W + "del") is not None
            ):
                continue
            if (
                child.tag == W + "tc"
                and child.find(W + "tcPr/" + W + "cellDel") is not None
            ):
                continue
            yield from _paragraphs(child)


BLOCKS = {
    W + tag
    for tag in ("tbl", "tr", "tc", "sdt", "sdtContent", "customXml", "ins", "moveTo")
}
INLINE = {
    W + tag
    for tag in (
        "r",
        "hyperlink",
        "smartTag",
        "fldSimple",
        "sdt",
        "sdtContent",
        "customXml",
        "ins",
        "moveTo",
    )
}
SPECIAL = {
    W + "tab": "\t",
    W + "br": "\n",
    W + "cr": "\n",
    W + "noBreakHyphen": "\u2011",
}


def _text(node: Element) -> Iterator[str]:
    for child in node:
        if child.tag == W + "t":
            yield child.text or ""
        elif child.tag in SPECIAL:
            yield SPECIAL[child.tag]
        elif child.tag in INLINE:
            yield from _text(child)


def extract_docx(data: bytes) -> Iterator[Passage]:
    try:
        parts = _parts(data)
    except DOCXError:
        raise
    except DefusedXmlException as exc:
        raise UnsafeDOCXError("unsafe DOCX XML") from exc
    except (
        BadZipFile,
        ParseError,
        ZlibError,
        ValueError,
        LookupError,
        EOFError,
        NotImplementedError,
    ) as exc:
        raise CorruptDOCXError("corrupt or unsupported DOCX") from exc
    styles = {
        node.get(W + "styleId"): node
        for node in parts.get(STYLES, ())
        if node.tag == W + "style" and node.get(W + "type") == "paragraph"
    }
    headings = {}
    budget = MAX_BYTES
    for number, paragraph in enumerate(_paragraphs(parts[MAIN].find(W + "body")), 1):
        text = "".join(_text(paragraph))
        if not text.strip():
            continue
        level = _level(paragraph, styles)
        if level is not None:
            headings = {k: v for k, v in headings.items() if k < level}
            headings[level] = text.strip()
        # Repeated long headings can amplify a small input across many locators.
        budget -= sum(map(len, headings.values())) + len(text)
        if budget < 0:
            raise UnsafeDOCXError("DOCX evidence exceeds size limit")
        yield Passage(
            text,
            {
                "type": "paragraph",
                "paragraph": number,
                "headings": list(headings.values()),
            },
            "docx",
        )


DOCX_EXTRACTORS = {
    ".docx": Extractor(
        extraction_fingerprint(
            file_format="docx",
            extractor=1,
            parsers={"defusedxml": version("defusedxml")},
            normalization=1,
            chunking=1,
            locator=1,
            settings={
                "story": "body",
                "changes": "insertions-and-move-destinations",
                "max_bytes": MAX_BYTES,
                "max_xml": MAX_XML,
                "max_entries": MAX_ENTRIES,
                "max_depth": MAX_DEPTH,
                "max_elements": MAX_ELEMENTS,
            },
        ),
        extract_docx,
    )
}
