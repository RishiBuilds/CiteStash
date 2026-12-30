import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from citestash.json_extract import JSON_EXTRACTORS
from citestash.retrieval import retrieve
from citestash.scans import scan_root
from citestash.search import fetch_passage, search
from citestash.text import TEXT_EXTRACTORS
from citestash.vault import open_vault

LAUNCH = ("flight.txt", 1)
SITE = ("flight.txt", 2)
SHIFT = ("flight.txt", 3)
OWNER = ("roster.json", "$['teams'][1]['lead']")
TEAM = ("roster.json", "$['teams'][1]['name']")
CASES = [
    ("Orion launch", [LAUNCH]),
    ("When is the Orion launch?", [LAUNCH]),
    ("What is the scheduled Orion launch date?", [LAUNCH]),
    ("Where is the launch site for Orion?", [LAUNCH, SITE]),
    ("Which shift covers the Orion launch site?", [LAUNCH, SITE, SHIFT]),
    ("Who is the lead for Lumen?", [TEAM, OWNER]),
    ("How many days is the refund window?", [("policy.md", 1)]),
    ("What is the laboratory access code?", [("lab.txt", 1)]),
    ("What is the weather in Lisbon?", []),
    ("What is the Orion catering budget?", []),
    ("Which team has Lumen and Piper?", []),
    ("Where is the laboratory launch site?", []),
    ("Who owns the refund policy?", []),
]


def location(hit):
    loc = hit["locator"]
    return hit["source"], loc.get("path", loc.get("start"))


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = base / "input"
        self.root.mkdir()
        self.vault = base / "vault"
    
        lines = [
            "Orion launch date is 12 April.",
            "Site is Dock Seven.",
            "Night shift covers dispatch.",
        ]
        (self.root / "flight.txt").write_text(
            "".join(s.ljust(1500) + "\n" for s in lines), encoding="utf-8"
        )
        (self.root / "policy.md").write_text(
            "Refund window is 30 days.", encoding="utf-8"
        )
        (self.root / "lab.txt").write_text(
            "Laboratory access code is violet.", encoding="utf-8"
        )
        teams = [{"name": "Delta", "lead": "Piper"}, {"name": "Lumen", "lead": "Nora"}]
        (self.root / "roster.json").write_text(
            json.dumps({"teams": teams}), encoding="utf-8"
        )
        self.ingest()
        self.db = self.enterContext(open_vault(self.vault, read_only=True))

    def ingest(self):
        with open_vault(self.vault) as db:
            return scan_root(
                db,
                self.root,
                TEXT_EXTRACTORS | JSON_EXTRACTORS,
                max_bytes=16 * 1024 * 1024,
            )

    def test_question_set(self):
        for question, expected in CASES:
            with self.subTest(question=question):
                result = retrieve(self.db, question)
                self.assertEqual(
                    result["status"],
                    "evidence" if expected else "insufficient evidence",
                )
                self.assertEqual(
                    [location(hit) for hit in result["passages"]], expected
                )
                for hit in result["passages"]:
                    self.assertEqual(fetch_passage(self.db, hit["citation_id"]), hit)

    def test_stale_deleted_and_failed_are_excluded(self):
        [old] = retrieve(self.db, "When is the Orion launch?")["passages"]
        (self.root / "flight.txt").write_text("New destination", encoding="utf-8")
        (self.root / "policy.md").unlink()
        self.assertTrue(self.ingest().complete)
        (self.root / "lab.txt").write_bytes(b"\xff")
        with self.assertLogs("citestash.revisions", level="WARNING"):
            self.assertEqual(self.ingest().counts.failed, 1)
        for question in ("Orion launch", "refund window", "laboratory access code"):
            self.assertEqual(retrieve(self.db, question)["passages"], [])
        self.assertEqual(
            fetch_passage(self.db, old["citation_id"])["body"], old["body"]
        )

    def test_common_key_outside_top_ranked_hits_and_escaped_parent(self):
        records = [{"city": "Harbor", "contact": f"Desk {i}"} for i in range(5000)]
        records[-1]["city"] = "Seabrook"
        (self.root / "offices.json").write_text(
            json.dumps({"branch['a']": records}), encoding="utf-8"
        )
        self.assertTrue(self.ingest().complete)
        result = retrieve(self.db, "What's the contact for Seabrook?")
        self.assertEqual(
            [hit["body"] for hit in result["passages"]], ['"Seabrook"', '"Desk 4999"']
        )
        self.assertEqual(len({h["citation_id"] for h in result["passages"]}), 2)

    def test_constraints_and_literal_search_are_preserved(self):
        [policy] = retrieve(self.db, "How long is the refund window?")["passages"]
        self.assertEqual(location(policy), ("policy.md", 1))
        self.assertEqual(search(self.db, "When is the Orion launch?"), [])
        for question in (
            "Orion launch date 2040",
            "Orion launch date never",
            "what is it?",
            '" - : *',
            "NEAR(Orion) OR absent",
        ):
            self.assertEqual(
                retrieve(self.db, question),
                {"status": "insufficient evidence", "passages": []},
            )
        for question in (" ", "a\0b", "x" * 2049, " ".join(map(str, range(25)))):
            with self.assertRaises(ValueError):
                retrieve(self.db, question)


def compare():
    case = RetrievalTests("test_question_set")
    try:
        case.setUp()
        methods = {
            "literal": lambda q: search(case.db, q),
            "retrieval": lambda q: retrieve(case.db, q)["passages"],
        }
        for name, method in methods.items():
            correct = 0
            for question, expected in CASES:
                actual = [location(hit) for hit in method(question)]
                ok = sorted(actual) == sorted(expected)
                correct += ok
                print("PASS" if ok else "MISS", question, actual)
            print(f"{name}: {correct}/{len(CASES)} exact citation sets")
    finally:
        case.doCleanups()


if __name__ == "__main__":
    compare()
