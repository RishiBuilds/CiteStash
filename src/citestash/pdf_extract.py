from collections.abc import Iterator
from importlib.metadata import version
from io import BytesIO

from .hashing import extraction_fingerprint
from .revisions import Passage
from .scans import ExtractionNotice, Extractor


class PDFError(ValueError):
    pass


class EncryptedPDFError(PDFError):
    pass


class CorruptPDFError(PDFError):
    pass


def extract_pdf(data: bytes) -> Iterator[Passage | ExtractionNotice]:
    from pypdf import PdfReader
    from pypdf.errors import DependencyError, FileNotDecryptedError

    try:
        with PdfReader(BytesIO(data), strict=True) as reader:
            if reader.is_encrypted:
                raise EncryptedPDFError("encrypted PDF")
            if not reader.pages:
                raise CorruptPDFError("PDF has no pages")
            for number, page in enumerate(reader.pages, start=1):
                body = page.extract_text()
                if body.strip():
                    yield Passage(body, {"type": "page", "page": number}, "pdf")
                else:
                    yield ExtractionNotice(
                        f"page {number} has no extractable text (OCR unavailable)"
                    )
    except PDFError:
        raise
    except (DependencyError, FileNotDecryptedError) as exc:
        raise EncryptedPDFError("encrypted PDF") from exc
    except Exception as exc:
        raise CorruptPDFError("corrupt or unsupported PDF") from exc


PDF_EXTRACTORS = {
    ".pdf": Extractor(
        extraction_fingerprint(
            file_format="pdf",
            extractor=1,
            parsers={"pypdf": version("pypdf")},
            normalization=1,
            chunking=1,
            locator=1,
            settings={"strict": True, "unit": "physical-page", "ocr": False},
        ),
        extract_pdf,
    )
}
