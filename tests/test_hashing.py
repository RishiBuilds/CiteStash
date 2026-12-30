import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from citestash.hashing import extraction_fingerprint, hash_content


class ContentHashTests(unittest.TestCase):
    def test_exact_binary_bytes_and_position(self):
        payload = b"\x00\xff\r\nA\n"
        with TemporaryDirectory() as directory:
            path = Path(directory) / "sample.bin"
            path.write_bytes(payload)
            with path.open("rb") as stream:
                stream.seek(3)
                result = hash_content(stream)
                self.assertEqual(stream.tell(), 3)
                self.assertEqual(hash_content(stream), result)
            self.assertEqual(path.read_bytes(), payload)
        self.assertEqual(result.byte_count, 6)
        self.assertEqual(
            result.sha256.hex(),
            "87a8101e62150914ca888306836bb8dfd489038e318b6515597240d3b779b34d",
        )

    def test_empty_and_multiblock(self):
        empty = hash_content(BytesIO())
        self.assertEqual(empty.byte_count, 0)
        self.assertEqual(
            empty.sha256.hex(),
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        )
        full_block = b"x" * (1024 * 1024)
        longer = hash_content(BytesIO(full_block + b"y"))
        self.assertEqual(longer.byte_count, len(full_block) + 1)
        self.assertNotEqual(longer.sha256, hash_content(BytesIO(full_block)).sha256)


class FingerprintTests(unittest.TestCase):
    def setUp(self):
        self.inputs = {
            "file_format": "txt",
            "extractor": 1,
            "parsers": {"beta": "2.1", "alpha": "1.0"},
            "normalization": 3,
            "chunking": 2,
            "locator": 1,
            "settings": {"options": {"trim": True, "limit": 80}, "label": "café"},
        }

    def test_fixed_utf8_manifest_and_digests(self):
        result = extraction_fingerprint(**self.inputs)
        self.assertEqual(
            result.manifest.encode("utf-8"),
            b'{"chunking":2,"extractor":1,"format":"txt","locator":1,'
            b'"normalization":3,"parsers":{"alpha":"1.0","beta":"2.1"},'
            b'"settings":{"label":"caf\xc3\xa9","options":{"limit":80,"trim":true}}}',
        )
        self.assertEqual(
            result.fingerprint.hex(),
            "97badab4fb11a29af9d0aa1d15a785245bc65b5cd534f0d104786ca22a58d057",
        )
        self.inputs["extractor"] = 2
        self.assertEqual(
            extraction_fingerprint(**self.inputs).fingerprint.hex(),
            "3e53aac70e6a6da36031255216dedfdfc19c031a273abc0f77144415c1f0a4a5",
        )

    def test_nested_key_order_is_irrelevant(self):
        original = extraction_fingerprint(**self.inputs)
        self.inputs["parsers"] = {"alpha": "1.0", "beta": "2.1"}
        self.inputs["settings"] = {
            "label": "café",
            "options": {"limit": 80, "trim": True},
        }
        self.assertEqual(original, extraction_fingerprint(**self.inputs))

    def test_effective_changes_affect_digest(self):
        original = extraction_fingerprint(**self.inputs).fingerprint
        for key, value in {
            "file_format": "md",
            "parsers": {"beta": "2.2", "alpha": "1.0"},
            "normalization": 4,
            "chunking": 3,
            "locator": 2,
            "settings": {"options": {"trim": False, "limit": 80}, "label": "café"},
        }.items():
            with self.subTest(key=key):
                changed = extraction_fingerprint(**(self.inputs | {key: value}))
                self.assertNotEqual(original, changed.fingerprint)

    def test_ocr_model_change(self):
        self.inputs["file_format"] = "pdf"
        models = {"eng": "a" * 64}
        self.inputs["ocr"] = {
            "renderer": "1.0",
            "engine": "5.5.6",
            "languages": ["eng"],
            "models": models,
        }
        original = extraction_fingerprint(**self.inputs)
        models["eng"] = "b" * 64
        self.assertNotEqual(
            original.fingerprint, extraction_fingerprint(**self.inputs).fingerprint
        )

    def test_rejects_ambiguous_settings(self):
        for value in (Path("local"), {1: "one"}, {"unordered"}, 0.1, float("nan")):
            with self.subTest(value=value), self.assertRaises(TypeError):
                extraction_fingerprint(
                    **(self.inputs | {"settings": {"nested": [value]}})
                )
