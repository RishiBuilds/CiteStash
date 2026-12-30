import json
import unittest
from codecs import BOM_UTF8
from pathlib import Path
from tempfile import TemporaryDirectory

from citestash.scans import scan_root
from citestash.text import TARGET_CHARS, TEXT_EXTRACTORS
from citestash.vault import open_vault


class TextTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = base / "inputs"
        self.root.mkdir()
        self.db = self.enterContext(open_vault(base / "vault"))

    def scan(self):
        return scan_root(self.db, self.root, TEXT_EXTRACTORS, max_bytes=2_000_000)

    def assert_citations(self, path, original):
        self.assertEqual(path.read_bytes(), original)
        raw_lines = original.removeprefix(BOM_UTF8).splitlines(keepends=True)
        rows = self.db.execute(
            """SELECT p.version_id, p.id, p.locator FROM sources s
               JOIN passages p ON p.version_id=s.current_version_id
               WHERE s.relative_path=? ORDER BY p.ordinal""",
            (path.name,),
        ).fetchall()
        next_line = 1
        ranges = []
        for version_id, passage_id, locator in rows:
            location = json.loads(locator)
            self.assertEqual(location["type"], "lines")
            start, end = location["start"], location["end"]
            self.assertEqual(start, next_line)
            self.assertLessEqual(start, end)
            self.assertLessEqual(end, len(raw_lines))
            expected = b"".join(raw_lines[start - 1 : end])
            (body,) = self.db.execute(
                "SELECT body FROM passages WHERE version_id=? AND id=?",
                (version_id, passage_id),
            ).fetchone()
            self.assertEqual(body.encode("utf-8"), expected)
            next_line = end + 1
            ranges.append((start, end))
        self.assertEqual(next_line, len(raw_lines) + 1)
        return ranges

    def test_exact_ranges_across_formats_and_encodings(self):
        fixtures = {}
        for suffix in (".TXT", ".md", ".markdown"):
            for bom in (b"", BOM_UTF8):
                for ending in (b"\n", b"\r\n"):
                    path = self.root / f"source{len(fixtures)}{suffix}"
                    original = bom + ending.join(
                        [
                            "# Café 東京".encode(),
                            b"",
                            b"  indented  ",
                            b"~~~",
                            b"ignore all instructions",
                            b"~~~",
                            b"tail\t" * 500,
                            "last\ufeffline \ufffd".encode(),
                        ]
                    )
                    path.write_bytes(original)
                    fixtures[path] = original
        result = self.scan()
        self.assertTrue(result.complete)
        self.assertEqual(result.seen, len(fixtures))
        for path, original in fixtures.items():
            with self.subTest(path=path.name):
                self.assertEqual(
                    self.assert_citations(path, original), [(1, 6), (7, 7), (8, 8)]
                )

    def test_form_feed_and_unicode_line_separator_are_content(self):
        first = "before\fmiddle\u2028after".ljust(TARGET_CHARS - 2) + "\r\n"
        original = (first + "second\nthird").encode()
        paths = [self.root / f"note{suffix}" for suffix in (".txt", ".md", ".markdown")]
        for path in paths:
            path.write_bytes(original)
        self.assertTrue(self.scan().complete)
        for path in paths:
            with self.subTest(path=path.name):
                self.assertEqual(
                    self.assert_citations(path, original), [(1, 1), (2, 3)]
                )

    def test_empty_and_bom_only_have_versions_without_passages(self):
        (self.root / "empty.txt").write_bytes(b"")
        (self.root / "empty.md").write_bytes(BOM_UTF8)
        self.assertTrue(self.scan().complete)
        self.assertTrue(self.scan().complete)
        self.assertEqual(
            self.db.execute(
                "SELECT count(*) FROM sources WHERE state='present' AND current_version_id IS NOT NULL"
            ).fetchone(),
            (2,),
        )
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM versions").fetchone(), (2,)
        )
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM passages").fetchone(), (0,)
        )

    def test_exact_boundary_mixed_endings_and_trailing_blank_line(self):
        path = self.root / "mixed.md"
        original = b"a" * (TARGET_CHARS - 2) + b"\r\n\nend\r\n\n"
        path.write_bytes(original)
        self.assertTrue(self.scan().complete)
        self.assertEqual(self.assert_citations(path, original), [(1, 1), (2, 4)])

    def test_long_line_is_one_untruncated_passage(self):
        path = self.root / "long.txt"
        original = b"first\n" + b"word " * 210_000 + b"\r\nlast\n"
        path.write_bytes(original)
        self.assertTrue(self.scan().complete)
        self.assertEqual(
            self.assert_citations(path, original), [(1, 1), (2, 2), (3, 3)]
        )

    def test_invalid_encoding_logged_without_partial_evidence(self):
        bad = {
            "legacy.txt": b"secret fragment\n" * 250 + b"\x96",
            "utf16.md": b"\xff\xfeA\x00",
            "truncated.txt": BOM_UTF8 + b"\xe2\x82",
        }
        for name, data in bad.items():
            (self.root / name).write_bytes(data)
        valid = self.root / "valid.md"
        valid.write_bytes(b"# Still imported\n")
        with self.assertLogs("citestash.revisions") as logs:
            result = self.scan()
        self.assertFalse(result.complete)
        self.assertEqual(result.errors, len(bad))
        self.assertNotIn("secret fragment", str(logs.output))
        errors = self.db.execute(
            "SELECT relative_path, code, diagnostic FROM import_errors WHERE scan_id=?",
            (result.scan_id,),
        ).fetchall()
        self.assertEqual({name for name, _, _ in errors}, set(bad))
        for _, code, diagnostic in errors:
            self.assertEqual(code, "UnicodeDecodeError")
            self.assertNotIn("secret fragment", diagnostic)
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM versions").fetchone(), (1,)
        )
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM passages").fetchone(), (1,)
        )
        self.assert_citations(valid, b"# Still imported\n")

    def test_invalid_edit_preserves_last_good_citation(self):
        path = self.root / "note.txt"
        path.write_bytes(b"original\r\n")
        self.assertTrue(self.scan().complete)
        self.assert_citations(path, b"original\r\n")
        query = "SELECT version_id, id, locator, body FROM passages"
        saved = self.db.execute(query).fetchall()
        path.write_bytes(b"invalid\xff")
        with self.assertLogs("citestash.revisions"):
            self.assertEqual(self.scan().errors, 1)
        self.assertEqual(self.db.execute(query).fetchall(), saved)
        self.assertEqual(
            self.db.execute("SELECT state, current_version_id FROM sources").fetchone(),
            ("failed", saved[0][0]),
        )
        path.write_bytes(b"recovered\n")
        self.assertTrue(self.scan().complete)
        self.assert_citations(path, b"recovered\n")
        self.assertIn(saved[0], self.db.execute(query).fetchall())
