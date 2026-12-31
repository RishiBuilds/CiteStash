import json
import os
import subprocess
import sys
import sysconfig
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from citestash import pdf_worker
from citestash.hashing import extraction_fingerprint
from citestash.image_ocr import OCR, OCRError
from citestash.pdf_extract import PDFLimitError, _render, pdf_extractor
from citestash.revisions import Passage
from citestash.scans import Extractor, scan_root
from citestash.search import fetch_passage, search
from citestash.vault import open_vault


def pdf(*pages: str | None, password=None) -> bytes:
    writer = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    for text in pages:
        page = writer.add_blank_page(width=300, height=300)
        if text is None:
            image = DecodedStreamObject()
            image.set_data(
                b"q 50 0 0 50 0 0 cm BI /W 1 /H 1 /CS /G /BPC 8 ID \x00 EI Q"
            )
            page.replace_contents(image)
            continue
        if not text:
            continue
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 20 200 Td ({text}) Tj ET".encode("ascii"))
        page.replace_contents(stream)
    if password is not None:
        writer.encrypt(password)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def scanned_pdf(mixed):
    # The source is sideways. The PDF page rotation restores the display frame.
    image = Image.new("RGB", (1200, 300), "white")
    ImageDraw.Draw(image).text(
        (70, 60), "ORBIT 742", fill="black", font=ImageFont.load_default(size=110)
    )
    buf = BytesIO()
    image.transpose(Image.Transpose.ROTATE_90).save(buf, "PDF", resolution=300)
    writer = PdfWriter()
    if mixed:
        writer.add_page(PdfReader(BytesIO(pdf("first native"))).pages[0])
    writer.add_page(PdfReader(buf).pages[0].rotate(90))
    if mixed:
        writer.add_page(PdfReader(BytesIO(pdf("third native"))).pages[0])
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def legacy(data):
    with PdfReader(BytesIO(data)) as reader:
        for n, page in enumerate(reader.pages, 1):
            text = page.extract_text()
            if text.strip():
                yield Passage(text, {"type": "page", "page": n}, "pdf")


OLD = extraction_fingerprint(
    file_format="pdf",
    extractor=1,
    parsers={"pypdf": "7.4.2"},
    normalization=1,
    chunking=1,
    locator=1,
    settings={"strict": True, "unit": "physical-page", "ocr": False},
)


class PDFTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = self.base / "Research"
        self.root.mkdir()
        self.vault = self.base / "private"
        self.file = self.root / "paper.PDF"

    def require_native(self):
        if (
            not os.environ.get("CITESTASH_OCR_HOME")
            and os.environ.get("CITESTASH_REQUIRE_OCR") != "1"
        ):
            self.skipTest("Set CITESTASH_OCR_HOME for PDF OCR integration")

    def run_cli(self, *args, status=0, home=None):
        command = Path(sysconfig.get_path("scripts")) / "citestash"
        result = subprocess.run(
            [str(command), *args, "--vault", str(self.vault)],
            cwd=self.base,
            env={
                **os.environ,
                "CITESTASH_OCR_LANGUAGES": "eng",
                **({"CITESTASH_OCR_HOME": str(home)} if home else {}),
            },
            capture_output=True,
            encoding="utf-8",
            check=False,
            timeout=150,
        )
        self.assertEqual(result.returncode, status, result.stderr)
        return result

    def test_physical_pages_and_exact_citations(self):
        self.require_native()
        original = pdf("first marker", "", "third marker", "fourth marker")
        self.file.write_bytes(original)
        result = self.run_cli("import", str(self.root))
        self.assertIn("paper.PDF", result.stderr)
        self.assertIn("page 2 has no extractable text", result.stderr)
        self.assertEqual(self.file.read_bytes(), original)
        hits = json.loads(self.run_cli("search", "marker", "--json").stdout)
        self.assertEqual(len(hits), 3)
        expected = {1: "first marker", 3: "third marker", 4: "fourth marker"}
        with open_vault(self.vault, read_only=True) as db:
            for hit in hits:
                number = hit["locator"]["page"]
                self.assertEqual(hit["locator"], {"type": "page", "page": number})
                self.assertEqual(
                    hit["citation"], f"Research/paper.PDF · v1 · page {number}"
                )
                stored = fetch_passage(db, hit["citation_id"])
                self.assertEqual(stored["body"], expected.pop(number))
        self.assertFalse(expected)
        again = self.run_cli("import", str(self.root))
        self.assertIn("unchanged=1", again.stdout)
        self.assertEqual(again.stderr, "")

    def test_no_text_does_not_create_searchable_evidence(self):
        self.require_native()
        self.file.write_bytes(pdf("", "   ", None))
        result = self.run_cli("import", str(self.root))
        self.assertIn("added=1", result.stdout)
        for n in (1, 2, 3):
            self.assertIn(f"page {n} has no extractable text", result.stderr)
        with open_vault(self.vault, read_only=True) as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM passages").fetchone()[0], 0
            )

    def test_encrypted_and_corrupt_are_logged_and_other_files_continue(self):
        self.file.write_bytes(pdf("private", password="synthetic"))
        (self.root / "empty-password.pdf").write_bytes(pdf("private", password=""))
        (self.root / "broken.pdf").write_bytes(pdf("private")[:-30])
        (self.root / "valid.pdf").write_bytes(pdf("available"))
        result = self.run_cli("import", str(self.root), status=1)
        self.assertIn("failed=3", result.stdout)
        self.assertIn("added=1", result.stdout)
        self.assertEqual(result.stderr.count("encrypted PDF"), 2)
        self.assertIn("corrupt or unsupported PDF", result.stderr)
        with open_vault(self.vault, read_only=True) as db:
            self.assertEqual(
                sorted(db.execute("SELECT code FROM import_errors")),
                [("CorruptPDFError",), ("EncryptedPDFError",), ("EncryptedPDFError",)],
            )
            self.assertEqual(
                db.execute("SELECT body FROM passages").fetchall(), [("available",)]
            )

    def test_corrupt_update_preserves_prior_page(self):
        self.file.write_bytes(pdf("retained"))
        self.run_cli("import", str(self.root))
        [hit] = json.loads(self.run_cli("search", "retained", "--json").stdout)
        self.file.write_bytes(b"bad PDF")
        self.run_cli("import", str(self.root), status=1)
        with open_vault(self.vault, read_only=True) as db:
            self.assertEqual(fetch_passage(db, hit["citation_id"])["body"], "retained")
            self.assertEqual(
                db.execute("SELECT count(*) FROM versions").fetchone()[0], 1
            )

    def test_native_mixed_and_scanned_upgrade_with_rotated_coordinates(self):
        self.require_native()
        original = scanned_pdf(True)
        self.file.write_bytes(original)
        (self.root / "scan.pdf").write_bytes(scanned_pdf(False))
        with open_vault(self.vault) as db:
            result = scan_root(
                db,
                self.root,
                {".pdf": Extractor(OLD, legacy)},
                max_bytes=16 * 1024 * 1024,
            )
            self.assertTrue(result.complete)
            self.assertEqual(
                db.execute("SELECT count(*) FROM versions").fetchone()[0], 2
            )
            self.assertEqual(
                db.execute("SELECT count(*) FROM passages").fetchone()[0], 2
            )
            [old] = search(db, "first")
        result = self.run_cli("import", str(self.root))
        self.assertIn("updated=2", result.stdout)
        hits = json.loads(self.run_cli("search", "ORBIT", "--json").stdout)
        self.assertEqual(len(hits), 2)
        plain = self.run_cli("search", "ORBIT").stdout
        with open_vault(self.vault, read_only=True) as db:
            self.assertEqual(
                fetch_passage(db, old["citation_id"])["body"], "first native"
            )
            self.assertEqual(
                db.execute(
                    "SELECT count(*) FROM versions WHERE reason='re-extraction'"
                ).fetchone()[0],
                2,
            )
            native = search(db, "native")
            self.assertEqual(sorted(h["locator"]["page"] for h in native), [1, 3])
            self.assertTrue(all(h["method"] == "pdf" for h in native))
            self.assertEqual(
                db.execute(
                    "SELECT count(*) FROM passages WHERE method='ocr'"
                ).fetchone()[0],
                2,
            )
            for hit in hits:
                number = 2 if hit["source"] == "paper.PDF" else 1
                loc = hit["locator"]
                self.assertEqual(loc["page"], number)
                self.assertEqual(
                    (loc["width"], loc["height"], loc["dpi"]), (1200, 300, 300)
                )
                left, top, right, bottom = loc["region"]
                self.assertTrue(0 <= left < 100 and 500 < right <= 1200)
                self.assertTrue(0 <= top < 130 < bottom <= 300)
                self.assertEqual(hit["method"], "ocr")
                self.assertIn(
                    f"page {number} · OCR · 1200×300 px · region {loc['region']} · 300 DPI",
                    hit["citation"],
                )
                self.assertIn(hit["citation"], plain)
                saved = fetch_passage(db, hit["citation_id"])
                self.assertEqual(saved["body"], "ORBIT 742")
                self.assertEqual(saved["locator"], loc)
                manifest = json.loads(
                    db.execute(
                        "SELECT manifest FROM versions WHERE id=?", (hit["version_id"],)
                    ).fetchone()[0]
                )
                self.assertIn("PDFium", manifest["parsers"])
                self.assertIn("eng", manifest["ocr"]["traineddata_sha256"])
        self.assertEqual(self.file.read_bytes(), original)
        self.assertIn("unchanged=2", self.run_cli("import", str(self.root)).stdout)

    def test_missing_ocr_fails_whole_mixed_pdf_but_allows_native_pdf(self):
        self.file.write_bytes(scanned_pdf(True))
        (self.root / "another.pdf").write_bytes(pdf("ordinary"))
        result = self.run_cli(
            "import", str(self.root), home=self.base / "missing", status=1
        )
        self.assertIn("PDF page 2", result.stderr)
        self.assertIn("Tesseract is missing", result.stderr)
        self.assertIn("failed=1", result.stdout)
        with open_vault(self.vault, read_only=True) as db:
            self.assertEqual(
                db.execute("SELECT body FROM passages").fetchall(), [("ordinary",)]
            )
            self.assertEqual(
                db.execute("SELECT count(*) FROM versions").fetchone()[0], 1
            )

    def test_limits_and_late_failures_leave_prior_revision_intact(self):
        self.file.write_bytes(pdf("retained"))
        self.run_cli("import", str(self.root))
        self.file.write_bytes(pdf("partial", "", "   "))
        engine = Mock()
        line = Passage(
            "partial",
            {"type": "image", "width": 10, "height": 10, "region": [0, 0, 10, 10]},
            "ocr",
        )
        with open_vault(self.vault) as db:
            [old] = search(db, "retained")
            for name, changes in [
                ("total pages", {"MAX_PAGES": 2}),
                ("ocr pages", {"MAX_OCR_PAGES": 1}),
                ("page pixels", {"MAX_PIXELS": 99}),
                ("file pixels", {"MAX_FILE_PIXELS": 150}),
                ("time", {"MAX_OCR_SECONDS": 5}),
                ("late failure", {"MAX_PAGES": 500}),
            ]:
                engine.recognize.reset_mock()
                engine.recognize.side_effect = [
                    [line],
                    OCRError("synthetic failure") if name == "late failure" else [line],
                ]
                with (
                    self.subTest(name=name),
                    patch.multiple("citestash.pdf_extract", **changes),
                    self.assertLogs("citestash.revisions", level="WARNING"),
                    patch(
                        "citestash.pdf_extract._render", return_value=(b"png", (10, 10))
                    ) as render,
                    patch("citestash.pdf_extract.monotonic", side_effect=range(30)),
                ):
                    result = scan_root(
                        db,
                        self.root,
                        {".pdf": pdf_extractor(OCR(OLD, engine))},
                        max_bytes=16 * 1024 * 1024,
                    )
                    self.assertEqual(result.counts.failed, 1)
                    self.assertEqual(
                        db.execute(
                            "SELECT code FROM import_errors WHERE scan_id=?",
                            (result.scan_id,),
                        ).fetchone(),
                        ("PDFError" if name == "late failure" else "PDFLimitError",),
                    )
                    self.assertEqual(
                        db.execute("SELECT count(*) FROM versions").fetchone()[0], 1
                    )
                    self.assertEqual(
                        db.execute("SELECT current_version_id FROM sources").fetchone()[
                            0
                        ],
                        old["version_id"],
                    )
                    self.assertEqual(
                        fetch_passage(db, old["citation_id"])["body"], "retained"
                    )
                    self.assertFalse(search(db, "partial", history=True))
                    if name == "time":
                        self.assertEqual(engine.recognize.call_count, 1)
                    if name == "late failure":
                        self.assertEqual(
                            [c.args[1] for c in render.call_args_list], [2, 3]
                        )
                        self.assertEqual(engine.recognize.call_count, 2)

    def test_worker_rejects_allocation_above_memory_budget(self):
        probe = """
from citestash.pdf_worker import limit_memory, MEMORY_BYTES
job = limit_memory()
try:
    bytearray(MEMORY_BYTES + 1)
except MemoryError:
    print("bounded")
"""
        result = subprocess.run(
            [sys.executable, "-I", "-c", probe],
            cwd=self.base,
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )
        self.assertEqual(result.stdout.strip(), "bounded")

    def test_parser_limits_and_crash_never_publish_partial_evidence(self):
        self.file.write_bytes(pdf("retained"))
        self.run_cli("import", str(self.root))
        self.file.write_bytes(pdf("partial", "x" * 2000))
        with open_vault(self.vault) as db:
            [old] = search(db, "retained")
            for message, guard in [
                ("time limit", patch("citestash.pdf_extract.MAX_PARSE_SECONDS", 0)),
                ("output limit", patch("citestash.pdf_worker.MAX_OUTPUT", 100)),
                (
                    "memory limit",
                    patch(
                        "citestash.pdf_extract.subprocess.run",
                        return_value=subprocess.CompletedProcess(
                            [], pdf_worker.MEMORY_LIMIT
                        ),
                    ),
                ),
                (
                    "parser failed",
                    patch(
                        "citestash.pdf_extract.subprocess.run",
                        return_value=subprocess.CompletedProcess([], -1, b"partial"),
                    ),
                ),
            ]:
                errors = []
                with (
                    self.subTest(message=message),
                    guard,
                    self.assertLogs("citestash.revisions", level="WARNING"),
                ):
                    result = scan_root(
                        db,
                        self.root,
                        {".pdf": pdf_extractor(OCR(OLD, None))},
                        max_bytes=16 * 1024 * 1024,
                        report=lambda status, path, reason, log=errors: log.append(
                            str(reason)
                        ),
                    )
                    self.assertFalse(result.complete)
                    self.assertEqual(result.counts.failed, 1)
                    self.assertIn(message, errors[0])
                    self.assertEqual(
                        db.execute("SELECT count(*) FROM versions").fetchone()[0], 1
                    )
                    self.assertEqual(
                        fetch_passage(db, old["citation_id"])["body"], "retained"
                    )
                    self.assertFalse(search(db, "partial", history=True))
        retry = self.run_cli("import", str(self.root))
        self.assertIn("updated=1", retry.stdout)

    def test_renderer_pixel_guard_and_timeout(self):
        data = pdf("")
        with self.assertRaisesRegex(PDFLimitError, "pixel limit"):
            _render(data, 1, 1, 1, 100, 10)
        with (
            patch(
                "citestash.pdf_extract.subprocess.run",
                side_effect=subprocess.TimeoutExpired("render", 1),
            ),
            self.assertRaisesRegex(PDFLimitError, "time budget"),
        ):
            _render(data, 1, 1, 1, 1000, 1)
