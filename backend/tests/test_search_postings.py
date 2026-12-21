import numpy as np
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.search.postings import Postings, load_postings
from ranker.search.sql import resolve_tsqueries


@pytest.mark.parametrize("query", ["", "'a' & 'b'", "'a' <-> 'b'", "'a':*", "'a' | ", "! 'a'"])
def test_unsupported_syntax(query: str) -> None:
    with pytest.raises(ValueError):
        Postings({}, {}, np.zeros(0, dtype=np.bool_)).scores(query, None, 1)


async def test_generated_fields_match_sql(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        ids = list(
            (
                await conn.execute(
                    text("""
                    INSERT INTO jobs
                      (source, source_job_id, url, title, skills_text, description_raw,
                       description_clean, content_hash, dedupe_key, normalizer_version)
                    SELECT 'test', i::text, 'https://example.org/' || i,
                       CASE WHEN i <= 2 THEN 'Python full-stack engineer' ELSE '' END,
                       CASE WHEN i <= 2 THEN 'cplusplus python python' ELSE '' END, '',
                       CASE WHEN i <= 3 THEN repeat('python ', 9) ELSE '' END,
                       i::text, i::text, 'test'
                    FROM generate_series(1,4) i RETURNING id
                    """)
                )
            ).scalars()
        )
        ids.reverse()
        index = await load_postings(conn, ids)
        assert not index.uncertain.any()
        for words, tokens in [
            ("Python python", []),
            ("full-stack engineer's C++", ["cplusplus"]),
            ("engineer Python", ["python", "cplusplus"]),
            ("", ["python"]),
            ("the", []),
        ]:
            tq, sq = await resolve_tsqueries(conn, words, tokens)
            expected = dict(
                (
                    await conn.execute(
                        text("""
                        SELECT id, coalesce(ts_rank_cd(tsv, CAST(:tq AS tsquery)), 0)
                          + 1.7::float8 * coalesce(ts_rank_cd(skills_tsv, CAST(:sq AS tsquery)), 0)
                        FROM jobs WHERE id = ANY(:ids)
                        """),
                        {"tq": tq, "sq": sq, "ids": ids},
                    )
                ).all()
            )
            scores = index.scores(tq, sq, 1.7)
            np.testing.assert_array_equal(scores, [expected[i] for i in ids])
            assert scores.dtype == np.float64


async def test_escaped_terms_and_uncertain_rows(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        await conn.execute(
            text("CREATE TEMP TABLE jobs(id bigint, tsv tsvector, skills_tsv tsvector)")
        )
        await conn.exec_driver_sql(
            r"""
            INSERT INTO jobs VALUES
              (1, $$'we''re':1A 'a\\b':2B$$::tsvector, NULL),
              (2, $$'a':1B 'b':1B$$::tsvector, NULL),
              (3, NULL, $$'x':16383$$::tsvector),
              (4, $$'stripped'$$::tsvector, NULL)
            """
        )
        index = await load_postings(conn, [1, 2, 3, 4, 5])
        assert index.uncertain.tolist() == [False, True, True, True, True]
        assert index.scores(r"'we''re' | 'a\\b' | 'we''re'", None, 1)[0] == float(np.float32(1.4))
