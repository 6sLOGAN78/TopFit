"""Bounded, generation-checked pruning for exact PostgreSQL retrieval.

The index never supplies a result row. SQL rechecks every candidate, scores
both legs, fuses, and hydrates in the same repeatable-read transaction.

While jobs change, search keeps the previous index until the next one is ready, because the
SQL path is many times slower. Closed jobs still cannot appear, and filters stay exact. A job
that is new or was edited may be missing until then, and so may one whose visible copy closed
or changed, because the index holds only the visible copy. If no index could be confirmed or built
for ``max_stale`` seconds, search returns to SQL.
"""

import asyncio
import math
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID
from weakref import WeakKeyDictionary

import numpy as np
import structlog
from numpy.typing import NDArray
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from ranker.search.config import Retrieval
from ranker.search.models import SearchFilters
from ranker.search.postings import Postings, load_postings

log = structlog.get_logger(__name__)
_MAX_ROWS = 60000
_REFRESH_S = 15
_REFRESH_MAX_S = 60
_REV = text("SELECT revision FROM search_generation WHERE singleton")
_ROWS = text("""
SELECT id, vector_send(embedding), city, cities, remote_type, seniority, employment_type,
       country_code='IN' OR
       (remote_type='remote' AND remote_eligibility IN ('worldwide','india','apac','unknown'))
       OR (country_code IS NULL AND remote_type <> 'remote'),
       remote_type='remote' AND remote_eligibility IN ('worldwide','india','apac'),
       floor(greatest(salary_min_inr_annual,salary_max_inr_annual)),
       salary_is_estimate, coalesce(posted_at,first_seen_at)
FROM jobs WHERE status='active' AND canonical_job_id IS NULL ORDER BY id
""")

type Mask = NDArray[np.bool_]
type Scores = NDArray[np.float64]
type Groups = dict[tuple[str, str], list[int]]


@dataclass(frozen=True)
class Projection:
    revision: UUID
    ids: NDArray[np.int64]
    vectors: NDArray[np.float32]
    norms: Scores
    postings: Postings
    groups: Groups
    geo: Mask
    remote: Mask
    salary: Scores
    estimated: Mask
    posted: Scores

    def eligible(
        self, f: SearchFilters, since: datetime | None, min_salary_inr: int | None = None
    ) -> Mask:
        def union(field: str, values: list[str]) -> Mask:
            mask = np.zeros(len(self.ids), dtype=np.bool_)
            for value in values:
                mask[self.groups.get((field, value), [])] = True
            return mask

        if f.cities:
            keep = union("city", f.cities)
            if f.remote_ok:
                keep |= self.remote
        else:
            keep = self.geo.copy()
        if f.work_modes:
            keep &= union("mode", [*f.work_modes])
        if f.seniority:
            keep &= union("level", [*f.seniority, "unknown"])
        if f.employment_types:
            keep &= union("job", [*f.employment_types, "unknown"])
        # An exact annual floor (profile preference) wins over whole-lakh chips, matching SQL.
        floor = min_salary_inr
        if floor is None and f.min_salary_lpa is not None:
            floor = f.min_salary_lpa * 100000
        if floor is not None:
            keep &= self.salary >= floor
            if f.exclude_estimates:
                keep &= ~self.estimated
        if since:
            keep &= self.posted >= since.timestamp()
        return keep

    def shortlist(
        self,
        filters: SearchFilters,
        since: datetime | None,
        tq: str | None,
        sq: str | None,
        qvec: list[float] | None,
        ret: Retrieval,
        *,
        unfiltered: bool = False,
        min_salary_inr: int | None = None,
    ) -> dict[str, list[int]]:
        keep = (
            np.ones(len(self.ids), dtype=np.bool_)
            if unfiltered
            else self.eligible(filters, since, min_salary_inr)
        )
        lex_k = ret.set_aside_universe_k if unfiltered else ret.lexical_k
        vec_k = ret.set_aside_universe_k if unfiltered else ret.vector_k
        result: dict[str, list[int]] = {}
        if tq or sq:
            if sq and ret.skill_rank_weight <= 0:
                raise ValueError("non-positive skill weight")
            scores = self.postings.scores(tq, sq, ret.skill_rank_weight)
            unknown = self.postings.uncertain
            rows = np.flatnonzero(keep & ~unknown & (scores > 0))
            # ids are ascending so stable sorting preserves SQL's tie break.
            top = rows[np.argsort(-scores[rows], kind="stable")[:lex_k]]
            result["lex_ids"] = self.ids[top].tolist() + self.ids[keep & unknown].tolist()
        if qvec is not None:
            query = np.asarray(qvec, dtype=np.float32)
            norm = float(np.linalg.norm(query))
            if not 1e-6 < norm < 1e6:
                raise ValueError("unsafe query norm")
            # Scan all 384 coordinates. The SQL oracle re-scores the full
            # boundary band to cover float32 accumulation and normalization
            # error (384 * 2^-24 per reduction), including ties.
            similarity = np.einsum("ij,j->i", self.vectors, query) / self.norms / norm
            valid = keep & np.isfinite(self.norms)
            values = similarity[valid]
            if len(values) > vec_k:
                threshold = np.partition(values, -vec_k)[-vec_k]
                valid &= similarity >= threshold - 0.001
            result["vec_ids"] = self.ids[valid].tolist()
        return result


async def _load(conn: AsyncConnection, revision: UUID) -> Projection:
    size = int(
        (
            await conn.execute(
                text("SELECT count(*) FROM jobs WHERE status='active' AND canonical_job_id IS NULL")
            )
        ).scalar_one()
    )
    if size > _MAX_ROWS:
        raise ValueError("projection size limit")
    ids: list[int] = []
    vectors = np.zeros((size, 384), dtype=np.float32)
    norms = np.full(size, np.inf, dtype=np.float64)
    groups: Groups = defaultdict(list)
    geo = np.zeros(size, dtype=np.bool_)
    remote = geo.copy()
    estimated = geo.copy()
    salary = np.full(size, np.inf, dtype=np.float64)
    posted = np.zeros(size, dtype=np.float64)
    async with conn.stream(_ROWS) as rows:
        async for row in rows:
            i = len(ids)
            ids.append(row[0])
            if row[1] is not None:
                vectors[i] = np.frombuffer(row[1], dtype=">f4", offset=4)
                norms[i] = np.linalg.norm(vectors[i])
                if not 1e-6 < norms[i] < 1e6:
                    raise ValueError("unsafe vector norm")
            for city in set(row[3]) | {row[2]}:
                if city:
                    groups["city", city].append(i)
            for field, value in zip(("mode", "level", "job"), row[4:7], strict=True):
                groups[field, value].append(i)
            geo[i] = bool(row[7])
            remote[i] = bool(row[8])
            if row[9] is not None:
                salary[i] = float(row[9])
            estimated[i] = row[10]
            posted[i] = row[11].timestamp()
    if len(ids) != size:
        raise ValueError("incomplete projection")
    postings = await load_postings(conn, ids)
    return Projection(
        revision,
        np.asarray(ids, dtype=np.int64),
        vectors,
        norms,
        postings,
        groups,
        geo,
        remote,
        salary,
        estimated,
        posted,
    )


_cache: WeakKeyDictionary[AsyncEngine, Projection] = WeakKeyDictionary()
_locks: WeakKeyDictionary[AsyncEngine, asyncio.Lock] = WeakKeyDictionary()
# When the cached index was last known to match the jobs table (monotonic seconds).
_confirmed: WeakKeyDictionary[AsyncEngine, float] = WeakKeyDictionary()


def current(engine: AsyncEngine) -> Projection | None:
    return _cache.get(engine)


async def warm(engine: AsyncEngine) -> None:
    """Publish a complete snapshot only. Missing migration or build errors leave SQL available."""
    lock = _locks.setdefault(engine, asyncio.Lock())
    if lock.locked():
        return
    async with lock:
        try:
            asked = time.monotonic()
            async with engine.begin() as conn:
                await conn.execute(
                    text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                )
                revision = (await conn.execute(_REV)).scalar_one_or_none()
                old = current(engine)
                if old and old.revision == revision:
                    _confirmed[engine] = asked
                if revision is None or (old and old.revision == revision):
                    return
                started = time.monotonic()
                projection = await _load(conn, revision)
            _cache[engine] = projection
            _confirmed[engine] = asked
            log.info(
                "projection_ready", rows=len(projection.ids), seconds=time.monotonic() - started
            )
        except Exception as exc:
            log.warning("projection_unavailable", error_type=type(exc).__name__)


async def refresh(engine: AsyncEngine) -> None:
    pause = float(_REFRESH_S)
    while True:
        await asyncio.sleep(pause)
        started = time.monotonic()
        await warm(engine)
        # During a long import every index is out of date at once, so a slow build gets a rest.
        pause = min(_REFRESH_MAX_S, max(_REFRESH_S, 2 * (time.monotonic() - started)))


async def checked(conn: AsyncConnection, max_stale: float = 0) -> Projection | None:
    """The index to use in this transaction, or None for plain SQL."""
    projection = current(conn.engine)
    if projection is None:
        return None
    await conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
    try:
        async with conn.begin_nested():
            revision = (await conn.execute(_REV)).scalar_one_or_none()
    except Exception as exc:
        log.warning("projection_check_failed", error_type=type(exc).__name__)
        return None
    if revision == projection.revision:
        return projection
    age = time.monotonic() - _confirmed.get(conn.engine, -math.inf)
    return projection if revision is not None and age < max_stale else None
