import json
import os
import subprocess
import sysconfig
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from citestash.export import _ROWS, export_vault
from citestash.search import fetch_passage
from citestash.vault import open_vault


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = self.base / "Research"
        self.root.mkdir()
        self.vault = self.base / "private vault"
        self.command = Path(sysconfig.get_path("scripts")) / "citestash"

    def cli(self, *args, status=0):
        result = subprocess.run(
            [str(self.command), *args, "--vault", str(self.vault)],
            cwd=self.base,
            capture_output=True,
            encoding="utf-8",
            timeout=60,
            check=False,
        )
        self.assertEqual(result.returncode, status, result.stderr)
        if not status:
            self.assertEqual(result.stderr, "")
        return result

    def snapshot(self):
        return {
            p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.vault.iterdir()
        }

    def test_formats_history_determinism_and_exact_citations(self):
        sub = self.root / "nested"
        sub.mkdir()
        changed = sub / "notes.txt"
        deleted = self.root / "gone.md"
        failed = self.root / "bad.txt"
        changed.write_bytes(b"previous")
        failed.write_bytes(b"earlier")
        deleted.write_bytes(b"removed")
        (self.root / "values.json").write_text(
            '{"amount":1.200,"active":true}', encoding="utf-8"
        )
        self.cli("import", str(self.root))
        changed.write_bytes('café "quoted"\r\nsecond line\n'.encode())
        deleted.unlink()
        self.cli("import", str(self.root))
        failed.write_bytes(b"\xff")
        self.cli("import", str(self.root), status=1)
        snapshot = self.snapshot()
        for history in (False, True):
            flags = ["--history"] if history else []
            output = self.base / "records.json"
            lines = self.base / "records.jsonl"
            self.cli("export", str(output), *flags, "--overwrite")
            self.cli("export", str(lines), *flags, "--overwrite")
            document = json.loads(output.read_bytes())
            self.assertEqual(document["format_version"], 1)
            records = [json.loads(line) for line in lines.read_bytes().splitlines()]
            self.assertEqual(document["passages"], records)
            self.assertEqual(len(records), 6 if history else 3)
            expected = ['café "quoted"\r\nsecond line\n', "1.200", "true"]
            if history:
                expected = ["earlier", "removed", "previous", *expected]
            self.assertEqual([r["text"] for r in records], expected)
            self.assertEqual(
                [r["status"] for r in records],
                (["failed", "deleted", "present"] if history else []) + ["present"] * 3,
            )
            self.assertEqual(
                [
                    r["is_current"]
                    for r in records
                    if r["source_path"] == "nested/notes.txt"
                ],
                [False, True] if history else [True],
            )
            with open_vault(self.vault, read_only=True) as db:
                for record in records:
                    self.assertEqual(record["format_version"], 1)
                    saved = fetch_passage(db, record["citation_id"])
                    for field in (
                        "citation",
                        "locator",
                        "version",
                        "version_id",
                        "sha256",
                        "method",
                        "root",
                        "passage_id",
                    ):
                        self.assertEqual(saved[field], record[field])
                    self.assertEqual(saved["body"], record["text"])
                    self.assertEqual(saved["source"], record["source_path"])
            for fmt, path in (("json", output), ("jsonl", lines)):
                repeat = self.base / "repeat.data"
                self.cli("export", str(repeat), "--format", fmt, *flags, "--overwrite")
                self.assertEqual(path.read_bytes(), repeat.read_bytes())
        self.assertEqual(self.snapshot(), snapshot)

    def test_no_clobber_empty_vault_and_missing_vault(self):
        out = self.base / "existing.json"
        self.cli("export", str(out), status=1)
        self.assertFalse(self.vault.exists())
        self.assertFalse(out.exists())
        self.cli("import", str(self.root))
        out.write_bytes(b"keep this")
        result = self.cli("export", str(out), status=1)
        self.assertIn("--overwrite", result.stderr)
        self.assertEqual(out.read_bytes(), b"keep this")
        self.cli("export", str(out), "--overwrite")
        self.assertEqual(
            json.loads(out.read_bytes()), {"format_version": 1, "passages": []}
        )
        self.cli("export", "empty.jsonl")
        self.assertEqual((self.base / "empty.jsonl").read_bytes(), b"")

    def test_overwrite_cannot_target_sources_or_vault(self):
        nested = self.root / "folder"
        nested.mkdir()
        source = nested / "content.txt"
        source.write_bytes(b"synthetic")
        self.cli("import", str(self.root))
        other = self.base / "Other"
        other.mkdir()
        self.cli("import", str(other))
        snapshot = self.snapshot()
        for path in (
            source,
            nested / "data.json",
            other / "out.json",
            self.vault / "vault.sqlite3",
            self.vault / "records.json",
            other / ".." / "escaped.json",
        ):
            with self.subTest(path=path):
                self.cli("export", str(path), "--overwrite", status=1)
        self.assertEqual(source.read_bytes(), b"synthetic")
        self.assertEqual(list(nested.iterdir()), [source])
        self.assertEqual(list(other.iterdir()), [])
        self.assertFalse((self.base / "escaped.json").exists())
        self.assertEqual(self.snapshot(), snapshot)
        renamed = self.base / "moved"
        self.root.rename(renamed)
        self.cli("export", str(renamed / "out.json"), status=1)
        self.assertFalse((renamed / "out.json").exists())

    def test_linked_destination_and_parent(self):
        source = self.root / "source.txt"
        source.write_bytes(b"untouched")
        self.cli("import", str(self.root))
        alias = self.base / "alias"
        hard = self.base / "hard.json"
        hard.hardlink_to(source)
        self.cli("export", str(hard), "--overwrite", status=1)
        if os.name == "nt":
            subprocess.run(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    "New-Item -ItemType Junction -Path $env:LINK -Target $env:TARGET -ErrorAction Stop",
                ],
                env={**os.environ, "LINK": str(alias), "TARGET": str(self.root)},
                capture_output=True,
                check=True,
                timeout=20,
            )
        else:
            alias.symlink_to(self.root, target_is_directory=True)
            link = self.base / "link.json"
            link.symlink_to(source)
            self.cli("export", str(link), "--overwrite", status=1)
            self.assertTrue(link.is_symlink())
        self.cli("export", str(alias / "new.json"), "--overwrite", status=1)
        self.assertEqual(source.read_bytes(), b"untouched")
        self.assertTrue(hard.samefile(source))
        self.assertFalse((self.root / "new.json").exists())

    def test_late_bad_record_leaves_no_output_or_partial_file(self):
        (self.root / "notes.txt").write_bytes(b"first")
        self.cli("import", str(self.root))
        with open_vault(self.vault) as db, db:
            db.execute(
                """INSERT INTO passages(id,version_id,ordinal,body,locator,method)
                       SELECT ?,id,1,'bad','{}','text' FROM versions""",
                (str(uuid4()),),
            )
        for extension in ("json", "jsonl"):
            out = self.base / f"out.{extension}"
            for existing in (False, True):
                if existing:
                    out.write_bytes(b"original")
                before = set(self.base.iterdir())
                result = self.cli("export", str(out), "--overwrite", status=1)
                self.assertIn("Invalid stored passage metadata", result.stderr)
                self.assertEqual(set(self.base.iterdir()), before)
                if existing:
                    self.assertEqual(out.read_bytes(), b"original")
                else:
                    self.assertFalse(out.exists())

    def test_failure_and_concurrent_creation_at_publication(self):
        self.cli("import", str(self.root))
        out = self.base / "race.json"

        def create_competitor(_fd):
            out.write_bytes(b"other writer")

        with (
            patch("citestash.export.os.fsync", side_effect=create_competitor),
            self.assertRaises(FileExistsError),
        ):
            export_vault(self.vault, out)
        with (
            patch("citestash.export.os.replace", side_effect=OSError("failed publish")),
            self.assertRaises(OSError),
        ):
            export_vault(self.vault, out, overwrite=True)
        self.assertEqual(out.read_bytes(), b"other writer")
        self.assertFalse(list(self.base.glob(".citestash-*.tmp")))

    def test_large_jsonl_stream_in_ordinal_order(self):
        (self.root / "many.json").write_text(
            json.dumps(list(range(5000))), encoding="utf-8"
        )
        self.cli("import", str(self.root))
        with open_vault(self.vault, read_only=True) as db:
            plan = db.execute("EXPLAIN QUERY PLAN " + _ROWS, {"history": False})
            self.assertFalse(any("TEMP B-TREE" in row[-1] for row in plan))
        out = self.base / "large.jsonl"
        self.assertIn("5000 passages", self.cli("export", str(out)).stdout)
        with out.open(encoding="utf-8") as stream:
            for i in range(5000):
                record = json.loads(next(stream))
                self.assertEqual(record["ordinal"], i)
                self.assertEqual(record["text"], str(i))
            self.assertEqual(stream.read(), "")
