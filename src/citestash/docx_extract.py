import re
from collections.abc import Iterator
from importlib.metadata import version
from xml.etree.ElementTree import Element

from .hashing import extraction_fingerprint
from .office import LIMITS, MAX_BYTES, Package, read_parts
from .revisions import Passage
from .scans import Extractor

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


DOCX = Package(
    "DOCX",
    MAIN,
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
    UnsafeDOCXError,
    EncryptedDOCXError,
    CorruptDOCXError,
)


def _parts(data: bytes) -> dict[str, Element]:
    parts = {}
    for name, root in read_parts(data, DOCX):
        if name in (MAIN, STYLES):
            for node in root.iter():
                if node.tag.startswith(STRICT):
                    node.tag = node.tag.replace(STRICT, W, 1)
                    node.attrib = {
                        key.replace(STRICT, W, 1): val for key, val in node.items()
                    }
            parts[name] = root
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
    parts = _parts(data)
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
                **LIMITS,
            },
        ),
        extract_docx,
    )
}
