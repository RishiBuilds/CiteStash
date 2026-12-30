import os
import sqlite3
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock
from uuid import UUID

from citestash.hashing import extraction_fingerprint
from citestash.revisions import Passage, RevisionConflict, record_revision
from citestash.vault import open_vault


def profile(revision):
    return extraction_fingerprint(
        file_format="synthetic",
        extractor=revision,
        parsers={"demo": "1"},
        normalization=1,
        chunking=1,
        locator=1,
        settings={},
    )


def extract(data):
    return [Passage(data.decode("ascii"), {"type": "synthetic"}, "test")]


class RevisionTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        root = base / "inputs"
        root.mkdir()
        self.path = root / "fixture.txt"
        self.path.write_bytes(b"A")
        self.vault = base / "vault"
        self.db = self.enterContext(open_vault(self.vault))
        with self.db:
            self.db.execute(
                "INSERT INTO roots (canonical_path, alias) VALUES (?, 'test')",
                (str(root),),
            )
            self.db.execute(
                """INSERT INTO sources (root_id, relative_path, path_key)
                   VALUES (1, 'fixture.txt', 'fixture.txt')"""
            )

    def record(self, revision=1, parser=extract, db=None):
        with self.path.open("rb") as source:
            return record_revision(
                db or self.db, 1, source, profile(revision), parser, max_bytes=1024
            )

    def history(self):
        return self.db.execute(
            """SELECT v.id, p.id, v.sequence, v.reason, v.sha256, p.body
               FROM versions v JOIN passages p ON p.version_id = v.id
               ORDER BY v.sequence, p.ordinal"""
        ).fetchall()

    def current(self):
        return self.db.execute(
            "SELECT current_version_id, state FROM sources"
        ).fetchone()

    @unittest.skipUnless(os.name == "nt", "Windows short paths")
    def test_windows_short_root_alias(self):
        import ctypes

        root = self.path.parent
        buffer = ctypes.create_unicode_buffer(32768)
        length = ctypes.windll.kernel32.GetShortPathNameW(
            str(root), buffer, len(buffer)
        )
        self.assertTrue(0 < length < len(buffer))
        alias = Path(buffer.value)
        if alias == root.resolve(strict=True):
            self.skipTest("No short path alias available on this volume")
        self.path = alias / self.path.name
        self.assertEqual(self.record().outcome, "initial")

    def test_unchanged_skips_parser(self):
        first = self.record()
        parser = Mock(side_effect=AssertionError("unexpected extraction"))
        skipped = self.record(parser=parser)
        parser.assert_not_called()
        self.assertEqual(skipped.outcome, "skipped")
        self.assertEqual(skipped.version_id, first.version_id)
        self.assertEqual(len(self.history()), 1)

    def test_changed_content_preserves_old_citation(self):
        self.record()
        original = self.history()[0]
        self.path.write_bytes(b"B")
        changed = self.record()
        self.assertEqual(self.current(), (changed.version_id, "present"))
        first, second = self.history()
        self.assertEqual(first, original)
        self.assertEqual(second[2:], (2, "changed", sha256(b"B").digest(), "B"))
        self.assertNotEqual(UUID(first[1]), UUID(second[1]))

    def test_changed_fingerprint_reextracts_identical_bytes(self):
        self.record()
        parser = Mock(side_effect=extract)
        result = self.record(2, parser)
        parser.assert_called_once_with(b"A")
        first, second = self.history()
        self.assertEqual(result.outcome, "re-extraction")
        self.assertEqual(first[4:], second[4:])
        self.assertNotEqual(first[0], second[0])
        self.assertNotEqual(first[1], second[1])
        stored = self.db.execute(
            "SELECT fingerprint, manifest FROM versions WHERE id=?",
            (result.version_id,),
        ).fetchone()
        self.assertEqual(stored, (profile(2).fingerprint, profile(2).manifest))

    def test_revert_creates_third_revision(self):
        for data in (b"A", b"B", b"A"):
            self.path.write_bytes(data)
            self.record()
        rows = self.history()
        self.assertEqual([r[2] for r in rows], [1, 2, 3])
        self.assertEqual([r[5] for r in rows], ["A", "B", "A"])
        self.assertEqual(len({UUID(r[0]) for r in rows}), 3)
        self.assertEqual(len({UUID(r[1]) for r in rows}), 3)
        self.assertEqual(self.current(), (rows[2][0], "present"))

    def test_failed_extraction_preserves_pointer_and_retries(self):
        def broken(data):
            yield from extract(data)
            raise ValueError("private synthetic data")

        first = self.record()
        original = self.history()
        with (
            self.assertLogs("citestash.revisions") as logs,
            self.assertRaises(ValueError),
        ):
            self.record(2, broken)
        self.assertNotIn("private synthetic data", str(logs.output))
        self.assertEqual(self.current(), (first.version_id, "failed"))
        self.assertEqual(self.history(), original)
        self.assertEqual(self.record(2).sequence, 2)

    def test_mid_extraction_edit_discards_result(self):
        first = self.record()
        self.path.write_bytes(b"B")
        metadata = self.path.stat()

        def racing_parser(data):
            self.path.write_bytes(b"C")
            os.utime(self.path, ns=(metadata.st_atime_ns, metadata.st_mtime_ns))
            self.assertIsInstance(data, bytes)
            self.assertEqual(data, b"B")
            return extract(data)

        with (
            self.assertLogs("citestash.revisions"),
            self.assertRaises(RevisionConflict),
        ):
            self.record(parser=racing_parser)
        self.assertEqual(self.current(), (first.version_id, "failed"))
        self.assertEqual(len(self.history()), 1)
        self.record()
        self.assertEqual(self.history()[-1][4:], (sha256(b"C").digest(), "C"))

    def test_oversize_file_never_reaches_parser(self):
        self.path.write_bytes(b"x" * 1025)
        parser = Mock()
        with (
            self.assertLogs("citestash.revisions"),
            self.assertRaisesRegex(ValueError, "size limit"),
        ):
            self.record(parser=parser)
        parser.assert_not_called()
        self.assertEqual(self.current(), (None, "failed"))
        self.assertEqual(self.history(), [])

    def test_wrong_file_rejected_before_extraction(self):
        other = self.path.with_name("other.txt")
        other.write_bytes(b"other")
        with (
            other.open("rb") as source,
            self.assertRaisesRegex(ValueError, "registered"),
        ):
            record_revision(self.db, 1, source, profile(1), extract, max_bytes=1024)
        self.assertEqual(self.current(), (None, "pending"))

    def test_database_failure_rolls_back_version_passages_and_index(self):
        first = self.record()
        self.path.write_bytes(b"rollback")
        self.db.execute("""
            CREATE TEMP TRIGGER fail_second BEFORE INSERT ON passages
            WHEN new.ordinal = 1 BEGIN SELECT RAISE(ABORT, 'forced'); END
        """)
        with self.assertRaisesRegex(sqlite3.IntegrityError, "forced"):
            self.record(parser=lambda data: extract(data) * 2)
        self.assertEqual(self.current(), (first.version_id, "present"))
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM versions").fetchone(), (1,)
        )
        self.assertEqual(len(self.history()), 1)
        self.assertEqual(
            self.db.execute(
                "SELECT rowid FROM passage_fts WHERE passage_fts MATCH 'rollback'"
            ).fetchall(),
            [],
        )

    def test_concurrent_revision_cannot_be_overwritten(self):
        self.record()

        def competing_parser(data):
            with open_vault(self.vault) as other:
                self.record(3, db=other)
            return extract(data)

        with self.assertRaises(RevisionConflict):
            self.record(2, competing_parser)
        self.assertEqual(len(self.history()), 2)
        self.assertEqual(self.record(3).outcome, "skipped")
