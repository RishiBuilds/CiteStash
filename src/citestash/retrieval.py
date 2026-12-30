import json
import re
import sqlite3
from dataclasses import dataclass, field
from itertools import combinations

from .search import fetch_passage

_QUESTION_WORDS = """
    a an and are as at be been by can could did do does for from give had has
    have how i in is it many me my of on or our please should tell that the
    their there this to us was we were what when where which who whom whose
    why will with would you your
"""
_FILLER = frozenset(_QUESTION_WORDS.split())
_WINDOW = 4
_MAX_TERMS = 24


def _terms(question: str) -> list[str]:
    if not question.strip() or "\0" in question or len(question) > 2048:
        raise ValueError("Enter a non-empty question of at most 2048 characters")
    question = re.sub(r"['’]s\b", "", question.lower())
    question = re.sub(r"\bhow\s+(?:long|much|often|far)\b", " ", question)
    words = re.findall(r"[^\W_]+", question)
    terms = list(dict.fromkeys(word for word in words if word not in _FILLER))
    if len(terms) > _MAX_TERMS:
        raise ValueError(f"Use at most {_MAX_TERMS} distinct content words")
    return terms


_SEEDS = """
    WITH seeds AS MATERIALIZED (
        SELECT p.version_id,p.ordinal
        FROM passage_fts
        JOIN passages p ON p.row_id=passage_fts.rowid
        JOIN versions v ON v.id=p.version_id
        JOIN sources s ON s.id=v.source_id AND s.current_version_id=v.id
        WHERE passage_fts MATCH :query AND s.state='present'
        ORDER BY bm25(passage_fts),p.row_id LIMIT 64
    ), nearby AS MATERIALIZED (
        SELECT DISTINCT p.row_id
        FROM seeds JOIN passages p ON p.version_id=seeds.version_id
          AND p.ordinal BETWEEN seeds.ordinal-:radius AND seeds.ordinal+:radius
    ), matches AS (
        {matches}
    )
    SELECT p.row_id,p.version_id,p.id,p.ordinal,p.locator,m.term,m.score
    FROM matches m JOIN passages p ON p.row_id=m.row_id
    ORDER BY p.version_id,p.ordinal,m.term
"""
_MATCH = """
    SELECT n.row_id,{i} AS term,bm25(passage_fts) AS score
    FROM nearby n CROSS JOIN passage_fts
    WHERE passage_fts.rowid=n.row_id AND passage_fts MATCH :word{i}
"""


def _context(loc):
    kind = loc["type"]
    if kind == "jsonpath":
        path = loc["path"]
        member = re.search(r"\['(?:\\.|[^'\\])*'\]$", path)
        return kind, path[: member.start()] if member else path
    if kind == "paragraph":
        return kind, tuple(loc["headings"])
    if kind == "cells":
        return kind, loc["sheet"], tuple(re.findall(r"\d+", loc["range"]))
    if kind in ("page", "pdf_ocr"):
        return ("pdf",)
    return kind, loc.get("hidden")


@dataclass
class _Hit:
    row_id: int
    version: str
    passage: str
    ordinal: int
    context: tuple
    position: int
    terms: set[int] = field(default_factory=set)
    score: float = 0


def _candidates(db, terms):
    terms = [f'"{term}"' for term in terms]
    matches = " UNION ALL ".join(_MATCH.format(i=i) for i in range(len(terms)))
    params = {f"word{i}": term for i, term in enumerate(terms)}
    params.update(query=" OR ".join(terms), radius=_WINDOW)
    hits = {}
    for row, version, pid, ordinal, locator, term, score in db.execute(
        _SEEDS.format(matches=matches), params
    ):
        if row not in hits:
            loc = json.loads(locator)
            hits[row] = _Hit(
                row,
                version,
                pid,
                ordinal,
                _context(loc),
                loc.get("page", loc.get("slide", ordinal)),
            )
        hits[row].terms.add(term)
        hits[row].score += score
    return list(hits.values())


def _groups(hits):
    for i, first in enumerate(hits):
        yield (first,)
        nearby = []
        for other in hits[i + 1 : i + 1 + _WINDOW]:
            if (
                other.version != first.version
                or other.ordinal - first.ordinal > _WINDOW
            ):
                break
            if other.context != first.context:
                continue
            if first.context[0] != "jsonpath" and other.position - first.position > 2:
                continue
            nearby.append(other)
        for count in (1, 2):
            for extra in combinations(nearby, count):
                yield (first, *extra)


def retrieve(db: sqlite3.Connection, question: str) -> dict:
    terms = _terms(question)
    insufficient = {"status": "insufficient evidence", "passages": []}
    if not terms:
        return insufficient
    best = None
    selected = ()
    required = {
        i
        for i, term in enumerate(terms)
        if any(c.isdigit() for c in term) or term in {"no", "not", "never", "without"}
    }
    for group in _groups(_candidates(db, terms)):
        covered = set().union(*(hit.terms for hit in group))
        if len(covered) * 4 < len(terms) * 3 or not required <= covered:
            continue
        rank = (
            -len(covered),
            len(group),
            group[-1].ordinal - group[0].ordinal,
            sum(h.score for h in group),
            group[0].row_id,
        )
        if best is None or rank < best:
            best = rank
            selected = group
    if not selected:
        return insufficient
    passages = []
    for hit in selected:
        passage = fetch_passage(db, f"citestash:v1:{hit.version}:{hit.passage}")
        if not passage or not passage["is_current"] or passage["state"] != "present":
            return insufficient
        passages.append(passage)
    return {"status": "evidence", "passages": passages}
