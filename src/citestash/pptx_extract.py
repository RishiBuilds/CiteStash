from collections.abc import Iterator
from importlib.metadata import version
from xml.etree.ElementTree import Element

from .hashing import extraction_fingerprint
from .office import LIMITS, Package, read_parts
from .revisions import Passage
from .scans import Extractor

P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
STRICT = {
    "{http://purl.oclc.org/ooxml/presentationml/main}": P,
    "{http://purl.oclc.org/ooxml/drawingml/main}": A,
}
STRICT_R = "http://purl.oclc.org/ooxml/officeDocument/relationships"


class PPTXError(ValueError):
    pass


class UnsafePPTXError(PPTXError):
    pass


class EncryptedPPTXError(PPTXError):
    pass


class CorruptPPTXError(PPTXError):
    pass


PPTX = Package(
    "PPTX",
    "ppt/presentation.xml",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml",
    UnsafePPTXError,
    EncryptedPPTXError,
    CorruptPPTXError,
)


def _relationships(root: Element) -> dict[str, str]:
    if root.tag != REL + "Relationships":
        raise CorruptPPTXError("invalid PPTX relationships")
    targets = {}
    seen = set()
    for link in root.findall(REL + "Relationship"):
        key = link.get("Id")
        if not key or key in seen:
            raise CorruptPPTXError("missing or duplicate PPTX relationship ID")
        seen.add(key)
        if link.get("Type") not in (R + "/slide", STRICT_R + "/slide"):
            continue
        target = link.get("Target", "")
        if (
            link.get("TargetMode", "Internal") != "Internal"
            or any(c in target for c in "\\:#?%")
            or any(
                part in ("", ".", "..") for part in target.removeprefix("/").split("/")
            )
        ):
            raise UnsafePPTXError("unsafe or external PPTX slide target")
        targets[key] = target[1:] if target.startswith("/") else "ppt/" + target
    return targets


def _slide(root: Element) -> tuple[str, bool]:
    tree = root.find(P + "cSld/" + P + "spTree")
    show = root.get("show", "1")
    if tree is None or show not in ("0", "1", "true", "false"):
        raise CorruptPPTXError("invalid PPTX slide")
    lines = []
    for paragraph in tree.iter(A + "p"):
        runs = []
        for child in paragraph:
            if child.tag in (A + "r", A + "fld"):
                runs.append(child.findtext(A + "t", ""))
            elif child.tag == A + "br":
                runs.append("\n")
        lines.append("".join(runs))
    return "\n".join(lines), show in ("0", "false")


def extract_pptx(data: bytes) -> Iterator[Passage]:
    slides = {}
    targets = {}
    order = []
    for name, root in read_parts(data, PPTX):
        if name == "ppt/_rels/presentation.xml.rels":
            targets = _relationships(root)
            continue
        if root.tag.startswith(tuple(STRICT)):
            for node in root.iter():
                ns, _, tag = node.tag.partition("}")
                if ns + "}" in STRICT:
                    node.tag = STRICT[ns + "}"] + tag
        if name == PPTX.main:
            if root.tag != P + "presentation":
                raise CorruptPPTXError("invalid PPTX presentation")
            for slide in root.findall(P + "sldIdLst/" + P + "sldId"):
                order.append(slide.get(f"{{{R}}}id") or slide.get(f"{{{STRICT_R}}}id"))
        elif root.tag == P + "sld":
            slides[name] = _slide(root)

    used = set()
    for number, key in enumerate(order, 1):
        target = targets.get(key)
        if target not in slides or target in used:
            raise CorruptPPTXError("missing or duplicate PPTX slide reference")
        used.add(target)
        text, hidden = slides[target]
        if text.strip():
            yield Passage(
                text, {"type": "slide", "slide": number, "hidden": hidden}, "pptx"
            )


PPTX_EXTRACTORS = {
    ".pptx": Extractor(
        extraction_fingerprint(
            file_format="pptx",
            extractor=1,
            parsers={"defusedxml": version("defusedxml")},
            normalization=1,
            chunking=1,
            locator=1,
            settings={"unit": "slide", "hidden": True, "notes": False, **LIMITS},
        ),
        extract_pptx,
    )
}
