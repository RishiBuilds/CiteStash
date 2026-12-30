from collections.abc import Iterator
from io import StringIO

from .hashing import extraction_fingerprint
from .revisions import Passage
from .scans import Extractor

TARGET_CHARS = 2_000


def _passage(start: int, lines: list[str]) -> Passage:
    return Passage(
        body="".join(lines),
        locator={"type": "lines", "start": start, "end": start + len(lines) - 1},
        method="text",
    )


def extract_text(data: bytes) -> Iterator[Passage]:
    text = data.decode("utf-8-sig", errors="strict")
    start = 1
    lines = []
    size = 0
    with StringIO(text, newline="") as source:
        for number, line in enumerate(source, start=1):
            if lines and size + len(line) > TARGET_CHARS:
                yield _passage(start, lines)
                start = number
                lines = []
                size = 0
            lines.append(line)
            size += len(line)
    if lines:
        yield _passage(start, lines)


def _extractor(file_format: str) -> Extractor:
    profile = extraction_fingerprint(
        file_format=file_format,
        extractor=1,
        parsers={"citestash.text": "1"},
        normalization=1,
        chunking=1,
        locator=1,
        settings={
            "encoding": "utf-8-sig",
            "errors": "strict",
            "preserve_line_endings": True,
            "target_chars": TARGET_CHARS,
        },
    )
    return Extractor(profile, extract_text)


_markdown = _extractor("markdown")
TEXT_EXTRACTORS = {".txt": _extractor("txt"), ".md": _markdown, ".markdown": _markdown}
