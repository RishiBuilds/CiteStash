import os
import subprocess
import sys
import sysconfig
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from citestash.vault import open_vault


class ImportCliTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = self.base / "source files"
        self.root.mkdir()
        self.vault = self.base / "private vault"
        self.executable = Path(sysconfig.get_path("scripts")) / "citestash"
        self.env = {
            **os.environ,
            "HOME": str(self.base),
            "LOCALAPPDATA": str(self.base / "appdata"),
            "XDG_DATA_HOME": str(self.base / "appdata"),
        }

    def invoke(self, root=None, vault=None, *, default=False):
        args = [str(self.executable), "import", str(root or self.root)]
        if not default:
            args.extend(["--vault", str(vault or self.vault)])
        return subprocess.run(
            args,
            cwd=self.base,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )

    def test_import_rejects_linked_lock_without_touching_target(self):
        self.vault.mkdir()
        target = self.root / "notes.txt"
        target.write_bytes(b"synthetic")
        (self.vault / ".import.lock").hardlink_to(target)
        result = self.invoke()
        self.assert_summary(result, complete=False)
        self.assertIn("Invalid import lock", result.stderr)
        self.assertEqual(target.read_bytes(), b"synthetic")
        self.assertFalse((self.vault / "vault.sqlite3").exists())

    def assert_summary(self, result, *, complete=True, **expected):
        self.assertEqual(result.returncode, 0 if complete else 1, result.stderr)
        status, *fields = result.stdout.strip().split()
        self.assertEqual(status, "complete" if complete else "incomplete")
        counts = dict.fromkeys(
            ("added", "updated", "unchanged", "skipped", "failed", "deleted"), 0
        )
        counts.update(expected)
        self.assertEqual(fields, [f"{key}={value}" for key, value in counts.items()])

    def test_four_formats_and_repeat_imports(self):
        nested = self.root / "nested"
        nested.mkdir()
        files = {
            self.root / "notes.TXT": b"first\n",
            nested / "readme.md": b"# Heading\r\n",
            nested / "table.csv": b"x,y\n1,2\n",
            nested / "data.json": b'{"value":1.20}',
        }
        for path, data in files.items():
            path.write_bytes(data)
        initial = self.invoke(self.root.name, self.vault.name)
        self.assert_summary(initial, added=4)
        self.assertEqual(initial.stderr, "")
        self.assert_summary(self.invoke(), unchanged=4)
        for path, data in files.items():
            self.assertEqual(path.read_bytes(), data)
        (nested / "table.csv").unlink()
        (nested / "data.json").write_bytes(b'{"value":2}')
        (self.root / "added.markdown").write_bytes(b"new")
        (nested / "skip.bin").write_bytes(b"unsupported")
        result = self.invoke()
        self.assert_summary(
            result, added=1, updated=1, unchanged=2, skipped=1, deleted=1
        )
        self.assertIn("nested/skip.bin", result.stderr)
        self.assertIn("unsupported extension", result.stderr)
        with open_vault(self.vault) as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM versions").fetchone(), (6,)
            )
            self.assertEqual(
                db.execute("SELECT body FROM passages WHERE method='csv'").fetchone(),
                ("x,y\n1,2\n",),
            )

    def test_per_file_errors_preserve_history_and_prevent_deletion(self):
        old = self.root / "old.txt"
        old.write_bytes(b"old evidence")
        self.assert_summary(self.invoke(), added=1)
        old.unlink()
        for name, data in {
            "bad.json": b'{"secret":1,}',
            "bad.csv": b'id,name\n1,"secret',
            "bad.txt": b"secret\xff",
            "good.md": b"safe",
            "other.bin": b"",
        }.items():
            (self.root / name).write_bytes(data)
        result = self.invoke()
        self.assert_summary(result, complete=False, added=1, skipped=1, failed=3)
        for name, reason in {
            "bad.json": "invalid JSON",
            "bad.csv": "Invalid CSV record",
            "bad.txt": "invalid UTF-8",
            "other.bin": "unsupported extension",
        }.items():
            self.assertIn(f"'{name}': {reason}", result.stderr)
        self.assertNotIn("secret", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        with open_vault(self.vault) as db:
            self.assertEqual(
                db.execute(
                    "SELECT state FROM sources WHERE relative_path='old.txt'"
                ).fetchone(),
                ("present",),
            )
            self.assertEqual(
                db.execute("SELECT count(*) FROM versions").fetchone(), (2,)
            )

    def test_empty_folder_and_oversize_failure(self):
        self.assert_summary(self.invoke())
        with (self.root / "large.txt").open("wb") as stream:
            stream.truncate(16 * 1024 * 1024 + 1)
        (self.root / "duplicate.json").write_bytes(b'{"secret":1,"secret":2}')
        result = self.invoke()
        self.assert_summary(result, complete=False, failed=2)
        self.assertIn("'large.txt': file exceeds 16 MiB limit", result.stderr)
        self.assertIn("'duplicate.json': Duplicate JSON object member", result.stderr)
        self.assertNotIn("secret", result.stderr)

    def test_missing_and_replaced_root_exit_nonzero_without_deletions(self):
        (self.root / "note.txt").write_bytes(b"keep")
        self.assert_summary(self.invoke(), added=1)
        self.root.rename(self.base / "offline")
        missing = self.invoke()
        self.assert_summary(missing, complete=False)
        self.assertIn("incomplete", missing.stderr)
        self.assertFalse(self.root.exists())
        self.root.mkdir()
        replaced = self.invoke()
        self.assert_summary(replaced, complete=False)
        self.assertIn("Root identity changed", replaced.stderr)
        with open_vault(self.vault) as db:
            self.assertEqual(
                db.execute("SELECT state FROM sources").fetchall(), [("present",)]
            )

    def test_overlap_rejected_before_creating_any_directory(self):
        nested = self.root / "deep" / "vault"
        for vault in (nested, self.root, self.base):
            with self.subTest(vault=vault):
                result = self.invoke(vault=vault)
                self.assert_summary(result, complete=False)
                self.assertIn("overlap", result.stderr)
                self.assertFalse((vault / "vault.sqlite3").exists())
        self.assertEqual(list(self.root.iterdir()), [])

    def test_default_vault_and_self_import(self):
        if sys.platform == "darwin":
            default = (
                self.base / "Library" / "Application Support" / "CiteStash" / "vault"
            )
        else:
            default = (
                self.base
                / "appdata"
                / ("CiteStash" if os.name == "nt" else "citestash")
                / "vault"
            )
        self.assert_summary(self.invoke(self.base, default=True), complete=False)
        self.assertFalse(default.exists())
        (self.root / "one.txt").write_bytes(b"one")
        self.assert_summary(self.invoke(default=True), added=1)
        self.assertTrue((default / "vault.sqlite3").is_file())
        self.assert_summary(self.invoke(default, default=True), complete=False)
        self.assert_summary(self.invoke(default), complete=False)
        self.assertFalse(self.vault.exists())

    def test_nested_vault_contents_are_excluded(self):
        nested = self.root / "another vault"
        with open_vault(nested):
            (nested / "private.txt").write_bytes(b"private")
        (self.root / "ok.txt").write_bytes(b"ok")
        result = self.invoke()
        self.assert_summary(result, added=1, skipped=1)
        self.assertIn("'another vault': CiteStash vault directory", result.stderr)
        with open_vault(self.vault) as db:
            self.assertEqual(
                db.execute("SELECT body FROM passages").fetchall(), [("ok",)]
            )

    @unittest.skipUnless(os.name == "nt", "Windows junctions")
    def test_external_junction(self):
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_bytes(b"private")
        link = self.root / "linked"
        subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "New-Item -ItemType Junction -Path $env:LINK -Target $env:TARGET -ErrorAction Stop",
            ],
            env={**self.env, "LINK": str(link), "TARGET": str(outside)},
            capture_output=True,
            check=True,
            timeout=20,
        )
        self.assertTrue(link.is_junction())
        result = self.invoke()
        self.assert_summary(result, skipped=1)
        self.assertIn("'linked': symbolic link or junction", result.stderr)
        self.assert_summary(self.invoke(link), complete=False)
        self.assert_summary(self.invoke(vault=link / "new"), complete=False)
        self.assertFalse((outside / "new").exists())

    def test_external_symlinks_and_linked_vault_parent(self):
        external = self.base / "outside"
        external.mkdir()
        target = external / "secret.txt"
        target.write_bytes(b"private")
        linked = self.root / "external"
        try:
            linked.symlink_to(external, target_is_directory=True)
            (self.root / "file.txt").symlink_to(target)
            (self.root / "dangling.txt").symlink_to(self.base / "absent")
            (self.base / "alias").symlink_to(self.root, target_is_directory=True)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                self.skipTest("Windows denies symlink creation")
            raise
        result = self.invoke()
        self.assert_summary(result, skipped=3)
        for name in ("external", "file.txt", "dangling.txt"):
            self.assertIn(f"'{name}': symbolic link", result.stderr)
        self.assert_summary(self.invoke(linked), complete=False)
        self.assert_summary(
            self.invoke(vault=self.base / "alias" / "new"), complete=False
        )
        self.assertFalse((self.root / "new").exists())
        self.assertEqual(target.read_bytes(), b"private")
        with open_vault(self.vault) as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM sources").fetchone(), (0,)
            )
