import json
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from functools import partial
from importlib.metadata import version
from io import BytesIO
from time import monotonic

from PIL import Image

from . import pdf_worker
from .hashing import extraction_fingerprint
from .image_ocr import DPI, MAX_PIXELS, OCR, TIMEOUT, OCRError
from .pdf_render import PIXEL_LIMIT
from .revisions import Passage
from .scans import ExtractionNotice, Extractor

MAX_PAGES = 500
MAX_PARSE_SECONDS = 30
MAX_OCR_PAGES = 50
MAX_FILE_PIXELS = 250_000_000
MAX_OCR_SECONDS = 120


class PDFError(ValueError):
    pass


class EncryptedPDFError(PDFError):
    pass


class CorruptPDFError(PDFError):
    pass


class PDFLimitError(PDFError):
    pass


def _render(data, number, count, unit, budget, seconds):
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-m",
                "citestash.pdf_render",
                str(number),
                str(count),
                str(DPI),
                str(budget),
                str(unit),
            ],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=seconds,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise PDFLimitError(
            f"PDF page {number} exceeded the rendering time budget"
        ) from exc
    if result.returncode == PIXEL_LIMIT:
        raise PDFLimitError(f"PDF page {number} exceeds the remaining pixel limit")
    if result.returncode:
        raise PDFError(f"PDF page {number} could not be rendered")
    with Image.open(BytesIO(result.stdout), formats=("PNG",)) as image:
        size = image.size
        image.verify()
    return result.stdout, size


@dataclass
class _Budget:
    pages: int = 0
    pixels: int = 0
    seconds: float = 0

    def recognize(self, data, number, count, unit, ocr):
        self.pages += 1
        if self.pages > MAX_OCR_PAGES:
            raise PDFLimitError(f"PDF exceeds {MAX_OCR_PAGES} OCR pages")
        start = monotonic()
        deadline = start + MAX_OCR_SECONDS - self.seconds

        def remaining():
            left = deadline - monotonic()
            if left <= 0:
                raise PDFLimitError(
                    f"PDF exceeds {MAX_OCR_SECONDS} seconds of rendering and OCR"
                )
            return left

        try:
            engine = ocr.require_engine()
            limit = min(MAX_PIXELS, MAX_FILE_PIXELS - self.pixels)
            png, size = _render(data, number, count, unit, limit, remaining())
            area = size[0] * size[1]
            if area > limit:
                raise PDFLimitError(
                    f"PDF page {number} exceeds the remaining pixel limit"
                )
            self.pixels += area
            lines = list(engine.recognize(png, size, timeout=min(TIMEOUT, remaining())))
            remaining()
        except OCRError as exc:
            raise PDFError(f"PDF page {number}: {exc}") from exc
        self.seconds += monotonic() - start
        for line in lines:
            locator = {**line.locator, "type": "pdf_ocr", "page": number, "dpi": DPI}
            yield Passage(line.body, locator, "ocr")
        if not lines:
            yield ExtractionNotice(
                f"page {number} has no extractable text and OCR found no text"
            )


def _native_pages(data):
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-m",
                "citestash.pdf_worker",
                str(MAX_PAGES),
                str(pdf_worker.MAX_OUTPUT),
            ],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=MAX_PARSE_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise PDFLimitError("PDF parsing exceeded the time limit") from exc
    if result.returncode == pdf_worker.ENCRYPTED:
        raise EncryptedPDFError("encrypted PDF")
    if result.returncode == pdf_worker.TOO_MANY_PAGES:
        raise PDFLimitError(f"PDF exceeds {MAX_PAGES} physical pages")
    if result.returncode == pdf_worker.MEMORY_LIMIT:
        raise PDFLimitError("PDF parsing exceeded the memory limit")
    if result.returncode == pdf_worker.OUTPUT_LIMIT:
        raise PDFLimitError("PDF exceeds the native text output limit")
    if result.returncode == pdf_worker.UNAVAILABLE:
        raise PDFError("Cannot enforce PDF memory limit")
    if result.returncode == pdf_worker.CORRUPT:
        raise CorruptPDFError("corrupt or unsupported PDF")
    if result.returncode or not result.stdout:
        raise PDFError("PDF parser failed")
    return [json.loads(line) for line in result.stdout.splitlines()]


def extract_pdf(data: bytes, *, ocr: OCR) -> Iterator[Passage | ExtractionNotice]:
    pages = _native_pages(data)
    budget = _Budget()
    for number, (body, unit) in enumerate(pages, start=1):
        if body.strip():
            yield Passage(body, {"type": "page", "page": number}, "pdf")
        else:
            yield from budget.recognize(data, number, len(pages), unit, ocr)


def pdf_extractor(ocr: OCR) -> Extractor:
    from pypdfium2 import PDFIUM_INFO

    config = json.loads(ocr.profile.manifest)
    return Extractor(
        extraction_fingerprint(
            file_format="pdf",
            extractor=3,
            parsers={
                "pypdf": version("pypdf"),
                "pypdfium2": version("pypdfium2"),
                "PDFium": str(PDFIUM_INFO),
                **config["parsers"],
            },
            normalization=1,
            chunking=2,
            locator=2,
            settings={
                "strict": True,
                "unit": "physical-page",
                "max_pages": MAX_PAGES,
                "parse_seconds": MAX_PARSE_SECONDS,
                "worker_memory_bytes": pdf_worker.MEMORY_BYTES,
                "native_output_bytes": pdf_worker.MAX_OUTPUT,
                "max_ocr_pages": MAX_OCR_PAGES,
                "page_pixels": MAX_PIXELS,
                "file_pixels": MAX_FILE_PIXELS,
                "seconds": MAX_OCR_SECONDS,
                "page_ocr_timeout": TIMEOUT,
                "render": "grayscale",
            },
            ocr=config.get("ocr") or {"unavailable": True},
        ),
        partial(extract_pdf, ocr=ocr),
    )
