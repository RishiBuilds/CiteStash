import hashlib
import json
import sqlite3
import subprocess
import sysconfig
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from citestash.backup import backup_vault
from citestash.search import fetch_passage
from citestash.vault import SCHEMA_VERSION, VaultError, open_vault


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = self.base / "Research"
        self.root.mkdir()
        self.vault = self.base / "private vault"
        self.database = self.vault / "vault.sqlite3"
        self.output = self.base / "saved vault.csbackup"
        self.source = self.root / "note.txt"
        self.source.write_bytes(b"first")

    def cli(self, *args, status=0):
        command = Path(sysconfig.get_path("scripts")) / "citestash"
        result = subprocess.run(
            [command, *args, "--vault", self.vault],
            cwd=self.base,
            check=False,
            capture_output=True,
            encoding="utf-8",
            timeout=60,
        )
        self.assertEqual(result.returncode, status, result.stderr)
        if status:
            self.assertIn("Backup failed", result.stderr)
        else:
            self.assertEqual(result.stderr, "")
        return result

    def snapshot(self):
        header, payload = self.output.read_bytes().split(b"\n", 1)
        self.assertEqual(
            json.loads(header),
            {
                "format_version": 1,
                "schema_version": SCHEMA_VERSION,
                "sha256": hashlib.sha256(payload).hexdigest(),
            },
        )
        db = self.enterContext(closing(sqlite3.connect(":memory:")))
        db.deserialize(payload)
        self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
        self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(
            db.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION
        )
        return db

    def test_complete_snapshot_preserves_history_and_index(self):
        self.cli("import", self.root)
        self.source.write_bytes(b"second")
        self.cli("import", self.root)
        self.source.unlink()
        self.cli("import", self.root)
        before = self.database.read_bytes(), self.database.stat().st_mtime_ns
        with open_vault(self.vault, read_only=True) as db:
            ids = [
                f"citestash:v1:{v}:{p}"
                for v, p in db.execute("SELECT version_id,id FROM passages")
            ]
            expected = [fetch_passage(db, key) for key in ids]
        self.assertEqual(len(ids), 2)
        self.assertIn("Backup verified", self.cli("backup", self.output).stdout)
        self.assertEqual(
            before, (self.database.read_bytes(), self.database.stat().st_mtime_ns)
        )
        copy = self.snapshot()
        self.assertEqual([fetch_passage(copy, key) for key in ids], expected)
        self.assertEqual(
            copy.execute("SELECT state FROM sources").fetchone(), ("deleted",)
        )
        self.assertEqual(
            copy.execute(
                "SELECT body FROM passage_fts WHERE passage_fts MATCH 'second'"
            ).fetchall(),
            [("second",)],
        )

    def test_online_backup_uses_committed_wal_pages(self):
        self.cli("import", self.root)
        with open_vault(self.vault) as db:
            self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
            db.execute("UPDATE roots SET alias='committed'")
            db.commit()
            db.execute("UPDATE roots SET alias='uncommitted'")
            self.cli("backup", self.output)
            db.rollback()
            self.assertEqual(db.execute("PRAGMA journal_mode").fetchone(), ("wal",))
        self.assertEqual(
            self.snapshot().execute("SELECT alias FROM roots").fetchone(),
            ("committed",),
        )

    def test_missing_vault_no_clobber_and_explicit_overwrite(self):
        self.cli("backup", self.output, status=1)
        self.assertFalse(self.vault.exists())
        self.assertFalse(self.output.exists())
        self.source.unlink()
        self.cli("import", self.root)
        self.output.write_bytes(b"original")
        self.assertIn("--overwrite", self.cli("backup", self.output, status=1).stderr)
        self.assertEqual(self.output.read_bytes(), b"original")
        self.cli("backup", self.output, "--overwrite")
        self.assertEqual(
            self.snapshot().execute("SELECT count(*) FROM versions").fetchone(), (0,)
        )

    def test_protected_paths_even_with_overwrite(self):
        nested = self.root / "nested"
        nested.mkdir()
        self.cli("import", self.root)
        before = self.database.read_bytes()
        for path in (
            self.source,
            nested / "out",
            self.database,
            self.vault / "copy",
            self.root / ".." / "out",
        ):
            with self.subTest(path=path):
                self.cli("backup", path, "--overwrite", status=1)
        self.assertFalse(list(nested.iterdir()))
        self.assertFalse((self.vault / "copy").exists())
        self.assertFalse((self.base / "out").exists())
        self.assertEqual(self.database.read_bytes(), before)
        self.assertEqual(self.source.read_bytes(), b"first")

    def test_inconsistent_fts_rejected_before_publication(self):
        self.cli("import", self.root)
        with open_vault(self.vault) as db, db:
            db.execute("INSERT INTO passage_fts(passage_fts) VALUES('delete-all')")
        before = set(self.base.iterdir())
        self.cli("backup", self.output, status=1)
        self.assertEqual(set(self.base.iterdir()), before)

    def test_checksum_failure_and_interruption_preserve_previous_file(self):
        self.cli("import", self.root)
        self.output.write_bytes(b"original")
        before = set(self.base.iterdir())

        def corrupt(source, stream, **kwargs):
            stream.write(b"truncated")

        for effect, error in (
            (corrupt, VaultError),
            (KeyboardInterrupt, KeyboardInterrupt),
        ):
            with (
                self.subTest(error=error),
                patch("citestash.backup.shutil.copyfileobj", side_effect=effect),
                self.assertRaises(error),
            ):
                backup_vault(self.vault, self.output, overwrite=True)
            self.assertEqual(self.output.read_bytes(), b"original")
            self.assertEqual(set(self.base.iterdir()), before)
