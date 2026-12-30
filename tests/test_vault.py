import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from citestash.vault import VaultError, open_vault

VERSION = """
    INSERT INTO versions
        (id, source_id, sequence, sha256, byte_count, fingerprint, manifest, reason)
    VALUES (?, 1, ?, zeroblob(32), 10, zeroblob(32), '{}', 'initial')
"""
PASSAGE = """
    INSERT INTO passages (id, version_id, ordinal, body, locator, method)
    VALUES ('p1', 'v1', 0, 'synthetic evidence', '{"type":"lines"}', 'text')
"""


class VaultTests(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(TemporaryDirectory())
        self.directory = Path(temporary) / "private #1"
        self.path = self.directory / "vault.sqlite3"

    def test_reopen_preserves_records_and_connection_settings(self):
        with open_vault(self.directory) as db, db:
            db.execute("INSERT INTO roots VALUES (1, '/synthetic', 'Demo', NULL)")
        with self.assertRaises(sqlite3.ProgrammingError):
            db.execute("SELECT 1")
        with open_vault(self.directory) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (1,))
            self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone(), (1,))
            self.assertEqual(db.execute("PRAGMA trusted_schema").fetchone(), (0,))
            self.assertEqual(
                db.execute("SELECT alias FROM roots").fetchall(), [("Demo",)]
            )
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_failed_creation_never_publishes_partial_schema(self):
        with patch("citestash.vault.files") as resource:
            resource.return_value.joinpath.return_value.read_text.return_value = (
                "BEGIN; CREATE TABLE partial(id); INVALID;"
            )
            with (
                self.assertRaises(sqlite3.OperationalError),
                open_vault(self.directory),
            ):
                self.fail("Unexpectedly opened a partial vault")
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_unrelated_database_is_untouched(self):
        self.directory.mkdir()
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TABLE unrelated(id)")
        original = self.path.read_bytes()
        with (
            self.assertRaisesRegex(VaultError, "Unrecognized"),
            open_vault(self.directory),
        ):
            self.fail("Opened an unrelated database")
        self.assertEqual(self.path.read_bytes(), original)

    def test_future_schema_is_untouched(self):
        with open_vault(self.directory) as db:
            db.execute("PRAGMA user_version = 99")
        original = self.path.read_bytes()
        with (
            self.assertRaisesRegex(VaultError, "version 99"),
            open_vault(self.directory),
        ):
            self.fail("Opened a future schema")
        self.assertEqual(self.path.read_bytes(), original)

    def test_rejects_traversal(self):
        with self.assertRaises(VaultError), open_vault(self.directory / ".." / "other"):
            self.fail("Traversal accepted")

    def test_rejects_linked_files(self):
        self.directory.mkdir()
        other = self.directory / "synthetic.txt"
        other.write_bytes(b"synthetic")
        try:
            self.path.hardlink_to(other)
        except PermissionError:
            self.skipTest("Environment denies hard-link creation")
        with self.assertRaises(VaultError), open_vault(self.directory):
            self.fail("Hard link accepted")
        self.assertEqual(other.read_bytes(), b"synthetic")

    def seeded_vault(self):
        db = self.enterContext(open_vault(self.directory))
        with db:
            db.execute(
                "INSERT INTO roots VALUES (1, '/one', 'A', NULL), (2, '/two', 'B', NULL)"
            )
            db.execute("INSERT INTO scans (root_id) VALUES (2)")
            db.execute("""
                INSERT INTO sources (id, root_id, relative_path, path_key)
                VALUES (1, 1, 'A.txt', 'a.txt'), (2, 1, 'B.txt', 'b.txt')
            """)
            db.execute(VERSION, ("v1", 1))
            db.execute(
                "UPDATE sources SET current_version_id='v1', state='present' WHERE id=1"
            )
        return db

    def test_source_and_scan_ownership(self):
        db = self.seeded_vault()
        for statement in (
            "UPDATE sources SET current_version_id='v1' WHERE id=2",
            "UPDATE sources SET last_seen_scan_id=1 WHERE id=1",
            "UPDATE roots SET last_complete_scan_id=1 WHERE id=1",
            "UPDATE sources SET path_key='a.txt' WHERE id=2",
            "UPDATE sources SET state='deleted' WHERE id=1",
        ):
            with (
                self.subTest(statement=statement),
                self.assertRaises(sqlite3.IntegrityError),
            ):
                db.execute(statement)
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute(VERSION, ("v2", 1))

    def test_rejects_invalid_evidence_metadata(self):
        db = self.seeded_vault()
        for statement in (
            VERSION.replace("zeroblob(32)", "zeroblob(31)"),
            VERSION.replace("'{}'", "'[]'"),
            VERSION.replace("10,", "-1,"),
        ):
            with (
                self.subTest(statement=statement),
                self.assertRaises(sqlite3.IntegrityError),
            ):
                db.execute(statement, ("v2", 2))
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute(PASSAGE.replace('"type"', "type"))

    def test_history_rejects_mutation_and_replacement(self):
        db = self.seeded_vault()
        db.execute(PASSAGE)
        for statement in (
            "UPDATE versions SET sequence=2",
            "DELETE FROM versions",
            "UPDATE passages SET body='edited'",
            "DELETE FROM passages",
            PASSAGE.replace("INSERT", "INSERT OR REPLACE"),
        ):
            with (
                self.subTest(statement=statement),
                self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"),
            ):
                db.execute(statement)

    def test_fts_and_passage_share_transaction(self):
        db = self.seeded_vault()
        query = "SELECT rowid FROM passage_fts WHERE passage_fts MATCH 'synthetic'"
        row = db.execute(PASSAGE).lastrowid
        self.assertEqual(db.execute(query).fetchall(), [(row,)])
        db.rollback()
        self.assertEqual(db.execute(query).fetchall(), [])
        self.assertEqual(db.execute("SELECT id FROM passages").fetchall(), [])
