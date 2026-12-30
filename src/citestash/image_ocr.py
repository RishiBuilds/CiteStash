import hashlib
import os
import re
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from functools import cache
from importlib.metadata import version
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps

from .hashing import ExtractionFingerprint, extraction_fingerprint
from .revisions import Passage
from .scans import Extractor

MAX_PIXELS = 20_000_000
TIMEOUT = 30
DPI = 300
FORMATS = ("JPEG", "PNG", "WEBP", "BMP", "TIFF", "GIF")
EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".gif")


class OCRError(ValueError):
    pass


class OCRUnavailable(OCRError):
    pass


def _run(executable, args, *, pixels=b"", timeout=5):
    try:
        result = subprocess.run(
            [str(executable), *args],
            input=pixels,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=executable.parent,
            timeout=timeout,
            check=True,
            env={**os.environ, "OMP_THREAD_LIMIT": "1"},
        )
        return result.stdout.decode("utf-8")
    except subprocess.TimeoutExpired as exc:
        raise OCRError(f"Tesseract OCR timed out after {timeout} seconds") from exc
    except (OSError, subprocess.CalledProcessError, UnicodeError) as exc:
        raise OCRError(
            "Tesseract failed. Check the local runtime and traineddata files."
        ) from exc


def _image(data):
    try:
        with Image.open(BytesIO(data), formats=FORMATS) as src:
            if src.width * src.height > MAX_PIXELS:
                raise OCRError(f"Image exceeds {MAX_PIXELS:,} pixel limit")
            if getattr(src, "is_animated", False):
                raise OCRError("Multi-frame images are unsupported")
            oriented = ImageOps.exif_transpose(src)
            rgba = oriented.convert("RGBA")
            rgb = Image.new("RGB", rgba.size, "white")
            rgb.paste(rgba, mask=rgba.getchannel("A"))
            out = BytesIO()
            rgb.save(out, format="PNG")
            return out.getvalue(), rgb.size
    except Image.DecompressionBombError as exc:
        raise OCRError(f"Image exceeds {MAX_PIXELS:,} pixel limit") from exc
    except OCRError:
        raise
    except (OSError, ValueError, SyntaxError) as exc:
        raise OCRError("Corrupt or unsupported image") from exc


def _lines(tsv: str, width: int, height: int) -> Iterator[Passage]:
    lines = {}
    if not tsv.startswith("level\tpage_num\t"):
        raise OCRError("Invalid Tesseract TSV response")
    for row in tsv.splitlines()[1:]:
        fields = row.split("\t", 11)
        if fields[0] != "5":
            continue
        if len(fields) != 12:
            raise OCRError("Invalid Tesseract word")
        if not fields[11].strip():
            continue
        left, top, w, h = map(int, fields[6:10])
        right, bottom = left + w, top + h
        if not (0 <= left < right <= width and 0 <= top < bottom <= height):
            raise OCRError("Tesseract region outside oriented image")
        key = tuple(fields[1:5])
        lines.setdefault(key, []).append((left, top, right, bottom, fields[11]))
    for words in lines.values():
        left, top, right, bottom, text = zip(*words, strict=True)
        region = [min(left), min(top), max(right), max(bottom)]
        yield Passage(
            " ".join(text),
            {"type": "image", "width": width, "height": height, "region": region},
            "ocr",
        )


@dataclass(frozen=True)
class Engine:
    executable: Path
    tessdata: Path
    languages: str

    def extract(self, data: bytes) -> Iterator[Passage]:
        pixels, size = _image(data)
        yield from self.recognize(pixels, size, timeout=TIMEOUT)

    def recognize(
        self, pixels: bytes, size: tuple[int, int], *, timeout: float
    ) -> Iterator[Passage]:
        tsv = _run(
            self.executable,
            [
                "stdin",
                "stdout",
                "--tessdata-dir",
                str(self.tessdata),
                "-l",
                self.languages,
                "--psm",
                "6",
                "--dpi",
                str(DPI),
                "-c",
                "tessedit_create_tsv=1",
            ],
            pixels=pixels,
            timeout=timeout,
        )
        yield from _lines(tsv, *size)


@dataclass(frozen=True)
class OCR:
    profile: ExtractionFingerprint
    engine: Engine | None
    error: str = ""

    def require_engine(self) -> Engine:
        if self.engine is None:
            raise OCRUnavailable(self.error)
        return self.engine

    def image(self) -> Extractor:
        return Extractor(self.profile, lambda data: self.require_engine().extract(data))


def _configure(home: Path, root: Path, languages: str) -> OCR:
    if not home.is_absolute() or str(home).startswith(("\\\\", "//")):
        raise OCRUnavailable("CITESTASH_OCR_HOME must be an absolute local directory")
    home = home.resolve()
    exe = (
        home
        / "runtime"
        / ("Library/bin/tesseract.exe" if os.name == "nt" else "bin/tesseract")
    )
    tessdata = home / "tessdata"
    if (
        home.is_relative_to(root)
        or root.is_relative_to(home)
        or not exe.resolve().is_relative_to(home)
    ):
        raise OCRUnavailable("OCR tools must be outside the imported folder")
    if not exe.is_file():
        raise OCRUnavailable(
            "Tesseract is missing. Install the offline OCR bundle and set CITESTASH_OCR_HOME."
        )
    if not re.fullmatch(r"[A-Za-z0-9_]+(?:\+[A-Za-z0-9_]+)*", languages):
        raise OCRUnavailable("Invalid CITESTASH_OCR_LANGUAGES")
    models = {}
    for lang in languages.split("+"):
        path = tessdata / f"{lang}.traineddata"
        if not path.resolve().is_relative_to(home) or not path.is_file():
            raise OCRUnavailable(f"Tesseract language data missing: {lang}.traineddata")
        with path.open("rb") as stream:
            models[lang] = hashlib.file_digest(stream, "sha256").hexdigest()
    info = _run(exe, ["--version"]).splitlines()
    if not info or not info[0].startswith("tesseract "):
        raise OCRUnavailable("Cannot verify Tesseract version")
    available = _run(
        exe, ["--tessdata-dir", str(tessdata), "--list-langs"]
    ).splitlines()
    if not models.keys() <= set(available):
        raise OCRUnavailable("Tesseract cannot locate the requested language data")
    engine = Engine(exe, tessdata, languages)
    return OCR(
        extraction_fingerprint(
            file_format="image",
            extractor=1,
            parsers={
                "Pillow": version("Pillow"),
                "Tesseract": info[0].split(maxsplit=1)[1],
            },
            normalization=1,
            chunking=1,
            locator=1,
            settings={
                "orientation": "exif",
                "background": "white",
                "unit": "line",
                "max_pixels": MAX_PIXELS,
                "timeout": TIMEOUT,
            },
            ocr={
                "languages": languages.split("+"),
                "traineddata_sha256": models,
                "psm": 6,
                "dpi": DPI,
            },
        ),
        engine,
    )


def ocr_resolver(root: Path, default_home: Path):
    @cache
    def resolve():
        try:
            return _configure(
                Path(os.environ.get("CITESTASH_OCR_HOME", default_home)),
                root,
                os.environ.get("CITESTASH_OCR_LANGUAGES", "eng"),
            )
        except (OCRError, OSError) as exc:
            message = (
                str(exc)
                if isinstance(exc, OCRError)
                else "Cannot read local Tesseract installation"
            )

            return OCR(
                extraction_fingerprint(
                    file_format="image",
                    extractor=1,
                    parsers={},
                    normalization=1,
                    chunking=1,
                    locator=1,
                    settings={"unavailable": True},
                ),
                None,
                message,
            )

    return resolve
