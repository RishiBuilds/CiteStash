import json
import re
import unittest
from codecs import BOM_UTF8
from pathlib import Path
from tempfile import TemporaryDirectory

from citestash.json_extract import JSON_EXTRACTORS, MAX_DEPTH
from citestash.scans import scan_root
from citestash.vault import open_vault


def resolve(document, path):
    if not path.startswith("$"):
        raise ValueError(path)
    offset = 1
    while offset < len(path):
        selector = re.compile(r"""\[(?:'((?:[^'\\]|\\.)*)'|(0|[1-9][0-9]*))\]""")
        match = selector.match(path, offset)
        if not match:
            raise ValueError(path)
        name, index = match.groups()
        if index is not None:
            document = document[int(index)]
        else:
            quoted = name.replace("\\'", "'").replace('"', '\\"')
            document = document[json.loads(f'"{quoted}"')]
        offset = match.end()
    return document


def parse_exact(text):
    def number(token):
        return ("number", token)

    return json.loads(text, parse_int=number, parse_float=number)


class JSONTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = base / "inputs"
        self.root.mkdir()
        self.db = self.enterContext(open_vault(base / "vault"))

    def scan(self):
        return scan_root(self.db, self.root, JSON_EXTRACTORS, max_bytes=2_000_000)

    def cited_values(self, source):
        document = parse_exact(source.read_bytes().decode("utf-8-sig"))
        rows = self.db.execute(
            """SELECT p.version_id, p.id, p.locator FROM sources s
               JOIN passages p ON p.version_id=s.current_version_id
               WHERE s.relative_path=? ORDER BY p.ordinal""",
            (source.name,),
        ).fetchall()
        values = {}
        for version_id, passage_id, locator in rows:
            location = json.loads(locator)
            self.assertEqual(location["type"], "jsonpath")
            path = location["path"]
            self.assertNotIn(path, values)
            (body,) = self.db.execute(
                "SELECT body FROM passages WHERE version_id=? AND id=?",
                (version_id, passage_id),
            ).fetchone()
            expected = resolve(document, path)
            actual = parse_exact(body)
            self.assertIs(type(actual), type(expected))
            self.assertEqual(actual, expected)
            values[path] = body
        return values

    def test_escaped_keys_and_nested_array_paths(self):
        source = self.root / "keys.JSON"
        keys = [
            "a.b",
            "with spaces",
            "O'Brien",
            'say "hi"',
            "back\\slash",
            "東京 🌍",
            "",
            "0",
            "a']['b",
            "$[*]",
            "line\n\t\x00",
            "é",
            "e\u0301",
            "ends\\",
            "both\\'\"",
        ]
        data = {
            "items": [
                {name: f"value {index}" for index, name in enumerate(keys)},
                [True, False, None, {}, [], "123", "line\nbreak"],
            ]
        }
        original = BOM_UTF8 + json.dumps(data, ensure_ascii=False).encode()
        source.write_bytes(original)
        self.assertTrue(self.scan().complete)
        self.assertEqual(original, source.read_bytes())
        values = self.cited_values(source)
        self.assertEqual(len(values), len(keys) + 7)
        self.assertIn(r"$['items'][0]['O\'Brien']", values)
        self.assertIn(r"$['items'][0]['back\\slash']", values)
        self.assertIn("$['items'][0]['東京 🌍']", values)
        self.assertEqual(values["$['items'][1][5]"], '"123"')

    def test_numbers_keep_every_digit_sign_and_exponent(self):
        tokens = [
            "9" * 5000,
            "-900719925474099312345678901234567890",
            "0.123456789012345678901234567890000",
            "-0",
            "-0.0000",
            "1.2300E+004",
            "1e999999",
            "1e-999999",
        ]
        source = self.root / "numbers.json"
        source.write_bytes(("[" + ",".join(tokens) + "]").encode())
        self.assertTrue(self.scan().complete)
        self.assertEqual(
            self.cited_values(source),
            {f"$[{i}]": token for i, token in enumerate(tokens)},
        )

    def test_root_values_and_empty_containers(self):
        literals = ['"text"', '""', "null", "false", "0.100", "{}", "[]"]
        for i, literal in enumerate(literals):
            (self.root / f"{i}.json").write_bytes(literal.encode())
        self.assertTrue(self.scan().complete)
        for i, literal in enumerate(literals):
            self.assertEqual(self.cited_values(self.root / f"{i}.json"), {"$": literal})

    def test_nesting_boundary_ignores_escaped_strings(self):
        source = self.root / "boundary.json"
        literal = json.dumps('quotes " and \\ and ' + "[{" * 100)
        source.write_bytes(("[" * MAX_DEPTH + literal + "]" * MAX_DEPTH).encode())
        self.assertTrue(self.scan().complete)
        self.assertEqual(self.cited_values(source), {"$" + "[0]" * MAX_DEPTH: literal})

    def test_bad_files_logged_without_partial_evidence(self):
        bad = {
            "duplicate": (b'{"a":1,"a":2}', "DuplicateKeyError"),
            "escaped": (rb'{"nest":[{"a":1,"\u0061":2}]}', "DuplicateKeyError"),
            "nan": (b"[0,NaN]", "NonFiniteNumberError"),
            "positive": (b'{"v":Infinity}', "NonFiniteNumberError"),
            "negative": (b"[-Infinity]", "NonFiniteNumberError"),
            "deep": (b"[" * 10000 + b"0" + b"]" * 10000, "JSONDepthError"),
            "objects": (
                b'{"a":' * (MAX_DEPTH + 1) + b"0" + b"}" * (MAX_DEPTH + 1),
                "JSONDepthError",
            ),
            "empty": (b"", "JSONDecodeError"),
            "broken": (b'{"secret fragment":1,}', "JSONDecodeError"),
            "extra": (b"{} []", "JSONDecodeError"),
            "encoding": (b'"\xff"', "UnicodeDecodeError"),
            "surrogate": (rb'["prefix","\ud800"]', "UnicodeEncodeError"),
        }
        for name, (data, _) in bad.items():
            (self.root / f"{name}.json").write_bytes(data)
        good = self.root / "valid.json"
        good.write_bytes(b'{"a":1,"b":{"a":2}}')
        with self.assertLogs("citestash.revisions") as logs:
            result = self.scan()
        self.assertFalse(result.complete)
        self.assertEqual(result.errors, len(bad))
        self.assertNotIn("secret fragment", str(logs.output))
        errors = self.db.execute(
            "SELECT relative_path, code, diagnostic FROM import_errors WHERE scan_id=?",
            (result.scan_id,),
        ).fetchall()
        self.assertEqual(len(errors), len(bad))
        for name, code, diagnostic in errors:
            self.assertEqual(code, bad[Path(name).stem][1])
            self.assertNotIn("secret fragment", diagnostic)
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM versions").fetchone(), (1,)
        )
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM passages").fetchone(), (2,)
        )
        self.assertEqual(self.cited_values(good), {"$['a']": "1", "$['b']['a']": "2"})

    def test_failed_edit_preserves_historical_value_and_retry(self):
        source = self.root / "edit.json"
        source.write_bytes(b'{"amount":1.200}')
        self.assertTrue(self.scan().complete)
        self.assertEqual(self.cited_values(source), {"$['amount']": "1.200"})
        query = "SELECT version_id, id, body, locator FROM passages"
        saved = self.db.execute(query).fetchone()
        source.write_bytes(b'{"amount":2,"amount":3}')
        with self.assertLogs("citestash.revisions"):
            self.assertEqual(self.scan().errors, 1)
        self.assertEqual(self.db.execute(query).fetchall(), [saved])
        source.write_bytes(b'{"amount":3.40}')
        self.assertTrue(self.scan().complete)
        self.assertEqual(self.cited_values(source), {"$['amount']": "3.40"})
        self.assertIn(saved, self.db.execute(query).fetchall())
