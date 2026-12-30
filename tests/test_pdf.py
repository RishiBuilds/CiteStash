import json
import subprocess
import sysconfig
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from citestash.search import fetch_passage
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


class PDFTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = self.base / "Research"
        self.root.mkdir()
        self.vault = self.base / "private"
        self.file = self.root / "paper.PDF"

    def run_cli(self, *args, status=0):
        command = Path(sysconfig.get_path("scripts")) / "citestash"
        result = subprocess.run(
            [str(command), *args, "--vault", str(self.vault)],
            cwd=self.base,
            capture_output=True,
            encoding="utf-8",
            check=False,
            timeout=30,
        )
        self.assertEqual(result.returncode, status, result.stderr)
        return result

    def test_physical_pages_and_exact_citations(self):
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
