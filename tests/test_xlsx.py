import json
import subprocess
import sysconfig
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook
from openpyxl.worksheet.table import Table

from citestash.office import MAX_XML
from citestash.search import fetch_passage
from citestash.vault import open_vault
from citestash.xlsx_extract import UnsafeXLSXError, extract_xlsx

X = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006"


def workbook(*, extra=None, target="worksheets/sheet9.xml", mac=False):
    parts = {
        "[Content_Types].xml": f"""<Types xmlns="{PKG}/content-types">
        <Default Extension="xml" ContentType="application/xml"/>
        <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
        <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
        </Types>""",
        "_rels/.rels": f"""<Relationships xmlns="{PKG}/relationships">
        <Relationship Id="r" Type="{R}/officeDocument" Target="xl/workbook.xml"/></Relationships>""",
        "xl/worksheets/sheet1.xml": f"""<worksheet xmlns="{X}"><sheetData>
        <row r="2"><c r="C2" t="inlineStr"><is><t>Archive</t></is></c></row></sheetData></worksheet>""",
        "xl/_rels/workbook.xml.rels": f"""<Relationships xmlns="{PKG}/relationships">
        <Relationship Id="archive" Type="{R}/worksheet" Target="/xl/worksheets/sheet1.xml"/>
        <Relationship Id="s" Type="{R}/sharedStrings" Target="labels.xml"/>
        <Relationship Id="main" Type="{R}/worksheet" Target="{target}"/>
        <Relationship Id="fmt" Type="{R}/styles" Target="formats.xml"/></Relationships>""",
        "xl/workbook.xml": f"""<workbook xmlns="{X}" xmlns:r="{R}"><workbookPr date1904="{int(mac)}"/>
        <sheets><sheet name="O'Brien Report" sheetId="87" r:id="main"/>
        <sheet name="Older" sheetId="2" state="veryHidden" r:id="archive"/></sheets></workbook>""",
        "xl/labels.xml": f"""<sst xmlns="{X}"><si><r><t>Start</t></r><r><t>Date</t></r>
        <rPh sb="0" eb="1"><t>ignore</t></rPh></si><si><t>Growth</t></si></sst>""",
        "xl/formats.xml": f"""<styleSheet xmlns="{X}"><numFmts><numFmt numFmtId="164" formatCode="yyyy-mm-dd"/></numFmts>
        <cellXfs><xf numFmtId="0"/><xf numFmtId="164"/><xf numFmtId="10"/></cellXfs></styleSheet>""",
        "xl/worksheets/sheet9.xml": f"""<worksheet xmlns="{X}">
        <cols><col min="3" max="3" hidden="1"/></cols>
        <sheetData>
        <row r="1"><c r="A1" t="inlineStr"><is><t>Overview</t></is></c><c r="B1"/></row>
        <row r="4"><c r="B4" t="s"><v>0</v></c><c r="C4" t="s"><v>1</v></c>
        <c r="D4" t="inlineStr"><is><r><t>Ac</t></r><r><t>tive</t></r></is></c>
        <c r="E4" t="inlineStr"><is><t>Fault</t></is></c></row>
        <row r="5" hidden="true"><c r="B5" s="1"><v>45292</v></c>
        <c r="C5" s="2"><f>1/2</f><v>0.125</v></c>
        <c r="D5" t="b"><v>1</v></c><c r="E5" t="e"><v>#DIV/0!</v></c></row>
        <row r="6"><c r="B6" s="1"><v>0</v></c><c r="C6"><f>SUM(C5,7)</f><v/></c>
        <c r="D6" t="b"><v>0</v></c><c r="E6" t="e"><f>1/0</f><v>#DIV/0!</v></c></row>
        </sheetData><mergeCells><mergeCell ref="A1:E1"/></mergeCells></worksheet>""",
    }
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        for key, value in (parts | (extra or {})).items():
            archive.writestr(key, value)
    return buffer.getvalue()


class XLSXTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = self.base / "Research"
        self.root.mkdir()
        self.file = self.root / "data.XLSX"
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

    def test_cited_values_order_and_visibility(self):
        original = workbook()
        self.file.write_bytes(original)
        self.cli("import", str(self.root))
        [hit] = json.loads(self.cli("search", "Growth TRUE", "--json").stdout)
        self.assertIn("'O''Brien Report'!B5:E5", hit["citation"])
        self.assertIn("hidden row", hit["citation"])
        self.assertIn("hidden column", hit["citation"])
        self.assertIn("inferred headers", hit["citation"])
        self.assertIn(
            "'Older'!C2:C2 [very hidden sheet]", self.cli("search", "Archive").stdout
        )
        with open_vault(self.vault, read_only=True) as db:
            rows = db.execute(
                "SELECT locator,body FROM passages ORDER BY ordinal"
            ).fetchall()
            self.assertEqual(
                [json.loads(loc)["range"] for loc, _ in rows],
                ["A1:E1", "B4:E4", "B5:E5", "B6:E6", "C2:C2"],
            )
            self.assertEqual(rows[0][1], "A1: Overview")
            self.assertEqual(json.loads(rows[-1][0])["sheet"], "Older")
            saved = fetch_passage(db, hit["citation_id"])
            self.assertEqual(saved["locator"], hit["locator"])
            self.assertEqual(
                saved["body"],
                "B5 (B4 StartDate): 2024-01-01 (serial 45292)\nC5 (C4 Growth): formula =1/2 [cached value: 12.5% (raw 0.125)]\nD5 (D4 Active): TRUE\nE5 (E4 Fault): error #DIV/0!",
            )
            self.assertIn("formula =SUM(C5,7) [no cached value]", rows[3][1])
            self.assertIn("D6 (D4 Active): FALSE", rows[3][1])
            self.assertIn("formula =1/0 [cached value: error #DIV/0!]", rows[3][1])
        self.assertEqual(self.file.read_bytes(), original)
        self.assertIn("unchanged=1", self.cli("import", str(self.root)).stdout)

    def test_declared_table_and_filter_override_earlier_text(self):
        book = Workbook()
        sheet = book.active
        sheet.append(["First", "Title"])
        sheet.append(["More", "Text"])
        sheet.append(["Product", "Units"])
        sheet.append(["Pencils", 4])
        sheet.add_table(Table(displayName="Sales", ref="A3:B4"))
        other = book.create_sheet("Filtered")
        other.sheet_state = "hidden"
        other["D7"] = "Amount"
        other["D8"] = 0.42
        other["D8"].number_format = "0.0%"
        other.auto_filter.ref = "D7:D8"
        other.row_dimensions[7].hidden = True
        stream = BytesIO()
        book.save(stream)
        items = list(extract_xlsx(stream.getvalue()))
        self.assertEqual(items[3].locator["headers"], {"A3": "Product", "B3": "Units"})
        self.assertFalse(items[3].locator["inferred_headers"])
        self.assertEqual(items[-1].body, "D8 (D7 Amount): 42% (raw 0.42)")
        self.assertEqual(
            items[-1].locator["hidden"], ["hidden sheet", "hidden header row"]
        )

    def test_separate_header_blocks_and_sparse_merged_cells(self):
        book = Workbook()
        sheet = book.active
        sheet.append(["Town", "Count"])
        sheet.append(["Bath", 3])
        sheet["A7"] = "Code"
        sheet["B7"] = "Weight"
        sheet["A8"] = "X"
        sheet["B8"] = 5
        sheet.merge_cells("D8:E9")
        sheet["D8"] = "Note"
        sheet.row_dimensions[9].hidden = True
        sheet["XFD1048576"] = 123
        stream = BytesIO()
        book.save(stream)
        rows = {p.locator["range"]: p for p in extract_xlsx(stream.getvalue())}
        self.assertEqual(
            rows["A2:B2"].locator["headers"], {"A1": "Town", "B1": "Count"}
        )
        self.assertEqual(
            rows["A8:B8"].locator["headers"], {"A7": "Code", "B7": "Weight"}
        )
        self.assertEqual(rows["D8:E9"].locator["hidden"], ["hidden row"])
        self.assertEqual(rows["D8:E9"].body, "D8: Note")
        self.assertEqual(rows["XFD1048576:XFD1048576"].body, "XFD1048576: 123")

    def test_date_systems_and_shared_formulas(self):
        self.assertIn("1904-01-01", list(extract_xlsx(workbook(mac=True)))[3].body)
        xml = f"""<worksheet xmlns="{X}"><sheetData>
        <row r="1"><c r="A1" s="1"><v>60</v></c><c r="B1"><f t="shared" ref="B1:B2" si="0">A1+1</f><v>0</v></c></row>
        <row r="2"><c r="B2"><f t="shared" si="0"/><v>99</v></c></row></sheetData></worksheet>"""
        first, second, _ = extract_xlsx(
            workbook(extra={"xl/worksheets/sheet9.xml": xml})
        )
        self.assertIn("Excel leap-year anomaly", first.body)
        self.assertIn("formula =A1+1 [cached value: 0]", first.body)
        self.assertIn("formula =A2+1 [cached value: 99]", second.body)

    def test_unsafe_parts_and_bad_relationships_preserve_old_evidence(self):
        for data in (
            workbook(target="https://invalid.example/sheet.xml"),
            workbook(target="../bad.xml"),
            workbook(extra={"xl/comments.xml": "<!DOCTYPE x><x/>"}),
            workbook(extra={"xl/large.xml": b"x" * (MAX_XML + 1)}),
        ):
            with self.assertRaises(UnsafeXLSXError):
                list(extract_xlsx(data))
        self.file.write_bytes(workbook())
        self.cli("import", str(self.root))
        [old] = json.loads(self.cli("search", "Overview", "--json").stdout)
        self.file.write_bytes(workbook(target="worksheets/missing.xml"))
        (self.root / "other.txt").write_bytes(b"valid")
        result = self.cli("import", str(self.root), status=1)
        self.assertIn("failed=1", result.stdout)
        self.assertIn("added=1", result.stdout)
        with open_vault(self.vault, read_only=True) as db:
            self.assertEqual(
                db.execute("SELECT code FROM import_errors").fetchall(),
                [("CorruptXLSXError",)],
            )
            self.assertEqual(
                fetch_passage(db, old["citation_id"])["body"], "A1: Overview"
            )
