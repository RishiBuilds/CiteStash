import hashlib
import json
import os
import sqlite3
import subprocess
import sysconfig
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from citestash.backup import backup_vault
from citestash.restore import restore_vault
from citestash.scans import scan_root
from citestash.search import fetch_passage, search
from citestash.text import TEXT_EXTRACTORS
from citestash.vault import VaultError, open_vault


class RestoreTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = self.base / "Research"
        self.root.mkdir()
        self.vault = self.base / "vault"
        self.backup = self.base / "research.csbackup"
        self.dest = self.base / "research.restored"
        self.note = self.root / "note.txt"
        self.note.write_bytes(b"quartz historical")
        self.scan()
        backup_vault(self.vault, self.backup)
        self.header, self.payload = self.backup.read_bytes().split(b"\n", 1)

    def scan(self):
        with open_vault(self.vault) as db:
            self.assertTrue(
                scan_root(db, self.root, TEXT_EXTRACTORS, max_bytes=1024).complete
            )

    def cli(self, *args, status=0):
        cli = Path(sysconfig.get_path("scripts")) / "citestash"
        result = subprocess.run(
            [cli, *args], cwd=self.base, capture_output=True, timeout=45, check=False
        )
        self.assertEqual(result.returncode, status, result.stderr)
        if status:
            self.assertIn(b"Restore failed", result.stderr)
        else:
            self.assertEqual(result.stderr, b"")
        return result.stdout

    def evidence(self, vault):
        with open_vault(vault, read_only=True) as db:
            current = search(db, "quartz")
            history = search(db, "quartz", history=True)
            saved = [fetch_passage(db, r["citation_id"]) for r in history]
            scans = db.execute("SELECT * FROM scans ORDER BY id").fetchall()
            return current, history, saved, scans

    def test_cli_round_trip_missing_root_preserves_history_ids_and_search(self):
        other = self.root / "other.md"
        other.write_bytes(b"quartz removed")
        self.note.write_bytes(b"quartz current")
        self.scan()
        other.unlink()
        self.scan()
        before = self.evidence(self.vault)
        self.assertEqual(len(before[0]), 1)
        self.assertEqual(len(before[1]), 3)
        self.assertEqual(
            {r["body"] for r in before[2]},
            {"quartz historical", "quartz current", "quartz removed"},
        )
        self.cli("backup", self.backup, "--vault", self.vault, "--overwrite")
        original = self.backup.read_bytes()
        self.root.rename(self.base / "unmounted")
        self.cli("restore", self.backup)
        self.assertEqual(self.evidence(self.dest), before)
        self.assertFalse(self.root.exists())
        self.assertEqual(self.backup.read_bytes(), original)
        with open_vault(self.dest, read_only=True) as db:
            self.assertEqual(db.execute("SELECT * FROM root_identities").fetchall(), [])
        self.assertEqual(
            self.cli("search", "quartz", "--json", "--history", "--vault", self.vault),
            self.cli("search", "quartz", "--json", "--history", "--vault", self.dest),
        )

    def _pack(self, payload):
        manifest = json.loads(self.header)
        manifest["sha256"] = hashlib.sha256(payload).hexdigest()
        return json.dumps(manifest).encode() + b"\n" + payload

    def altered(self, sql):
        with closing(sqlite3.connect(":memory:")) as db:
            db.deserialize(self.payload)
            db.execute("PRAGMA foreign_keys=OFF")
            db.executescript(sql)
            return self._pack(db.serialize())

    def reject(self, data):
        self.backup.write_bytes(data)
        before = set(self.base.iterdir())
        with self.assertRaises((VaultError, sqlite3.Error)):
            restore_vault(self.backup)
        self.assertFalse(self.dest.exists())
        self.assertEqual(set(self.base.iterdir()), before)

    def test_manifest_size_and_checksum(self):
        for line in [
            b"{}",
            b"bad",
            b" " * 4097,
            self.header.replace(b'"format_version": 1', b'"format_version": true'),
            self.header.replace(b'"schema_version": 3', b'"schema_version": 2'),
            self.header.replace(b"{", b'{"format_version":1,'),
            self.header.replace(b"{", b'{"path":"../other",'),
        ]:
            with self.subTest(line=line[:40]):
                self.reject(line + b"\n" + self.payload)
        self.reject(
            self.header + b"\n" + self.payload[:-1] + bytes([self.payload[-1] ^ 1])
        )
        self.reject(self._pack(self.payload[:-512]))
        self.reject(self._pack(self.payload + b"\0" * 4096))
        with patch("citestash.snapshot.MAX_BYTES", len(self.payload) - 1):
            self.reject(self._pack(self.payload))

    def test_recomputed_checksum_cannot_authorize_schema_changes(self):
        for sql in [
            "PRAGMA application_id=0",
            "PRAGMA user_version=1",
            "CREATE TABLE extra(x)",
            "DROP TABLE import_errors",
            "CREATE INDEX extra_index ON sources(relative_path)",
            "CREATE VIEW extra AS SELECT * FROM passages",
            "DROP TRIGGER versions_no_delete",
            """DROP TRIGGER index_passage;
               CREATE TRIGGER index_passage AFTER INSERT ON passages BEGIN
               DELETE FROM sources; END;""",
            """CREATE TRIGGER bad AFTER INSERT ON roots BEGIN
               SELECT load_extension('invalid'); END;""",
        ]:
            with self.subTest(sql=sql):
                self.reject(self.altered(sql))

    def test_recomputed_checksum_cannot_authorize_corrupt_data(self):
        for sql in [
            "UPDATE sources SET root_id=888",
            "UPDATE sources SET state='failed',current_version_id=NULL",
            "UPDATE sources SET relative_path='../escape', path_key='../escape'",
            "UPDATE sources SET relative_path='C:/escape'",
            "UPDATE sources SET relative_path='..\\escape'",
            "UPDATE roots SET canonical_path='/bad/../escape'",
            "INSERT INTO passage_fts(passage_fts) VALUES ('delete-all')",
            """INSERT INTO passages(id, version_id, ordinal, body, locator, method)
               SELECT 'invalid',id,1,'bad','{"type":"page","page":1}','pdf' FROM versions""",
        ]:
            with self.subTest(sql=sql):
                self.reject(self.altered(sql))
        damaged = bytearray(self.payload)
        damaged[100] = 0
        self.reject(self._pack(damaged))

    def test_existing_vault_survives_invalid_backup_and_publish_failure(self):
        self.note.write_bytes(b"quartz newer")
        self.scan()
        path = self.vault / "vault.sqlite3"
        old = path.read_bytes()
        args = ("restore", self.backup, "--vault", self.vault)
        self.cli(*args, status=1)
        self.assertEqual(path.read_bytes(), old)
        self.backup.write_bytes(self.altered("DROP TRIGGER index_passage"))
        self.cli(*args, "--overwrite", status=1)
        self.assertEqual(path.read_bytes(), old)
        self.backup.write_bytes(self._pack(self.payload))
        before = set(self.base.iterdir())
        with (
            patch("citestash.restore.os.replace", side_effect=OSError("busy")),
            self.assertRaises(OSError),
        ):
            restore_vault(self.backup, self.vault, overwrite=True)
        self.assertEqual(path.read_bytes(), old)
        self.assertEqual(set(self.base.iterdir()), before)
        self.cli(*args, "--overwrite")
        self.assertEqual(self.evidence(self.vault)[2][0]["body"], "quartz historical")

    def test_rejects_unsafe_destinations_and_unrelated_files(self):
        for dest in [
            self.root / "unsafe",
            self.vault / "nested",
            self.root / ".." / "escape",
        ]:
            with self.subTest(dest=dest), self.assertRaises(VaultError):
                restore_vault(self.backup, dest, overwrite=True)
            self.assertFalse(dest.exists())
        self.dest.mkdir()
        unrelated = self.dest / "vault.sqlite3"
        unrelated.write_bytes(b"unrelated")
        self.cli("restore", self.backup, "--overwrite", status=1)
        self.assertEqual(unrelated.read_bytes(), b"unrelated")
        if os.name != "nt":
            link = self.base / "alias"
            link.symlink_to(self.root, target_is_directory=True)
            with self.assertRaises(VaultError):
                restore_vault(self.backup, link / "unsafe")

    def test_failed_rebuild_and_interruption_leave_no_vault(self):
        before = set(self.base.iterdir())
        for failure in (VaultError, KeyboardInterrupt):
            with (
                patch("citestash.restore._check_snapshot", side_effect=failure),
                self.assertRaises(failure),
            ):
                restore_vault(self.backup)
            self.assertEqual(set(self.base.iterdir()), before)

    def test_publication_failure_and_destination_race(self):
        before = set(self.base.iterdir())
        with (
            patch("citestash.restore._install", side_effect=OSError("busy")),
            self.assertRaises(OSError),
        ):
            restore_vault(self.backup)
        self.assertEqual(set(self.base.iterdir()), before)

        def create_competitor(_path):
            self.dest.mkdir()
            (self.dest / "vault.sqlite3").write_bytes(b"concurrent creation")

        with (
            patch("citestash.restore._check_snapshot", side_effect=create_competitor),
            self.assertRaises(VaultError),
        ):
            restore_vault(self.backup, overwrite=True)
        self.assertEqual(
            (self.dest / "vault.sqlite3").read_bytes(), b"concurrent creation"
        )

    def test_existing_vault_with_active_reader_is_preserved(self):
        old = self.vault / "vault.sqlite3"
        before = old.read_bytes()
        with open_vault(self.vault, read_only=True) as reader:
            reader.execute("BEGIN")
            reader.execute("SELECT * FROM roots").fetchall()
            with self.assertRaises(sqlite3.OperationalError):
                restore_vault(self.backup, self.vault, overwrite=True)
        self.assertEqual(old.read_bytes(), before)
