"""Compact covers for the plain OR queries produced by search.sql."""

import re
from collections import defaultdict
from dataclasses import dataclass
from struct import Struct

import numpy as np
from numpy.typing import NDArray
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

# PostgreSQL doubles embedded quotes and backslashes in both output formats.
_QUOTED = r"'((?:[^'\\]|''|\\\\)+)'"
_TERM = re.compile(_QUOTED)
_ENTRY = re.compile(_QUOTED + r":([0-9AB,]+)(?: |$)")
# One posting per (lexeme, job), hence unique row indices within each list.
_RECORD = Struct("=Id")
_DTYPE = np.dtype([("row", "=u4"), ("weight", "=f8")])
# ts_rank_cd uses real weights and a double accumulator.
_B = float(np.float32(0.4))
_D = float(np.float32(0.1))

type _Index = dict[str, bytearray]


def _unquote(value: str) -> str:
    return value.replace("''", "'").replace("\\\\", "\\")


def _terms(query: str | None) -> set[str]:
    terms: set[str] = set()
    if query is None:
        return terms
    offset = 0
    while True:
        match = _TERM.match(query, offset)
        if not match:
            raise ValueError("expected a quoted tsquery lexeme")
        terms.add(_unquote(match[1]))
        offset = match.end()
        if offset == len(query):
            return terms
        if not query.startswith(" | ", offset):
            raise ValueError("only plain OR tsqueries are supported")
        offset += 3


def _add(index: _Index, row: int, vector: str, *, skills: bool) -> bool:
    """Return False if independent one-position covers cannot be guaranteed."""
    seen: set[str] = set()
    offset = 0
    while offset < len(vector):
        entry = _ENTRY.match(vector, offset)
        if not entry:
            return False
        offset = entry.end()
        positions = entry[2].split(",")
        count = len(positions)
        if count >= 256:
            return False
        before = len(seen)
        if skills:
            if "A" in entry[2] or "B" in entry[2]:
                return False
            seen.update(positions)
            weight = count * _D
        else:
            seen.update(p[:-1] for p in positions)
            title = entry[2].count("A")
            if title + entry[2].count("B") != count:
                return False
            weight = title + (count - title) * _B
        if len(seen) != before + count or "16383" in seen:
            return False
        index[_unquote(entry[1])].extend(_RECORD.pack(row, weight))
    return True


def _rank(index: _Index, query: str | None, size: int) -> NDArray[np.float64]:
    scores = np.zeros(size, dtype=np.float64)
    for term in _terms(query):
        if records := index.get(term):
            hits = np.frombuffer(records, dtype=_DTYPE)
            scores[hits["row"]] += hits["weight"]
    return scores.astype(np.float32).astype(np.float64)


@dataclass(frozen=True)
class Postings:
    """Scores follow the supplied id order. Always rerank uncertain rows in SQL."""

    _text: _Index
    _skills: _Index
    uncertain: NDArray[np.bool_]

    def scores(self, tq: str | None, sq: str | None, skill_weight: float) -> NDArray[np.float64]:
        size = self.uncertain.size
        return _rank(self._text, tq, size) + skill_weight * _rank(self._skills, sq, size)


_VECTORS = text(
    "SELECT id, tsv::text, skills_tsv::text FROM jobs WHERE id = ANY(CAST(:ids AS bigint[]))"
)


async def load_postings(conn: AsyncConnection, ids: list[int]) -> Postings:
    rows = {job_id: i for i, job_id in enumerate(ids)}
    uncertain = np.ones(len(ids), dtype=np.bool_)
    words: _Index = defaultdict(bytearray)
    skills: _Index = defaultdict(bytearray)
    remaining_bytes = 128 * 1024 * 1024
    remaining_entries = 7_000_000
    async with conn.stream(_VECTORS.execution_options(yield_per=32), {"ids": ids}) as result:
        async for job_id, vector, skill_vector in result:
            # Bound both high-cardinality vocabulary and repeated postings.
            for value in (vector, skill_vector):
                if value:
                    remaining_bytes -= len(value.encode())
                    remaining_entries -= value.count(":")
            if min(remaining_bytes, remaining_entries) < 0 or len(words) + len(skills) > 200_000:
                raise ValueError("postings size limit")
            row = rows[job_id]
            uncertain[row] = not (
                _add(words, row, vector or "", skills=False)
                and _add(skills, row, skill_vector or "", skills=True)
            )
    return Postings(words, skills, uncertain)
