import json
import sqlite3
import subprocess
import sysconfig
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from citestash.search import fetch_passage, search
from citestash.vault import open_vault


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = self.base / "Research"
        self.root.mkdir()
        self.vault = self.base / "private"
        self.executable = Path(sysconfig.get_path("scripts")) / "citestash"

    def invoke(self, *args, status=0):
        result = subprocess.run(
            [str(self.executable), *args, "--vault", str(self.vault)],
            cwd=self.base,
            capture_output=True,
            encoding="utf-8",
            check=False,
            timeout=30,
        )
        self.assertEqual(result.returncode, status, result.stderr)
        if status == 0:
            self.assertEqual(result.stderr, "")
        return result

    def ingest(self, status=0):
        self.invoke("import", str(self.root), status=status)

    def hits(self, query, *args):
        return json.loads(self.invoke("search", query, "--json", *args).stdout)

    def test_citations_and_exact_lookup_for_all_formats(self):
        fixtures = {
            "notes.txt": ("needle\nsecond\n", "lines 1–2"),
            "paper.md": ("# needle", "line 1"),
            "data.csv": ('name,value\nneedle,"two\nlines"\nmore,1\n', "rows 2–3"),
            "record.json": ('{"needle.key":1.200}', "$['needle.key']"),
        }
        for name, (value, _) in fixtures.items():
            (self.root / name).write_bytes(value.encode())
        self.ingest()
        hits = self.hits("needle")
        self.assertEqual({hit["source"] for hit in hits}, set(fixtures))
        plain = self.invoke("search", "needle").stdout
        with open_vault(self.vault, read_only=True) as db:
            for hit in hits:
                name = hit["source"]
                original, location = fixtures[name]
                expected = "1.200" if name.endswith(".json") else original
                self.assertEqual(hit["citation"], f"Research/{name} · v1 · {location}")
                self.assertEqual(hit["excerpt"], expected)
                self.assertIn(hit["citation"], plain)
                self.assertIn(hit["citation_id"], plain)
                self.assertTrue(hit["citation_id"].startswith("citestash:v1:"))
                stored = fetch_passage(db, hit["citation_id"])
                self.assertEqual(stored["body"], expected)
                self.assertEqual(stored["locator"], hit["locator"])
            wrong = f"citestash:v1:{hits[0]['version_id']}:{hits[1]['passage_id']}"
            self.assertIsNone(fetch_passage(db, wrong))
            with self.assertRaises(ValueError):
                fetch_passage(db, "citestash:v1:bad:pair")
            with self.assertRaises(sqlite3.OperationalError):
                db.execute("DELETE FROM import_errors")

    def test_user_text_cannot_become_fts_operators(self):
        (self.root / "target.txt").write_text(
            'alpha AND beta NEAR gamma "quoted" high-speed tag:blue OR NOT',
            encoding="utf-8",
        )
        (self.root / "other.txt").write_text("alpha beta gamma blue", encoding="utf-8")
        self.ingest()
        for query in (
            '"quoted"',
            'quoted"',
            "high-speed",
            "tag:blue",
            "AND",
            "NEAR",
            "alpha AND beta",
            "NEAR(gamma)",
            "OR NOT",
        ):
            with self.subTest(query=query):
                self.assertEqual(
                    [hit["source"] for hit in self.hits(query)], ["target.txt"]
                )
        for query in (
            '" - : * ()',
            "body:alpha",
            "alpha OR absent",
            '" OR * : missing',
        ):
            with self.subTest(query=query):
                self.assertEqual(self.hits(query), [])

    def test_changed_deleted_and_failed_are_hidden_with_stable_citations(self):
        edited = self.root / "edited.txt"
        deleted = self.root / "deleted.txt"
        failed = self.root / "failed.txt"
        edited.write_bytes(b"earlier evidence")
        deleted.write_bytes(b"removed evidence")
        failed.write_bytes(b"broken evidence")
        self.ingest()
        saved = self.hits("evidence")
        self.assertEqual(len(saved), 3)
        edited.write_bytes(b"latest evidence")
        deleted.unlink()
        self.ingest()
        failed.write_bytes(b"\xff")
        self.ingest(status=1)
        self.assertEqual(self.hits("earlier"), [])
        self.assertEqual(self.hits("removed"), [])
        self.assertEqual(self.hits("broken"), [])
        [current] = self.hits("evidence", "--limit", "1")
        self.assertEqual(current["excerpt"], "latest evidence")
        self.assertEqual(current["version"], 2)
        self.assertEqual(self.hits("evidence"), [current])
        all_hits = self.hits("evidence", "--history")
        self.assertEqual(len(all_hits), 4)
        self.assertEqual(
            {hit["state"] for hit in all_hits}, {"present", "deleted", "failed"}
        )
        self.assertIn("[deleted]", self.invoke("search", "removed", "--history").stdout)
        with open_vault(self.vault, read_only=True) as db:
            for hit in saved:
                evidence = fetch_passage(db, hit["citation_id"])
                self.assertEqual(evidence["body"], hit["excerpt"])
                self.assertEqual(evidence["citation"], hit["citation"])

    def test_large_json_cannot_crowd_out_other_sources(self):
        data = [{"signal": i} for i in range(5000)]
        (self.root / "large.json").write_text(json.dumps(data), encoding="utf-8")
        for name in ("article.md", "notes.txt"):
            (self.root / name).write_bytes(b"filler " * 240 + b"signal")
        self.ingest()
        hits = self.hits("signal")
        sources = [h["source"] for h in hits]
        self.assertEqual(sources.count("large.json"), 3)
        self.assertEqual(set(sources[:3]), {"large.json", "article.md", "notes.txt"})
        self.assertEqual(self.hits("signal", "--limit", "2"), hits[:2])
        for hit in hits:
            if hit["method"] == "json":
                self.assertIn("signal", hit["citation"])
            else:
                self.assertIn("signal", hit["excerpt"])
                self.assertLessEqual(len(hit["excerpt"]), 480)

    def test_ranking_limits_and_no_results(self):
        for i in range(12):
            (self.root / f"{i}.txt").write_bytes(b"filler " * 100 + b"findme")
        (self.root / "best.txt").write_bytes(b"findme findme findme")
        self.ingest()
        default = self.hits("findme")
        self.assertEqual(len(default), 10)
        self.assertEqual(default[0]["source"], "best.txt")
        self.assertEqual(self.hits("findme", "--limit", "1"), default[:1])
        self.assertEqual(len(self.hits("findme", "--limit", "13")), 13)
        self.assertEqual(self.hits("nothing"), [])
        for limit in ("0", "-1", "101"):
            result = self.invoke("search", "findme", "--limit", limit, status=1)
            self.assertIn("Limit", result.stderr)
        with open_vault(self.vault, read_only=True) as db:
            self.assertEqual(search(db, "findme"), default)
            with self.assertRaises(ValueError):
                search(db, " ")

    def test_missing_vault_is_not_created(self):
        result = self.invoke("search", "missing", status=1)
        self.assertIn("Vault not found", result.stderr)
        self.assertFalse(self.vault.exists())
