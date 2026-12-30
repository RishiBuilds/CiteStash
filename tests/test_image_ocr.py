import hashlib
import json
import os
import subprocess
import sysconfig
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFont

from citestash.image_ocr import (
    TIMEOUT,
    Engine,
    OCRError,
    OCRUnavailable,
    _configure,
    _image,
    _lines,
)
from citestash.search import fetch_passage
from citestash.vault import open_vault


def fixture():
    upright = Image.new("RGB", (760, 220), "white")
    ImageDraw.Draw(upright).text(
        (45, 55), "ORBIT 742", fill="black", font=ImageFont.load_default(size=88)
    )
    raw = upright.transpose(Image.Transpose.ROTATE_90)
    exif = Image.Exif()
    exif[274] = 6
    out = BytesIO()
    raw.save(out, format="PNG", exif=exif)
    return out.getvalue()


class ImageOCRTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = self.base / "Research"
        self.root.mkdir()
        self.vault = self.base / "vault"
        self.image = self.root / "sample.PNG"
        self.image.write_bytes(fixture())
        self.home = self.base / "tools"

    def cli(self, home, *args, status=0):
        command = Path(sysconfig.get_path("scripts")) / "citestash"
        result = subprocess.run(
            [str(command), *args, "--vault", str(self.vault)],
            env={
                **os.environ,
                "CITESTASH_OCR_HOME": str(home),
                "CITESTASH_OCR_LANGUAGES": "eng",
            },
            cwd=self.base,
            capture_output=True,
            encoding="utf-8",
            timeout=50,
            check=False,
        )
        self.assertEqual(result.returncode, status, result.stderr)
        return result

    def test_missing_engine_leaves_no_version_and_continues(self):
        (self.root / "valid.txt").write_bytes(b"other evidence")
        result = self.cli(self.home, "import", str(self.root), status=1)
        self.assertIn("Tesseract is missing", result.stderr)
        self.assertIn("failed=1", result.stdout)
        self.assertIn("added=1", result.stdout)
        with open_vault(self.vault, read_only=True) as db:
            self.assertEqual(
                db.execute(
                    "SELECT current_version_id,state FROM sources WHERE relative_path='sample.PNG'"
                ).fetchone(),
                (None, "failed"),
            )
            self.assertEqual(
                db.execute("SELECT code FROM import_errors").fetchone(),
                ("OCRUnavailable",),
            )
            self.assertEqual(
                db.execute("SELECT count(*) FROM versions").fetchone(), (1,)
            )

    def test_exif_limits_and_timeout(self):
        pixels, size = _image(self.image.read_bytes())
        self.assertEqual(size, (760, 220))
        with Image.open(BytesIO(pixels)) as img:
            self.assertNotIn(274, img.getexif())
        engine = Engine(self.home / "tesseract", self.home / "tessdata", "eng")
        with patch("citestash.image_ocr.subprocess.run") as run:
            with (
                patch("citestash.image_ocr.MAX_PIXELS", 100),
                self.assertRaisesRegex(OCRError, "pixel limit"),
            ):
                list(engine.extract(fixture()))
            with self.assertRaisesRegex(OCRError, "Corrupt"):
                list(engine.extract(b"invalid"))
            run.assert_not_called()
            run.side_effect = subprocess.TimeoutExpired("tesseract", TIMEOUT)
            with self.assertRaisesRegex(OCRError, "timed out"):
                list(engine.extract(fixture()))
            self.assertEqual(run.call_args.kwargs["timeout"], TIMEOUT)
            self.assertEqual(run.call_args.kwargs["input"], pixels)

    def test_line_regions_include_left_top_and_exclude_right_bottom(self):
        tsv = (
            "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
            "5\t1\t1\t1\t1\t1\t0\t1\t10\t8\t95\tFirst\n"
            "5\t1\t1\t1\t1\t2\t14\t0\t6\t8\t90\tline\n"
            "5\t1\t1\t1\t2\t1\t2\t11\t18\t9\t97\tSecond\n"
        )
        first, second = _lines(tsv, 20, 20)
        self.assertEqual(first.body, "First line")
        self.assertEqual(
            first.locator,
            {"type": "image", "width": 20, "height": 20, "region": [0, 0, 20, 9]},
        )
        self.assertEqual(second.locator["region"], [2, 11, 20, 20])
        with self.assertRaises(OCRError):
            list(_lines(tsv, 19, 20))

    def test_fingerprint_tracks_engine_and_language_data(self):
        exe = (
            self.home
            / "runtime"
            / ("Library/bin/tesseract.exe" if os.name == "nt" else "bin/tesseract")
        )
        exe.parent.mkdir(parents=True)
        exe.touch()
        model = self.home / "tessdata/eng.traineddata"
        model.parent.mkdir()
        with self.assertRaisesRegex(OCRUnavailable, "language data missing"):
            _configure(self.home, self.root, "eng")

        def profile(release):
            with patch(
                "citestash.image_ocr._run",
                side_effect=[f"tesseract {release}\n", "eng\n"],
            ):
                return _configure(self.home, self.root, "eng").profile

        model.write_bytes(b"model A")
        initial = profile("5.5.6")
        self.assertNotEqual(initial.fingerprint, profile("5.5.7").fingerprint)
        model.write_bytes(b"model B")
        self.assertNotEqual(initial.fingerprint, profile("5.5.6").fingerprint)

    def test_real_tesseract_retry_search_citation_and_unchanged(self):
        configured = os.environ.get("CITESTASH_OCR_HOME")
        if not configured and os.environ.get("CITESTASH_REQUIRE_OCR") != "1":
            self.skipTest("Set CITESTASH_OCR_HOME to exercise native Tesseract")
        self.assertTrue(configured, "CI must provide the verified OCR bundle")
        home = Path(configured)
        original = self.image.read_bytes()
        self.cli(self.home, "import", str(self.root), status=1)
        with open_vault(self.vault, read_only=True) as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM versions").fetchone(), (0,)
            )
        self.assertIn("added=1", self.cli(home, "import", str(self.root)).stdout)
        [hit] = json.loads(self.cli(home, "search", "ORBIT", "--json").stdout)
        self.assertEqual(hit["method"], "ocr")
        self.assertIn("OCR · 760×220 px", hit["citation"])
        self.assertIn(hit["citation"], self.cli(home, "search", "ORBIT").stdout)
        loc = hit["locator"]
        self.assertEqual((loc["width"], loc["height"]), (760, 220))
        lft, top, right, bottom = loc["region"]
        self.assertTrue(0 <= lft < 100 and 400 < right <= 760)
        self.assertTrue(0 <= top < 100 < bottom <= 220)
        self.assertIn("unchanged=1", self.cli(home, "import", str(self.root)).stdout)
        self.assertEqual(self.image.read_bytes(), original)
        with open_vault(self.vault, read_only=True) as db:
            saved = fetch_passage(db, hit["citation_id"])
            self.assertEqual(saved["body"], "ORBIT 742")
            self.assertEqual(saved["locator"], loc)
            manifest = json.loads(
                db.execute("SELECT manifest FROM versions").fetchone()[0]
            )
            self.assertEqual(manifest["parsers"]["Tesseract"], "5.5.6")
            self.assertEqual(manifest["ocr"]["languages"], ["eng"])
            digest = hashlib.sha256(
                (home / "tessdata/eng.traineddata").read_bytes()
            ).hexdigest()
            self.assertEqual(manifest["ocr"]["traineddata_sha256"], {"eng": digest})
