import sqlite3
import unittest
from contextlib import closing
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from citestash.hashing import extraction_fingerprint
from citestash.json_extract import JSON_EXTRACTORS, extract_json
from citestash.revisions import record_revision
from citestash.scans import scan_root
from citestash.text import TEXT_EXTRACTORS
from citestash.vault import open_vault


class JSONIndexTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = base / "inputs"
        self.root.mkdir()
        self.source = self.root / "sample.json"
        self.source.write_bytes(
            """{"invoices":[{"totalAmount":1.2300},{"東京.rate":-0.050E+02}]}""".encode()
        )
        self.vault = base / "vault"
        self.path = self.vault / "vault.sqlite3"

    def seed_legacy(self, version):
        self.vault.mkdir()
        profile = extraction_fingerprint(
            file_format="json",
            extractor=1,
            parsers={"citestash.json_extract": "1"},
            normalization=1,
            chunking=1,
            locator=1,
            settings={
                "encoding": "utf-8-sig",
                "max_depth": 64,
                "numbers": "verbatim",
                "duplicate_keys": "reject",
            },
        )
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(
                files("citestash").joinpath("schema.sql").read_text("utf-8")
            )
            with db:
                db.execute(
                    "INSERT INTO roots(canonical_path, alias) VALUES (?, 'test')",
                    (str(self.root),),
                )
                if version == 2:
                    db.execute("""CREATE TABLE root_identities (
                        root_id INTEGER PRIMARY KEY REFERENCES roots(id),
                        device TEXT NOT NULL, inode TEXT NOT NULL) STRICT""")
                    info = self.root.stat()
                    db.execute(
                        "INSERT INTO root_identities VALUES (1, ?, ?)",
                        (str(info.st_dev), str(info.st_ino)),
                    )
                    db.execute("PRAGMA user_version=2")
                db.execute("""INSERT INTO sources(root_id, relative_path, path_key)
                              VALUES (1, 'sample.json', 'sample.json')""")
            with self.source.open("rb") as stream:
                record_revision(db, 1, stream, profile, extract_json, max_bytes=1024)
            self.assertEqual(self.matches(db, "totalAmount"), [])
            return db.execute(
                "SELECT version_id, id, locator, body FROM passages ORDER BY ordinal"
            ).fetchall()

    def matches(self, db, term):
        return db.execute(
            """SELECT p.version_id, p.id, p.locator, p.body
               FROM passage_fts JOIN passages p ON p.row_id=passage_fts.rowid
               WHERE passage_fts MATCH ? ORDER BY p.row_id""",
            (term,),
        ).fetchall()

    def check_upgrade(self, version):
        old = self.seed_legacy(version)
        self.assertEqual([row[3] for row in old], ["1.2300", "-0.050E+02"])
        self.source.unlink()
        with open_vault(self.vault) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (3,))
            self.assertEqual(self.matches(db, "invoices"), old)
            self.assertEqual(self.matches(db, "totalAmount"), old[:1])
            self.assertEqual(self.matches(db, "key_path:東京"), old[1:])
            self.assertEqual(self.matches(db, "body:totalAmount"), [])
            self.assertEqual(self.matches(db, "body:2300"), old[:1])
            self.assertEqual(
                db.execute("SELECT count(*) FROM versions").fetchone(), (1,)
            )
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
        with open_vault(self.vault) as db:
            self.assertEqual(self.matches(db, "invoices"), old)
            self.assertEqual(
                db.execute("SELECT count(*) FROM root_identities").fetchone(),
                (version - 1,),
            )

    def test_v1_upgrade_without_original_file(self):
        self.check_upgrade(1)

    def test_v2_upgrade_without_original_file(self):
        self.check_upgrade(2)

    def test_unchanged_bytes_reextract_once_and_old_citations_survive_rebuild(self):
        old = self.seed_legacy(2)
        with open_vault(self.vault) as db:
            first = scan_root(db, self.root, JSON_EXTRACTORS, max_bytes=1024)
            self.assertEqual(first.counts.updated, 1)
            second = scan_root(db, self.root, JSON_EXTRACTORS, max_bytes=1024)
            self.assertEqual(second.counts.unchanged, 1)
            versions = db.execute(
                "SELECT reason, sha256, fingerprint FROM versions ORDER BY sequence"
            ).fetchall()
            self.assertEqual([row[0] for row in versions], ["initial", "re-extraction"])
            self.assertEqual(versions[0][1], versions[1][1])
            self.assertNotEqual(versions[0][2], versions[1][2])
            hits = self.matches(db, "totalAmount")
            self.assertEqual(len(hits), 2)
            self.assertEqual(hits[0], old[0])
            self.assertNotEqual(hits[0][0], hits[1][0])
            self.assertNotEqual(hits[0][1], hits[1][1])
            self.assertEqual(hits[0][2:], hits[1][2:])
            with db:
                db.execute("INSERT INTO passage_fts(passage_fts) VALUES ('rebuild')")
                db.execute(
                    "INSERT INTO passage_fts(passage_fts, rank) VALUES ('integrity-check', 1)"
                )
            self.assertEqual(self.matches(db, "totalAmount"), hits)
            for version_id, passage_id, locator, body in old:
                self.assertEqual(
                    db.execute(
                        "SELECT locator, body FROM passages WHERE version_id=? AND id=?",
                        (version_id, passage_id),
                    ).fetchone(),
                    (locator, body),
                )

    def test_fresh_inserts_index_keys_without_indexing_other_locator_metadata(self):
        (self.root / "notes.txt").write_bytes(b"ordinary evidence")
        with open_vault(self.vault) as db:
            result = scan_root(
                db, self.root, JSON_EXTRACTORS | TEXT_EXTRACTORS, max_bytes=1024
            )
            self.assertTrue(result.complete)
            self.assertEqual(
                [r[3] for r in self.matches(db, "totalAmount")], ["1.2300"]
            )
            self.assertEqual(
                [r[3] for r in self.matches(db, "ordinary")], ["ordinary evidence"]
            )
            self.assertEqual(self.matches(db, "lines OR jsonpath OR start"), [])
            self.assertEqual(
                db.execute(
                    "SELECT key_path FROM passage_fts WHERE body='1.2300'"
                ).fetchone(),
                ("$['invoices'][0]['totalAmount']",),
            )

    def test_failed_v1_upgrade_rolls_back_schema_and_index(self):
        old = self.seed_legacy(1)

        def fail(db):
            db.execute("DROP TABLE passage_fts")
            raise sqlite3.OperationalError("forced migration failure")

        with (
            patch("citestash.vault._index_json_paths", side_effect=fail),
            self.assertRaisesRegex(
                sqlite3.OperationalError, "forced migration failure"
            ),
            open_vault(self.vault),
        ):
            self.fail("Opened a partially migrated vault")
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (1,))
            self.assertIsNone(
                db.execute(
                    "SELECT name FROM sqlite_schema WHERE name='root_identities'"
                ).fetchone()
            )
            self.assertEqual(self.matches(db, "2300"), old[:1])
        with open_vault(self.vault) as db:
            self.assertEqual(self.matches(db, "invoices"), old)
