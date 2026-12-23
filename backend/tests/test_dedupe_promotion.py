"""Every expiry path promotes the next duplicate, proved through ``search()`` (ING-10)."""

import shutil
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import httpx
import pytest
import respx
import yaml
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.config_loader import clear_config_cache, config_dir
from ranker.embeddings.embedder import FakeEmbedder
from ranker.ingest import boards, dedupe
from ranker.ingest.dedupe import recompute_dedupe, sweep_dedupe
from ranker.ingest.enrich import apply_enrichment
from ranker.ingest.expiry import ExpiryConfig, expire_ttl, reactivate_run
from ranker.ingest.hashing import dedupe_key
from ranker.ingest.pipeline import run_ingest
from ranker.ingest.sources.base import FetchResult, RawJob
from ranker.llm.schemas import JobEnrichment
from ranker.search.service import SearchRequest, search
from ranker.settings import get_settings
from ranker.tasks import queue
from ranker.tasks.handlers import build_handlers
from tests.fixtures.search.jobs_seed import add_job

pytestmark = pytest.mark.usefixtures("clean_db")

TITLE = "Backend Engineer"
TTL = ExpiryConfig(ttl_days=30)


async def place(
    engine: AsyncEngine,
    *,
    source: str,
    posted_days_ago: float = 1,
    seniority: str = "unknown",
    scope: str = "all",
    sid: str | None = None,
    title: str = TITLE,
    city: str = "Pune",
) -> int:
    """One searchable job with the real dedupe key for its fields."""
    jid = await add_job(
        engine,
        title=title,
        skills=["Python"],
        description="python backend services",
        company="acme",
        source=source,
        city=city,
        country_code="IN",
        seniority=seniority,
        posted_days_ago=posted_days_ago,
    )
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE jobs SET dedupe_key = :k, source_scope = :sc, "
                "source_job_id = COALESCE(CAST(:sid AS text), source_job_id) WHERE id = :i"
            ),
            {"k": dedupe_key("acme", title, seniority, city), "sc": scope, "sid": sid, "i": jid},
        )
    return jid


async def group(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        keys = [str(r[0]) for r in await conn.execute(text("SELECT dedupe_key FROM jobs"))]
        await recompute_dedupe(conn, keys)


async def found(engine: AsyncEngine) -> set[int]:
    page = await search(
        engine, FakeEmbedder(), None, get_settings(), SearchRequest(q="python backend")
    )
    return {item.id for item in page.items}


async def column(engine: AsyncEngine, job_id: int, name: str) -> Any:
    async with engine.connect() as conn:
        row = await conn.execute(text("SELECT * FROM jobs WHERE id = :i"), {"i": job_id})
        return row.mappings().one()[name]


async def new_run(engine: AsyncEngine, source: str) -> int:
    async with engine.begin() as conn:
        row = await conn.execute(
            text(
                "INSERT INTO ingest_runs (source, status, fetched, started_at, finished_at, notes) "
                "VALUES (:s, 'succeeded', 1, now(), now(), "
                'CAST(\'{"scope_counts": {"all": 1}}\' AS jsonb)) RETURNING id'
            ),
            {"s": source},
        )
        return int(row.scalar_one())


@pytest.fixture
def job_updates(engine: AsyncEngine) -> list[str]:
    """Every UPDATE of jobs that sets grouping columns."""
    seen: list[str] = []

    def record(_c: Any, _cur: Any, sql: str, *_: Any) -> None:
        if "UPDATE jobs" in sql and ("canonical_job_id" in sql or "group_sources" in sql):
            seen.append(sql)

    event.listen(engine.sync_engine, "before_cursor_execute", record)
    return seen


# --- expiry paths ----------------------------------------------------------------------------


async def test_ttl_sweep_promotes_the_duplicate(engine: AsyncEngine) -> None:
    dup = await place(engine, source="greenhouse", posted_days_ago=50)
    canon = await place(engine, source="adzuna", posted_days_ago=40)
    await group(engine)
    assert await found(engine) == {canon}
    n = await expire_ttl(engine, source="adzuna", cfg=TTL, now=datetime.now(UTC))
    assert n == 1
    assert await column(engine, dup, "canonical_job_id") is None
    assert await column(engine, dup, "group_sources") == ["greenhouse"]
    assert await found(engine) == {dup}


async def test_ttl_unseen_rule_promotes_the_duplicate(engine: AsyncEngine) -> None:
    dup = await place(engine, source="greenhouse", posted_days_ago=5)
    canon = await place(engine, source="adzuna", posted_days_ago=1)
    await group(engine)
    cfg = ExpiryConfig(ttl_days=30, unseen_days=3)
    later = datetime.now(UTC) + timedelta(days=4)
    assert await expire_ttl(engine, source="adzuna", cfg=cfg, now=later, healthy=True) == 1
    assert await column(engine, canon, "status") == "expired"
    assert await found(engine) == {dup}


async def test_ttl_sweep_without_expiry_leaves_groups_alone(
    engine: AsyncEngine, job_updates: list[str]
) -> None:
    await place(engine, source="greenhouse", posted_days_ago=3)
    await place(engine, source="adzuna", posted_days_ago=1)
    await group(engine)
    job_updates.clear()
    assert await expire_ttl(engine, source="adzuna", cfg=TTL, now=datetime.now(UTC)) == 0
    assert job_updates == []


async def test_board_drop_promotes_and_reactivation_restores(
    engine: AsyncEngine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dest = tmp_path / "config"
    shutil.copytree(config_dir(), dest)
    data = yaml.safe_load((dest / "sources.yaml").read_text())
    for ats in ("greenhouse", "lever", "ashby"):
        data[ats]["seeds"] = ["g1"] if ats == "greenhouse" else []
    data["greenhouse"]["india_candidates"] = []
    (dest / "sources.yaml").write_text(yaml.safe_dump(data))
    monkeypatch.setenv("CONFIG_DIR", str(dest))
    clear_config_cache()

    async def no_sleep(_: float) -> None:
        return None

    canon = await place(engine, source="greenhouse", scope="g1", posted_days_ago=1)
    dup = await place(engine, source="remotive", posted_days_ago=2)
    await group(engine)
    assert await found(engine) == {canon}
    try:
        with respx.mock(assert_all_called=False) as router:
            router.get("https://boards-api.greenhouse.io/v1/boards/g1/jobs").mock(
                httpx.Response(404)
            )
            result = await boards.run_board_maintenance(engine, get_settings(), sleep=no_sleep)
    finally:
        monkeypatch.undo()
        clear_config_cache()
    assert [d["slug"] for d in result.dropped] == ["g1"]
    assert await column(engine, dup, "canonical_job_id") is None
    assert await found(engine) == {dup}

    run_id = await column(engine, canon, "expired_by_run_id")
    assert await reactivate_run(engine, run_id) == 1
    assert await column(engine, dup, "canonical_job_id") == canon
    assert await column(engine, canon, "group_sources") == ["greenhouse", "remotive"]
    assert await found(engine) == {canon}


async def test_reactivation_restores_the_original_canonical(engine: AsyncEngine) -> None:
    canon = await place(engine, source="greenhouse", posted_days_ago=1)
    dup = await place(engine, source="remotive", posted_days_ago=2)
    run_id = await new_run(engine, "greenhouse")
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE jobs SET status = 'expired', expired_by_run_id = :r WHERE id = :i"),
            {"r": run_id, "i": canon},
        )
    await group(engine)
    assert await found(engine) == {dup}
    assert await reactivate_run(engine, run_id) == 1
    assert await column(engine, dup, "canonical_job_id") == canon
    assert await found(engine) == {canon}


def raw_job(sid: str, title: str = TITLE, location: str = "Pune") -> RawJob:
    return RawJob.model_validate(
        {
            "source": "remotive",
            "source_job_id": sid,
            "url": f"https://remotive.com/{sid}",
            "title": title,
            "company_name": "Acme",
            "description_raw": "python backend services",
            "location_text": f"{location}, India",
            "workplace_hint": "onsite",
            "posted_at": datetime.now(UTC),
        }
    )


class Feed:
    """A complete one-scope feed holding exactly ``jobs``."""

    name = "remotive"
    expiry_policy = "absence"

    def __init__(self, *jobs: RawJob) -> None:
        self.jobs = jobs

    def configured(self) -> bool:
        return True

    async def fetch(self) -> AsyncIterator[RawJob]:
        for j in self.jobs:
            yield j

    def result(self) -> FetchResult:
        return FetchResult(complete_scopes={"all"}, scope_counts={"all": len(self.jobs)})


async def ingest(engine: AsyncEngine, *jobs: RawJob) -> Any:
    get_settings.cache_clear()
    return await run_ingest(
        engine,
        get_settings().model_copy(),
        "remotive",
        adapter=cast(Any, Feed(*jobs)),
        embedder=FakeEmbedder(),
    )


async def test_absence_in_an_ingest_run_promotes(engine: AsyncEngine) -> None:
    canon = await place(engine, source="remotive", posted_days_ago=1, sid="gone")
    dup = await place(engine, source="greenhouse", posted_days_ago=2)
    await group(engine)
    for _ in range(2):
        await new_run(engine, "remotive")
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE jobs SET missed_runs = 1 WHERE id = :i"), {"i": canon})
        await conn.execute(text("UPDATE ingest_runs SET started_at = now() - interval '3 days'"))
    summary = await ingest(engine, raw_job("other", title="Data Scientist"))
    assert summary.expired == 1
    assert await column(engine, canon, "status") == "expired"
    assert await column(engine, dup, "canonical_job_id") is None
    assert dup in await found(engine)


# --- keys and canonical choice ---------------------------------------------------------------


async def test_junior_and_senior_stay_apart(engine: AsyncEngine) -> None:
    junior = await place(engine, source="greenhouse", seniority="junior")
    senior = await place(engine, source="remotive", seniority="senior")
    assert await found(engine) == {junior, senior}
    await group(engine)
    assert await found(engine) == {junior, senior}


async def enrich(engine: AsyncEngine, job_id: int, seniority: str) -> bool:
    result = JobEnrichment.model_validate(
        {
            "remote_eligibility": "unknown",
            "seniority": seniority,
            "employment_type": "full_time",
        }
    )
    async with engine.begin() as conn:
        return await apply_enrichment(conn, job_id, "h", result)


async def test_enrichment_moves_the_row_to_its_new_group(engine: AsyncEngine) -> None:
    left = await place(engine, source="lever", posted_days_ago=5)
    moving = await place(engine, source="remotive", posted_days_ago=4)
    senior = await place(engine, source="greenhouse", posted_days_ago=1, seniority="senior")
    junior = await place(engine, source="greenhouse", posted_days_ago=1, seniority="junior")
    await group(engine)
    assert await found(engine) == {moving, senior, junior}
    assert await enrich(engine, moving, "senior")
    assert await column(engine, moving, "dedupe_key") == await column(engine, senior, "dedupe_key")
    assert await column(engine, moving, "canonical_job_id") == senior
    assert await column(engine, senior, "group_sources") == ["greenhouse", "remotive"]
    assert await column(engine, left, "canonical_job_id") is None
    assert await found(engine) == {left, senior, junior}


async def test_enrichment_without_a_seniority_change_keeps_the_key(
    engine: AsyncEngine, job_updates: list[str]
) -> None:
    jid = await place(engine, source="remotive", seniority="senior")
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE jobs SET employment_type = 'unknown'"))
    before = await column(engine, jid, "dedupe_key")
    assert await enrich(engine, jid, "junior")
    assert await column(engine, jid, "seniority") == "senior"
    assert await column(engine, jid, "dedupe_key") == before
    assert job_updates == []


async def test_enrichment_separates_a_us_only_job(engine: AsyncEngine) -> None:
    ours = await place(engine, source="lever", city="", posted_days_ago=5)
    theirs = await place(engine, source="remotive", city="", posted_days_ago=1)
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE jobs SET remote_type = 'remote'"))
    await sweep_dedupe(engine)
    assert await found(engine) == {theirs}  # same job as far as the sources say
    async with engine.begin() as conn:
        result = JobEnrichment.model_validate(
            {
                "remote_eligibility": "us_only",
                "seniority": "unknown",
                "employment_type": "full_time",
            }
        )
        content = await conn.scalar(
            text("SELECT content_hash FROM jobs WHERE id = :i"), {"i": theirs}
        )
        assert await apply_enrichment(conn, theirs, str(content), result)
    assert await column(engine, ours, "canonical_job_id") is None
    assert await column(engine, theirs, "canonical_job_id") is None


async def test_enrichment_skips_purged_keys(engine: AsyncEngine) -> None:
    jid = await place(engine, source="remotive")
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE jobs SET dedupe_key = 'purged:1'"))
    assert await enrich(engine, jid, "senior")
    assert await column(engine, jid, "dedupe_key") == "purged:1"


async def test_employer_listing_beats_a_newer_hn_comment(engine: AsyncEngine) -> None:
    board = await place(engine, source="greenhouse", posted_days_ago=9)
    comment = await place(engine, source="hn", posted_days_ago=1)
    await group(engine)
    assert await column(engine, board, "canonical_job_id") is None
    assert await column(engine, comment, "canonical_job_id") == board
    assert await found(engine) == {board}


# --- daily sweep -----------------------------------------------------------------------------


async def revision(engine: AsyncEngine) -> str:
    async with engine.connect() as conn:
        return str(await conn.scalar(text("SELECT revision FROM search_generation")))


async def enrich_the_old_way(engine: AsyncEngine, job_id: int, seniority: str) -> None:
    """What enrichment did before 06-01: a new seniority under the old key."""
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE jobs SET seniority = :s WHERE id = :i"), {"s": seniority, "i": job_id}
        )


async def test_sweep_repairs_a_stale_key_then_does_nothing(engine: AsyncEngine) -> None:
    left = await place(engine, source="lever", posted_days_ago=5)
    stale = await place(engine, source="remotive", posted_days_ago=4)
    senior = await place(engine, source="greenhouse", posted_days_ago=1, seniority="senior")
    await group(engine)
    await enrich_the_old_way(engine, stale, "senior")
    assert await found(engine) == {stale, senior}
    stats = await sweep_dedupe(engine)
    assert stats.changed > 0 and stats.duplicates == 1
    assert await column(engine, stale, "dedupe_key") == await column(engine, senior, "dedupe_key")
    assert await column(engine, stale, "canonical_job_id") == senior
    assert await found(engine) == {left, senior}

    before = await revision(engine)
    again = await sweep_dedupe(engine)
    assert (again.changed, again.duplicates) == (0, 0)
    assert await revision(engine) == before


async def test_sweep_reads_every_page(engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dedupe, "SWEEP_PAGE", 2)
    ids = [await place(engine, source="remotive", title=f"Role {n}") for n in "abcde"]
    await group(engine)
    for jid in ids:
        await enrich_the_old_way(engine, jid, "senior")
    await sweep_dedupe(engine)
    assert [await column(engine, jid, "dedupe_key") for jid in ids] == [
        dedupe_key("acme", f"Role {n}", "senior", "Pune") for n in "abcde"
    ]


async def test_sweep_promotes_a_duplicate_of_an_expired_job(engine: AsyncEngine) -> None:
    canon = await place(engine, source="remotive", posted_days_ago=1)
    dup = await place(engine, source="greenhouse", posted_days_ago=2)
    await group(engine)
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE jobs SET status = 'expired' WHERE id = :i"), {"i": canon})
    assert await found(engine) == set()
    await sweep_dedupe(engine)
    assert await found(engine) == {dup}


async def test_sweep_merges_rows_left_ungrouped(engine: AsyncEngine) -> None:
    newer = await place(engine, source="remotive", posted_days_ago=1)
    older = await place(engine, source="greenhouse", posted_days_ago=2)
    assert await found(engine) == {newer, older}
    await sweep_dedupe(engine)
    assert await found(engine) == {newer}


@pytest.mark.parametrize(
    ("title", "location"), [("Platform Engineer", "Pune"), (TITLE, "Hyderabad")]
)
async def test_sweep_promotes_rows_left_under_a_changed_key(
    engine: AsyncEngine, title: str, location: str
) -> None:
    first = await ingest(engine, raw_job("moves"))
    assert first.inserted == 1
    async with engine.connect() as conn:
        canon = int((await conn.execute(text("SELECT id FROM jobs"))).scalar_one())
    dup = await place(engine, source="greenhouse", posted_days_ago=9)
    await group(engine)
    assert await column(engine, dup, "canonical_job_id") == canon
    second = await ingest(engine, raw_job("moves", title=title, location=location))
    assert second.updated == 1
    assert dup not in await found(engine)
    await sweep_dedupe(engine)
    assert await found(engine) == {canon, dup}


async def test_sweep_never_overwrites_a_concurrent_key_change(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    jid = await place(engine, source="remotive")
    await group(engine)
    await enrich_the_old_way(engine, jid, "senior")
    original = dedupe._find_problems  # pyright: ignore[reportPrivateUsage]

    async def then_ingest(conn: Any) -> Any:
        problems = await original(conn)
        async with engine.begin() as other:
            await other.execute(text("UPDATE jobs SET dedupe_key = 'from-ingest'"))
        return problems

    monkeypatch.setattr(dedupe, "_find_problems", then_ingest)
    await sweep_dedupe(engine)
    assert await column(engine, jid, "dedupe_key") == "from-ingest"


async def test_sweep_skips_rows_without_a_company(engine: AsyncEngine) -> None:
    jid = await place(engine, source="remotive")
    await group(engine)
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE jobs SET company_id = NULL, seniority = 'senior'"))
    before = await column(engine, jid, "dedupe_key")
    assert (await sweep_dedupe(engine)).changed == 0
    assert await column(engine, jid, "dedupe_key") == before


async def test_dedupe_sweep_task_handler(engine: AsyncEngine) -> None:
    canon = await place(engine, source="remotive", posted_days_ago=1)
    dup = await place(engine, source="greenhouse", posted_days_ago=2)
    await group(engine)
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE jobs SET status = 'expired' WHERE id = :i"), {"i": canon})
    handlers = build_handlers(get_settings(), engine)
    await handlers["dedupe_sweep"](
        queue.Task(id=1, kind="dedupe_sweep", payload={}, attempts=1, max_attempts=5)
    )
    assert await found(engine) == {dup}
