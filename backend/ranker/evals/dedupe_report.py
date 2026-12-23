"""Duplicate-grouping report (ING-10): merges, suspected false merges, suspected misses.

Read-only. It prints ids, sources and titles, never description text. Neither number is an
accuracy figure: a low description similarity only says "look at this pair", and a near miss
may be two genuinely different jobs.
"""

import re
from collections import Counter
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from ranker.ingest.hashing import dedupe_key

FLAG_BELOW = 0.2
MIN_DESCRIPTION_CHARS = 200
SHINGLE_WORDS = 5
TITLE_SIMILARITY = 0.6
PAGE = 200

_WORD = re.compile(r"\w+")

_MERGED = text(
    "SELECT d.id, c.id, d.source, c.source, d.title, c.title, "
    "d.description_clean, c.description_clean, "
    "d.description_truncated OR c.description_truncated "
    "FROM jobs d JOIN jobs c ON c.id = d.canonical_job_id "
    "WHERE d.status = 'active' AND d.id > :last ORDER BY d.id LIMIT :n"
)
_NEAR = text(
    "SELECT a.id, b.id, a.source, b.source, a.title, b.title, a.seniority, b.seniority, "
    "a.city, b.city, a.remote_type, b.remote_type "
    "FROM jobs a JOIN jobs b ON b.company_id = a.company_id AND a.source < b.source "
    "WHERE a.status = 'active' AND a.canonical_job_id IS NULL "
    "AND b.status = 'active' AND b.canonical_job_id IS NULL "
    "AND a.dedupe_key <> b.dedupe_key "
    "AND similarity(a.title, b.title) >= :min ORDER BY a.id, b.id"
)


def _shingles(value: str) -> set[tuple[str, ...]]:
    words = _WORD.findall(value.lower())
    return {tuple(words[i : i + SHINGLE_WORDS]) for i in range(len(words) - SHINGLE_WORDS + 1)}


def shingle_similarity(a: str, b: str) -> float | None:
    """Jaccard similarity over 5-word shingles; None when either text has no shingle."""
    left, right = _shingles(a), _shingles(b)
    if not left or not right:
        return None
    return len(left & right) / len(left | right)


def _title_key(title: str) -> str:
    """The title part of the key alone, so level words and punctuation do not count."""
    return dedupe_key("", title, "", "")


async def _merged(conn: AsyncConnection) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    counts: dict[str, Counter[str]] = {}
    flagged: list[dict[str, Any]] = []
    last = 0
    while True:
        rows = (await conn.execute(_MERGED, {"last": last, "n": PAGE})).all()
        if not rows:
            break
        last = int(rows[-1][0])
        for hidden, shown, src_a, src_b, title_a, title_b, desc_a, desc_b, truncated in rows:
            sources = "+".join(sorted((str(src_a), str(src_b))))
            tally = counts.setdefault(sources, Counter())
            tally["merged"] += 1
            score = None
            if not truncated and min(len(desc_a), len(desc_b)) >= MIN_DESCRIPTION_CHARS:
                score = shingle_similarity(desc_a, desc_b)
            if score is None:
                tally["not_comparable"] += 1
                continue
            tally["compared"] += 1
            if score < FLAG_BELOW:
                tally["flagged"] += 1
                flagged.append(
                    {
                        "hidden_id": int(hidden),
                        "shown_id": int(shown),
                        "sources": sources,
                        "hidden_title": str(title_a),
                        "shown_title": str(title_b),
                        "similarity": round(score, 3),
                    }
                )
    by_pair = [
        {
            "sources": sources,
            "merged": c["merged"],
            "compared": c["compared"],
            "not_comparable": c["not_comparable"],
            "flagged": c["flagged"],
            "flagged_share": round(c["flagged"] / c["compared"], 3) if c["compared"] else None,
        }
        for sources, c in sorted(counts.items())
    ]
    return by_pair, flagged


async def _near_misses(conn: AsyncConnection) -> dict[str, Any]:
    pairs: list[dict[str, Any]] = []
    by_difference: Counter[str] = Counter()
    by_sources: Counter[str] = Counter()
    one_unknown = one_city = 0
    for row in await conn.execute(_NEAR, {"min": TITLE_SIMILARITY}):
        id_a, id_b, src_a, src_b, title_a, title_b, sen_a, sen_b, city_a, city_b, rt_a, rt_b = row
        place_a, place_b = str(city_a or rt_a), str(city_b or rt_b)
        differs: list[str] = []
        if _title_key(str(title_a)) != _title_key(str(title_b)):
            differs.append("title")
        if sen_a != sen_b:
            differs.append("seniority")
            one_unknown += "unknown" in (sen_a, sen_b)
        if place_a.lower() != place_b.lower():
            differs.append("location")
            one_city += bool(city_a) != bool(city_b)
        # No visible difference means a stored key is stale; the daily sweep repairs it.
        by_difference["+".join(differs) or "stale_key"] += 1
        sources = f"{src_a}+{src_b}"
        by_sources[sources] += 1
        pairs.append(
            {
                "ids": [int(id_a), int(id_b)],
                "sources": sources,
                "titles": [str(title_a), str(title_b)],
                "seniority": [str(sen_a), str(sen_b)],
                "locations": [place_a, place_b],
                "differs": differs,
            }
        )
    return {
        "total": len(pairs),
        "by_difference": dict(sorted(by_difference.items())),
        "by_source_pair": dict(sorted(by_sources.items())),
        "seniority_unknown_on_one_side": one_unknown,
        "city_on_one_side_only": one_city,
        "pairs": pairs,
    }


async def dedupe_report(conn: AsyncConnection) -> dict[str, Any]:
    """Build the report. The connection's current transaction becomes READ ONLY."""
    await conn.execute(text("SET TRANSACTION READ ONLY"))
    active, visible = (
        await conn.execute(
            text(
                "SELECT count(*), count(*) FILTER (WHERE canonical_job_id IS NULL) "
                "FROM jobs WHERE status = 'active'"
            )
        )
    ).one()
    by_pair, flagged = await _merged(conn)
    return {
        "active_rows": int(active),
        "visible_rows": int(visible),
        "merged_pairs": sum(p["merged"] for p in by_pair),
        "by_source_pair": by_pair,
        "flagged": flagged,
        "near_misses": await _near_misses(conn),
    }


def report_text(report: dict[str, Any]) -> str:
    near = report["near_misses"]
    lines = [
        f"active rows: {report['active_rows']}, visible: {report['visible_rows']}, "
        f"merged pairs: {report['merged_pairs']}",
        *(
            f"  {p['sources']}: merged {p['merged']}, compared {p['compared']}, "
            f"not comparable {p['not_comparable']}, flagged {p['flagged']}"
            for p in report["by_source_pair"]
        ),
        f"near misses (same company, other source): {near['total']}",
        *(f"  differs in {part}: {n}" for part, n in near["by_difference"].items()),
        "Flags and near misses are for review, not accuracy figures. --json lists the pairs.",
    ]
    return "\n".join(lines)
