import json
import subprocess
import sysconfig
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from citestash.docx_extract import UnsafeDOCXError, extract_docx
from citestash.office import MAX_XML
from citestash.search import fetch_passage
from citestash.vault import open_vault

NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006"
STYLES = f"""<w:styles xmlns:w="{NS}">
  <w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/></w:style>
  <w:style w:type="paragraph" w:styleId="Second"><w:pPr><w:outlineLvl w:val="1"/></w:pPr></w:style>
  <w:style w:type="paragraph" w:styleId="Derived"><w:basedOn w:val="Second"/></w:style>
</w:styles>"""


def docx(body, extra=None):
    parts = {
        "[Content_Types].xml": f"""<Types xmlns="{PKG}/content-types">
        <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
        <Default Extension="xml" ContentType="application/xml"/>
        <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
        <Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
        </Types>""",
        "_rels/.rels": f"""<Relationships xmlns="{PKG}/relationships">
        <Relationship Id="rId1" Type="{REL}/officeDocument" Target="word/document.xml"/>
        </Relationships>""",
        "word/_rels/document.xml.rels": f"""<Relationships xmlns="{PKG}/relationships">
        <Relationship Id="rId2" Type="{REL}/styles" Target="styles.xml"/>
        </Relationships>""",
        "word/document.xml": f'<w:document xmlns:w="{NS}"><w:body>{body}</w:body></w:document>',
        "word/styles.xml": STYLES,
    }
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        for name, value in (parts | (extra or {})).items():
            archive.writestr(name, value)
    return buffer.getvalue()


def p(text, style=None):
    props = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return f"<w:p>{props}<w:r><w:t>{text}</w:t></w:r></w:p>"


class DOCXTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = self.base / "Research"
        self.root.mkdir()
        self.vault = self.base / "vault"
        self.file = self.root / "report.DOCX"

    def cli(self, *args, status=0):
        result = subprocess.run(
            [
                str(Path(sysconfig.get_path("scripts")) / "citestash"),
                *args,
                "--vault",
                str(self.vault),
            ],
            cwd=self.base,
            capture_output=True,
            encoding="utf-8",
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, status, result.stderr)
        return result

    def test_citations_in_document_order(self):
        body = (
            p("marker intro")
            + p("marker Alpha", "Heading1")
            + "<w:p/>"
            + p("marker Beta", "Derived")
        )
        body += f"""<w:tbl><w:tr><w:tc>{p("marker left")}
        <w:tbl><w:tr><w:tc>{p("marker nested")}</w:tc></w:tr></w:tbl>
        {p("marker below")}</w:tc><w:tc>{p("marker right")}</w:tc></w:tr></w:tbl>"""
        body += p("marker next", "Heading1") + p("marker end")
        original = docx(body)
        self.file.write_bytes(original)
        self.cli("import", str(self.root))
        hits = json.loads(self.cli("search", "marker", "--json").stdout)
        self.assertEqual(len(hits), 9)
        by_number = {hit["locator"]["paragraph"]: hit for hit in hits}
        self.assertEqual(sorted(by_number), [1, 2, 4, 5, 6, 7, 8, 9, 10])
        with open_vault(self.vault, read_only=True) as db:
            for number, suffix in enumerate(
                [
                    "intro",
                    "Alpha",
                    None,
                    "Beta",
                    "left",
                    "nested",
                    "below",
                    "right",
                    "next",
                    "end",
                ],
                1,
            ):
                if suffix is None:
                    continue
                hit = by_number[number]
                headings = {1: [], 2: ["marker Alpha"]}.get(
                    number,
                    ["marker Alpha", "marker Beta"] if number < 9 else ["marker next"],
                )
                expected = {
                    "type": "paragraph",
                    "paragraph": number,
                    "headings": headings,
                }
                self.assertEqual(hit["locator"], expected)
                label = " · ".join(
                    ["Research/report.DOCX", "v1", *headings, f"paragraph {number}"]
                )
                self.assertEqual(hit["citation"], label)
                saved = fetch_passage(db, hit["citation_id"])
                self.assertEqual(saved["body"], "marker " + suffix)
                self.assertEqual(saved["locator"], expected)
        self.assertEqual(self.file.read_bytes(), original)
        self.assertIn("unchanged=1", self.cli("import", str(self.root)).stdout)

    def test_block_and_inline_content_controls_preserve_line_breaks(self):
        body = (
            p("Scope", "Heading1")
            + """
        <w:sdt><w:sdtPr><w:alias w:val="ignored"/></w:sdtPr><w:sdtContent>
        <w:p><w:r><w:t>Alpha</w:t><w:br/></w:r>
        <w:sdt><w:sdtContent><w:r><w:t>Beta</w:t><w:cr/><w:t>Gamma</w:t></w:r>
        </w:sdtContent></w:sdt></w:p></w:sdtContent></w:sdt>"""
            + p("After")
        )
        _, controlled, after = extract_docx(docx(body))
        self.assertEqual(controlled.body, "Alpha\nBeta\nGamma")
        self.assertEqual(
            controlled.locator,
            {"type": "paragraph", "paragraph": 2, "headings": ["Scope"]},
        )
        self.assertEqual(after.locator["paragraph"], 3)

    def test_main_story_and_changes(self):
        sidecars = {
            f"word/{name}.xml": f'<w:part xmlns:w="{NS}">{p("excluded")}</w:part>'
            for name in ("header1", "footer1", "comments", "footnotes", "endnotes")
        }
        body = """<w:p><w:r><w:t>kept</w:t><w:tab/></w:r>
        <w:del><w:r><w:delText>deleted</w:delText></w:r></w:del>
        <w:ins><w:r><w:t>inserted</w:t></w:r></w:ins>
        <w:moveFrom><w:r><w:t>old</w:t></w:r></w:moveFrom>
        <w:moveTo><w:r><w:br/><w:t>moved</w:t></w:r></w:moveTo>
        <w:r><w:instrText>ignored</w:instrText></w:r></w:p>
        <w:tbl><w:tr><w:trPr><w:del/></w:trPr><w:tc><w:p><w:r><w:t>deleted row</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"""
        [item] = extract_docx(docx(body, sidecars))
        self.assertEqual(item.body, "kept\tinserted\nmoved")

    def test_unsafe_packages(self):
        for extra in (
            {
                "word/document.xml": '<!DOCTYPE x [<!ENTITY e SYSTEM "file:///ignored">]><x>&e;</x>'
            },
            {"word/header1.xml": "<!DOCTYPE x><x/>"},
            {"../escape.xml": "<x/>"},
            {"word/deep.xml": "<x>" * 100 + "</x>" * 100},
            {"word/big.xml": b"x" * (MAX_XML + 1)},
            {"word/media/data.bin": b"0" * (32 * 1024 * 1024)},
        ):
            with (
                self.subTest(name=next(iter(extra))),
                self.assertRaises(UnsafeDOCXError),
            ):
                list(extract_docx(docx(p("marker"), extra)))

    def test_failures_logged_history_intact(self):
        self.file.write_bytes(docx(p("previous")))
        self.cli("import", str(self.root))
        [hit] = json.loads(self.cli("search", "previous", "--json").stdout)
        self.file.write_bytes(b"broken ZIP")
        (self.root / "encrypted.docx").write_bytes(
            bytes.fromhex("d0cf11e0a1b11ae1") + bytes(504)
        )

        flagged = bytearray(docx(p("secret")))
        flagged[6] |= 1
        flagged[flagged.index(b"PK\x01\x02") + 8] |= 1
        (self.root / "flagged.docx").write_bytes(flagged)
        (self.root / "bad.docx").write_bytes(docx("<w:p>"))
        (self.root / "unsafe.docx").write_bytes(
            docx(p("hidden"), {"word/comments.xml": "<!DOCTYPE x><x/>"})
        )
        (self.root / "good.docx").write_bytes(docx(p("available")))
        result = self.cli("import", str(self.root), status=1)
        self.assertIn("failed=5", result.stdout)
        self.assertIn("added=1", result.stdout)
        for message in ("encrypted", "corrupt", "unsafe DOCX XML"):
            self.assertIn(message, result.stderr)
        with open_vault(self.vault, read_only=True) as db:
            self.assertEqual(
                sorted(row[0] for row in db.execute("SELECT code FROM import_errors")),
                [
                    "CorruptDOCXError",
                    "CorruptDOCXError",
                    "EncryptedDOCXError",
                    "EncryptedDOCXError",
                    "UnsafeDOCXError",
                ],
            )
            self.assertEqual(fetch_passage(db, hit["citation_id"])["body"], "previous")
            self.assertEqual(
                db.execute("SELECT count(*) FROM versions").fetchone()[0], 2
            )
