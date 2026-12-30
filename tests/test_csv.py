import csv
import json
import unittest
from codecs import BOM_UTF8
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from citestash.csv_extract import CSV_EXTRACTORS, TARGET_CHARS
from citestash.scans import scan_root
from citestash.vault import open_vault


class CSVTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = base / "inputs"
        self.root.mkdir()
        self.db = self.enterContext(open_vault(base / "vault"))

    def scan(self):
        return scan_root(self.db, self.root, CSV_EXTRACTORS, max_bytes=2_000_000)

    def passages(self, name):
        return self.db.execute(
            """SELECT p.version_id, p.id, p.body, p.locator FROM sources s
               JOIN passages p ON p.version_id=s.current_version_id
               WHERE s.relative_path=? ORDER BY p.ordinal""",
            (name,),
        ).fetchall()

    def test_each_range_reconstructs_exact_header_and_logical_records(self):
        fixtures = {}
        for bom in (b"", BOM_UTF8):
            for eol in ("\n", "\r\n"):
                path = self.root / f"rows{len(fixtures)}.CSV"
                records = [
                    f'id,"note, text","user{eol}name"{eol}',
                    f'1,"first{eol}second","Café"{eol}',
                    f'2,"said ""hello""",東京{eol}',
                    '3,"' + "x" * (TARGET_CHARS + 1) + f'{eol}more",Alice{eol}',
                    f"4,,Bob{eol}",
                    '5,"=1+2","last"',
                ]
                path.write_bytes(bom + "".join(records).encode())
                fixtures[path] = (bom, records)

        result = self.scan()
        self.assertTrue(result.complete)
        self.assertEqual(result.seen, len(fixtures))
        for path, (bom, records) in fixtures.items():
            with self.subTest(name=path.name):
                self.assertEqual(path.read_bytes(), bom + "".join(records).encode())
                rows = self.passages(path.name)
                self.assertEqual(len(rows), 3)
                expected = list(csv.reader(StringIO("".join(records), newline="")))
                ranges = []
                for _, _, body, locator in rows:
                    loc = json.loads(locator)
                    self.assertEqual(loc["type"], "rows")
                    self.assertEqual(loc["columns"], expected[0])
                    start, end = loc["start"], loc["end"]
                    ranges.append((start, end))
                    self.assertEqual(
                        body, records[0] + "".join(records[start - 1 : end])
                    )
                    self.assertEqual(
                        list(csv.reader(StringIO(body, newline=""))),
                        [expected[0], *expected[start - 1 : end]],
                    )
                self.assertEqual(ranges, [(2, 3), (4, 4), (5, 6)])

    def test_empty_bom_only_and_header_only(self):
        for name, data in {
            "empty.csv": b"",
            "bom.csv": BOM_UTF8,
            "header.csv": b"id,name",
        }.items():
            (self.root / name).write_bytes(data)
        self.assertTrue(self.scan().complete)
        self.assertTrue(self.scan().complete)
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM versions").fetchone(), (3,)
        )
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM passages").fetchone(), (0,)
        )

    def test_duplicate_and_empty_column_labels_preserve_positions(self):
        path = self.root / "labels.csv"
        path.write_bytes(b"value,,value\nleft,,right\n")
        self.assertTrue(self.scan().complete)
        [(_, _, body, locator)] = self.passages(path.name)
        self.assertEqual(json.loads(locator)["columns"], ["value", "", "value"])
        self.assertEqual(body.encode(), path.read_bytes())

    def test_invalid_files_are_logged_and_skipped_without_partial_passages(self):
        bad = {
            "unterminated.csv": b'id,name\n1,"secret\n',
            "after-quote.csv": b'id,name\n1,"secret"x\n',
            "bare-quote.csv": b'id,name\n1,sec"ret\n',
            "short.csv": b"id,name\n1\n",
            "wide.csv": b"id,name\n1,secret,extra\n",
            "blank.csv": b"id,name\n\n",
            "null.csv": b"id,name\n1,\x00\n",
            "encoding.csv": BOM_UTF8 + b"id,name\n1,secret\xff",
            "utf16.csv": "id,name\n1,secret".encode("utf-16"),
        }
        for name, data in bad.items():
            (self.root / name).write_bytes(data)
        (self.root / "valid.csv").write_bytes(b"id,name\n1,Ada\n")
        with self.assertLogs("citestash.revisions") as logs:
            result = self.scan()
        self.assertFalse(result.complete)
        self.assertEqual(result.errors, len(bad))
        self.assertNotIn("secret", str(logs.output))
        errors = self.db.execute(
            "SELECT relative_path, code, diagnostic FROM import_errors WHERE scan_id=?",
            (result.scan_id,),
        ).fetchall()
        self.assertEqual({name for name, _, _ in errors}, set(bad))
        for name, code, diagnostic in errors:
            expected = (
                "UnicodeDecodeError"
                if name in {"encoding.csv", "utf16.csv"}
                else "MalformedCSVError"
            )
            self.assertEqual(code, expected)
            self.assertNotIn("secret", diagnostic)
        self.assertEqual(len(self.passages("valid.csv")), 1)
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM versions").fetchone(), (1,)
        )
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM passages").fetchone(), (1,)
        )

    def test_late_error_preserves_old_citation_and_retry_succeeds(self):
        path = self.root / "edit.csv"
        path.write_bytes(b"id,name\n1,original\n")
        self.assertTrue(self.scan().complete)
        saved = self.passages(path.name)
        self.assertEqual(len(saved), 1)
        path.write_bytes(b"id,name\n" + b"1,partial\n" * 500 + b'2,"unfinished')
        with self.assertLogs("citestash.revisions"):
            self.assertEqual(self.scan().errors, 1)
        self.assertEqual(self.passages(path.name), saved)
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM passage_fts WHERE passage_fts MATCH 'partial'"
            ).fetchone(),
            (0,),
        )
        path.write_bytes(b"id,name\n1,recovered\n")
        self.assertTrue(self.scan().complete)
        self.assertNotEqual(self.passages(path.name)[0][0], saved[0][0])
        self.assertEqual(
            self.db.execute(
                "SELECT version_id, id, body, locator FROM passages WHERE version_id=? AND id=?",
                saved[0][:2],
            ).fetchall(),
            saved,
        )
