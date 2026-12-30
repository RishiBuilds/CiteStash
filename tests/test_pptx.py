import json
import subprocess
import sysconfig
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from citestash.office import MAX_XML
from citestash.pptx_extract import CorruptPPTXError, UnsafePPTXError, extract_pptx
from citestash.search import fetch_passage
from citestash.vault import open_vault

PKG = "http://schemas.openxmlformats.org/package/2006"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS = f'''xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
         xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="{R}"'''


def paragraph(text):
    return f"<a:p><a:r><a:t>{text}</a:t></a:r></a:p>"


def shape(text):
    return f"<p:sp><p:txBody>{paragraph(text)}</p:txBody></p:sp>"


def slide(content, show="1"):
    return f'<p:sld {NS} show="{show}"><p:cSld><p:spTree>{content}</p:spTree></p:cSld></p:sld>'


def deck(*, target="slides/slide1.xml", mode="Internal", extra=None):
    # Presentation order, numeric IDs, relationship order and ZIP order differ.
    grouped = f"<p:grpSp>{shape('marker first')}<p:grpSp>{shape('nested')}</p:grpSp></p:grpSp>"
    table = f"""<p:graphicFrame><a:graphic><a:graphicData><a:tbl><a:tr>
        <a:tc><a:txBody>{paragraph("left")}</a:txBody></a:tc>
        <a:tc><a:txBody>{paragraph("right")}</a:txBody></a:tc>
        </a:tr></a:tbl></a:graphicData></a:graphic></p:graphicFrame>"""
    parts = {
        "ppt/slides/slide1.xml": slide(shape("marker last"), "false"),
        "ppt/slides/slide2.xml": slide(""),
        "ppt/slides/slide9.xml": slide(grouped + table),
        "ppt/slides/slide3.xml": slide(shape("orphan")),
        "ppt/notesSlides/notesSlide1.xml": f"<p:notes {NS}><p:cSld><p:spTree>{shape('private')}</p:spTree></p:cSld></p:notes>",
        "ppt/slides/_rels/slide9.xml.rels": f"""<Relationships xmlns="{PKG}/relationships">
            <Relationship Id="rId1" Type="{R}/notesSlide" Target="../notesSlides/notesSlide1.xml"/>
            </Relationships>""",
        "ppt/_rels/presentation.xml.rels": f"""<Relationships xmlns="{PKG}/relationships">
            <Relationship Id="rId5" Type="{R}/slide" Target="slides/slide2.xml"/>
            <Relationship Id="rId8" Type="{R}/slide" Target="{target}" TargetMode="{mode}"/>
            <Relationship Id="rId2" Type="{R}/slide" Target="/ppt/slides/slide9.xml"/>
            </Relationships>""",
        "ppt/presentation.xml": f"""<p:presentation {NS}><p:sldIdLst>
            <p:sldId id="300" r:id="rId2"/><p:sldId id="256" r:id="rId5"/>
            <p:sldId id="280" r:id="rId8"/></p:sldIdLst></p:presentation>""",
        "_rels/.rels": f"""<Relationships xmlns="{PKG}/relationships">
            <Relationship Id="rId1" Type="{R}/officeDocument" Target="ppt/presentation.xml"/>
            </Relationships>""",
        "[Content_Types].xml": f"""<Types xmlns="{PKG}/content-types">
            <Default Extension="xml" ContentType="application/xml"/>
            <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
            <Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>
            </Types>""",
    }
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        for name, value in (parts | (extra or {})).items():
            archive.writestr(name, value)
    return buffer.getvalue()


class PPTXTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = self.base / "Research"
        self.root.mkdir()
        self.file = self.root / "deck.PPTX"
        self.vault = self.base / "vault"

    def cli(self, *args, status=0):
        command = Path(sysconfig.get_path("scripts")) / "citestash"
        result = subprocess.run(
            [str(command), *args, "--vault", str(self.vault)],
            cwd=self.base,
            capture_output=True,
            encoding="utf-8",
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, status, result.stderr)
        return result

    def test_order_grouped_text_table_and_hidden_citations(self):
        original = deck()
        self.file.write_bytes(original)
        self.cli("import", str(self.root))
        hits = json.loads(self.cli("search", "marker", "--json").stdout)
        self.assertEqual(len(hits), 2)
        plain = self.cli("search", "marker").stdout
        expected = {1: "marker first\nnested\nleft\nright", 3: "marker last"}
        with open_vault(self.vault, read_only=True) as db:
            self.assertEqual(
                [
                    row[0]
                    for row in db.execute("SELECT body FROM passages ORDER BY ordinal")
                ],
                list(expected.values()),
            )
            for hit in hits:
                n = hit["locator"]["slide"]
                self.assertEqual(
                    hit["locator"], {"type": "slide", "slide": n, "hidden": n == 3}
                )
                label = f"Research/deck.PPTX · v1 · slide {n}" + (
                    " [hidden]" if n == 3 else ""
                )
                self.assertEqual(hit["citation"], label)
                self.assertIn(label, plain)
                saved = fetch_passage(db, hit["citation_id"])
                self.assertEqual(saved["body"], expected.pop(n))
                self.assertEqual(saved["citation"], label)
        self.assertFalse(expected)
        self.assertEqual(self.file.read_bytes(), original)
        self.assertIn("unchanged=1", self.cli("import", str(self.root)).stdout)

    def test_broken_slide_reference_rolls_back_and_preserves_history(self):
        self.file.write_bytes(deck())
        self.cli("import", str(self.root))
        [old] = json.loads(self.cli("search", "last", "--json").stdout)
        self.file.write_bytes(deck(target="slides/absent.xml"))
        (self.root / "valid.txt").write_text("valid", encoding="utf-8")
        result = self.cli("import", str(self.root), status=1)
        self.assertIn("failed=1", result.stdout)
        self.assertIn("added=1", result.stdout)
        self.assertIn("slide reference", result.stderr)
        with open_vault(self.vault, read_only=True) as db:
            self.assertEqual(
                db.execute("SELECT code FROM import_errors").fetchall(),
                [("CorruptPPTXError",)],
            )
            self.assertEqual(
                db.execute(
                    "SELECT count(*) FROM passages WHERE method='pptx'"
                ).fetchone()[0],
                2,
            )
            self.assertEqual(
                fetch_passage(db, old["citation_id"])["body"], "marker last"
            )

    def test_invalid_relationships_and_shared_package_checks(self):
        for options in (
            {"target": "../escape.xml"},
            {"mode": "External"},
            {"target": "https://invalid.example/slide.xml"},
            {"extra": {"../bad.xml": "<x/>"}},
            {"extra": {"ppt/notesSlides/notesSlide1.xml": "<!DOCTYPE x><x/>"}},
            {"extra": {"ppt/big.xml": b"x" * (MAX_XML + 1)}},
        ):
            with self.subTest(keys=list(options)), self.assertRaises(UnsafePPTXError):
                list(extract_pptx(deck(**options)))
        for data in (
            b"broken",
            deck(target="slides/slide9.xml"),
            deck(extra={"ppt/slides/slide1.xml": "<bad>"}),
        ):
            with self.assertRaises(CorruptPPTXError):
                list(extract_pptx(data))
