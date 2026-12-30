import json
from collections.abc import Iterator

from .hashing import extraction_fingerprint
from .revisions import Passage
from .scans import Extractor

MAX_DEPTH = 64


class DuplicateKeyError(ValueError):
    pass


class NonFiniteNumberError(ValueError):
    pass


class JSONDepthError(ValueError):
    pass


class _Number(str):
    """Original token, distinct from a JSON string containing the same digits."""


def _check_depth(text: str) -> None:
    depth = 0
    quoted = escaped = False
    for char in text:
        if escaped:
            escaped = False
        elif quoted and char == "\\":
            escaped = True
        elif char == '"':
            quoted = not quoted
        elif not quoted:
            if char in "[{":
                depth += 1
                if depth > MAX_DEPTH:
                    raise JSONDepthError("JSON nesting limit exceeded")
            elif char in "]}":
                depth -= 1


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise DuplicateKeyError("Duplicate JSON object member")
        result[key] = value
    return result


def _reject_constant(token: str) -> None:
    raise NonFiniteNumberError("Non-finite JSON number")


def _literal(value: object) -> str:
    if isinstance(value, _Number):
        return str(value)
    literal = json.dumps(value, ensure_ascii=False, allow_nan=False)
    literal.encode("utf-8")
    return literal


def _leaves(value: object, path: str) -> Iterator[Passage]:
    if isinstance(value, dict) and value:
        for key, child in value.items():
            name = _literal(key)[1:-1].replace('\\"', '"').replace("'", "\\'")
            yield from _leaves(child, f"{path}['{name}']")
    elif isinstance(value, list) and value:
        for index, child in enumerate(value):
            yield from _leaves(child, f"{path}[{index}]")
    else:
        yield Passage(_literal(value), {"type": "jsonpath", "path": path}, "json")


def extract_json(data: bytes) -> Iterator[Passage]:
    text = data.decode("utf-8-sig", errors="strict")
    _check_depth(text)
    document = json.loads(
        text,
        object_pairs_hook=_unique_object,
        parse_int=_Number,
        parse_float=_Number,
        parse_constant=_reject_constant,
    )
    yield from _leaves(document, "$")


JSON_EXTRACTORS = {
    ".json": Extractor(
        extraction_fingerprint(
            file_format="json",
            extractor=2,
            parsers={"citestash.json_extract": "1"},
            normalization=1,
            chunking=1,
            locator=1,
            settings={
                "encoding": "utf-8-sig",
                "max_depth": MAX_DEPTH,
                "numbers": "verbatim",
                "duplicate_keys": "reject",
            },
        ),
        extract_json,
    )
}
