import os
import sqlite3
import unittest
from contextlib import closing
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from citestash.hashing import extraction_fingerprint
from citestash.revisions import Passage
from citestash.scans import Extractor, scan_root
from citestash.vault import open_vault


def extract(data):
    return [Passage(data.decode("ascii"), {"type": "synthetic"}, "test")]


class ScanTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = base / "inputs"
        self.root.mkdir()
        self.path = self.root / "sample.txt"
        self.path.write_bytes(b"alpha")
        self.vault = base / "vault"
        self.db = self.enterContext(open_vault(self.vault))
        self.parser = Mock(side_effect=extract)
        profile = extraction_fingerprint(
            file_format="txt",
            extractor=1,
            parsers={"demo": "1"},
            normalization=1,
            chunking=1,
            locator=1,
            settings={},
        )
        self.parsers = {".txt": Extractor(profile, self.parser)}
        self.first = self.scan()
        self.assertTrue(self.first.complete)
        self.original = self.evidence()
        self.assertEqual(len(self.original), 1)

    def scan(self):
        return scan_root(self.db, self.root, self.parsers, max_bytes=1024)

    def evidence(self):
        return self.db.execute("""
            SELECT v.source_id, v.id, p.id, p.body, p.locator
            FROM versions v JOIN passages p ON p.version_id=v.id
            WHERE v.source_id=1 ORDER BY v.sequence
        """).fetchall()

    def source(self):
        return self.db.execute(
            "SELECT state, deleted_at, current_version_id FROM sources WHERE id=1"
        ).fetchone()

    def assert_preserved(self):
        self.assertEqual(self.source(), ("present", None, self.original[0][1]))
        self.assertEqual(self.evidence(), self.original)
        self.assertEqual(
            self.db.execute(
                "SELECT last_complete_scan_id FROM roots WHERE id=1"
            ).fetchone(),
            (self.first.scan_id,),
        )
        self.assertEqual(
            self.db.execute(
                "SELECT status FROM scans ORDER BY id DESC LIMIT 1"
            ).fetchone(),
            ("incomplete",),
        )

    def test_complete_scan_marks_only_this_root_and_keeps_history(self):
        other = self.root.parent / "another"
        other.mkdir()
        (other / "sample.txt").write_bytes(b"beta")
        scan_root(self.db, other, self.parsers, max_bytes=1024)
        self.path.unlink()
        result = self.scan()
        self.assertTrue(result.complete)
        self.assertEqual(result.deleted, 1)
        state, when, current = self.source()
        self.assertEqual((state, current), ("deleted", self.original[0][1]))
        self.assertIsNotNone(when)
        self.assertEqual(self.evidence(), self.original)
        self.assertEqual(self.scan().deleted, 0)
        self.assertEqual(self.source()[1], when)
        self.assertEqual(
            self.db.execute("SELECT state FROM sources WHERE root_id=2").fetchone(),
            ("present",),
        )

    def test_missing_root(self):
        self.root.rename(self.root.with_name("offline"))
        self.assertFalse(self.scan().complete)
        self.assert_preserved()
        self.assertFalse(self.root.exists())

    def test_unmounted_root_exposing_empty_directory_after_reopen(self):
        offline = self.root.with_name("offline")
        self.root.rename(offline)
        self.root.mkdir()
        with open_vault(self.vault) as db:
            result = scan_root(db, self.root, self.parsers, max_bytes=1024)
        self.assertFalse(result.complete)
        self.assert_preserved()
        self.root.rmdir()
        offline.rename(self.root)
        self.assertTrue(self.scan().complete)
        self.assertEqual(self.evidence(), self.original)

    def test_identity_change_at_commit_rolls_back_deletion(self):
        self.path.unlink()
        info = self.root.stat()
        with patch(
            "citestash.scans._identity",
            side_effect=[(str(info.st_dev), str(info.st_ino)), ("different", "root")],
        ):
            self.assertFalse(self.scan().complete)
        self.assert_preserved()

    def test_permission_error_in_nested_folder(self):
        self.path.unlink()
        denied = self.root / "denied"
        denied.mkdir()
        scandir = os.scandir

        def guarded(path):
            if path == denied:
                raise PermissionError("private path")
            return scandir(path)

        with patch("citestash.scans.os.scandir", side_effect=guarded):
            self.assertFalse(self.scan().complete)
        self.assert_preserved()
        self.assertEqual(
            self.db.execute("SELECT code FROM import_errors").fetchone(),
            ("PermissionError",),
        )
        self.assertEqual(self.scan().deleted, 1)

    def test_file_permission_failure_blocks_deletion(self):
        self.path.unlink()
        (self.root / "locked.txt").write_bytes(b"locked")
        with patch.object(Path, "open", side_effect=PermissionError):
            self.assertFalse(self.scan().complete)
        self.assert_preserved()

    def test_interruption_after_partial_progress(self):
        self.path.unlink()
        (self.root / "second.txt").write_bytes(b"second")
        self.parser.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.scan()
        self.assert_preserved()
        self.parser.side_effect = extract
        self.assertEqual(self.scan().deleted, 1)

    def test_interruption_during_final_transaction(self):
        self.path.unlink()
        info = self.root.stat()
        with (
            patch(
                "citestash.scans._identity",
                side_effect=[(str(info.st_dev), str(info.st_ino)), KeyboardInterrupt],
            ),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.scan()
        self.assert_preserved()

    def test_unchanged_return_reuses_version_and_passage(self):
        self.path.unlink()
        self.scan()
        self.path.write_bytes(b"alpha")
        self.assertTrue(self.scan().complete)
        self.assertEqual(self.parser.call_count, 1)
        self.assertEqual(self.source(), ("present", None, self.original[0][1]))
        self.assertEqual(self.evidence(), self.original)

    def test_changed_return_appends_revision_preserving_all_citations(self):
        self.path.write_bytes(b"beta")
        self.scan()
        history = self.evidence()
        self.assertEqual(len(history), 2)
        self.path.unlink()
        self.scan()
        self.assertEqual(self.evidence(), history)
        self.path.write_bytes(b"gamma")
        self.scan()
        rows = self.evidence()
        self.assertEqual(rows[:-1], history)
        self.assertEqual(rows[-1][3], "gamma")
        self.assertEqual(self.source(), ("present", None, rows[-1][1]))

    def test_corrupt_file_does_not_hide_other_files_or_allow_deletion(self):
        self.path.unlink()
        (self.root / "broken.txt").write_bytes(b"\xff")
        (self.root / "valid.txt").write_bytes(b"ok")
        with self.assertLogs("citestash.revisions"):
            result = self.scan()
        self.assertFalse(result.complete)
        self.assertEqual((result.seen, result.errors), (2, 1))
        self.assert_preserved()
        self.assertEqual(
            self.db.execute(
                "SELECT state FROM sources WHERE relative_path='valid.txt'"
            ).fetchone(),
            ("present",),
        )

    def test_late_reappearance_blocks_deletion(self):
        self.path.unlink()

        def late_return(root):
            self.path.write_bytes(b"alpha")
            return iter(())

        with patch("citestash.scans._files", side_effect=late_return):
            self.assertFalse(self.scan().complete)
        self.assert_preserved()

    def test_superseded_scan_cannot_finalize(self):
        self.path.write_bytes(b"beta")

        def newer_scan(data):
            self.parser.side_effect = extract
            with open_vault(self.vault) as other:
                latest = scan_root(other, self.root, self.parsers, max_bytes=1024)
                self.assertTrue(latest.complete)
            return extract(data)

        self.parser.side_effect = newer_scan
        self.assertFalse(self.scan().complete)
        self.assertEqual([row[3] for row in self.evidence()], ["alpha", "beta"])
        self.assertEqual(
            self.db.execute("SELECT status FROM scans ORDER BY id").fetchall(),
            [("complete",), ("incomplete",), ("complete",)],
        )

    def test_interrupted_initial_scan_recovers(self):
        other = self.root.parent / "fresh"
        other.mkdir()
        path = other / "fixture.txt"
        path.write_bytes(b"beta")
        self.parser.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            scan_root(self.db, other, self.parsers, max_bytes=1024)
        self.assertEqual(
            self.db.execute("SELECT state FROM sources WHERE root_id=2").fetchone(),
            ("pending",),
        )
        path.unlink()
        retry = scan_root(self.db, other, self.parsers, max_bytes=1024)
        self.assertTrue(retry.complete)
        self.assertEqual(retry.deleted, 1)

    def test_v1_upgrade_cannot_infer_absence_without_baseline(self):
        directory = self.vault.parent / "old-vault"
        directory.mkdir()
        with closing(sqlite3.connect(directory / "vault.sqlite3")) as db, db:
            db.executescript(
                files("citestash").joinpath("schema.sql").read_text("utf-8")
            )
            db.execute(
                "INSERT INTO roots(canonical_path,alias) VALUES (?, 'old')",
                (str(self.root),),
            )
            db.execute("""INSERT INTO sources(root_id,relative_path,path_key)
                          VALUES (1,'missing.txt','missing.txt')""")
        with open_vault(directory) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (3,))
            self.assertFalse(
                scan_root(db, self.root, self.parsers, max_bytes=1024).complete
            )
            self.assertEqual(
                db.execute("SELECT state FROM sources WHERE id=1").fetchone(),
                ("pending",),
            )
            (self.root / "missing.txt").write_bytes(b"restored")
            self.assertTrue(
                scan_root(db, self.root, self.parsers, max_bytes=1024).complete
            )
