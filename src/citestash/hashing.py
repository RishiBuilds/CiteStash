import json
from dataclasses import dataclass
from hashlib import sha256
from typing import BinaryIO


@dataclass(frozen=True)
class ContentHash:
    sha256: bytes
    byte_count: int


def hash_content(source: BinaryIO) -> ContentHash:
    position = source.tell()
    digest = sha256()
    size = 0
    try:
        source.seek(0)
        while block := source.read(1024 * 1024):
            digest.update(block)
            size += len(block)
    finally:
        source.seek(position)
    return ContentHash(digest.digest(), size)


@dataclass(frozen=True)
class ExtractionFingerprint:
    fingerprint: bytes
    manifest: str


def _validate_json(value: object) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("Manifest keys must be strings")
            _validate_json(item)
    elif isinstance(value, list):
        for item in value:
            _validate_json(item)
    elif value is not None and not isinstance(value, str | int | bool):
        raise TypeError("Use portable JSON values and decimal strings for fractions")


def extraction_fingerprint(
    *,
    file_format: str,
    extractor: int,
    parsers: dict[str, str],
    normalization: int,
    chunking: int,
    locator: int,
    settings: dict[str, object],
    ocr: dict[str, object] | None = None,
) -> ExtractionFingerprint:

    inputs = {
        "format": file_format,
        "extractor": extractor,
        "parsers": parsers,
        "normalization": normalization,
        "chunking": chunking,
        "locator": locator,
        "settings": settings,
    }
    if ocr is not None:
        inputs["ocr"] = ocr
    _validate_json(inputs)
    manifest = json.dumps(
        inputs,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return ExtractionFingerprint(sha256(manifest.encode("utf-8")).digest(), manifest)
