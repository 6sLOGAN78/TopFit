"""Duplicate grouping quality: the must-merge / must-not-merge gate and the report (ING-10)."""

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine
from typer.testing import CliRunner

from ranker.cli import app
from ranker.evals.dedupe_report import dedupe_report, shingle_similarity
from ranker.ingest import store
from ranker.ingest.dedupe import recompute_dedupe
from ranker.ingest.hashing import dedupe_key
from ranker.ingest.normalize.job import NormalizedJob, normalize_job
from ranker.ingest.sources.base import RawJob
from tests.fixtures.search.jobs_seed import add_job

Side = tuple[str, str, str]  # company, title, location
Pair = tuple[Side, Side]

MUST_MERGE: list[Pair] = [
    (("Acme", "Sr. Backend Engineer", "Pune"), ("Acme", "Senior Backend Engineer", "Pune")),
    (("Acme", "Jr Python Developer", "Pune"), ("Acme", "Junior Python Developer", "Pune")),
    (
        ("Acme", "Backend Engineer (Payments)", "Pune"),
        ("Acme", "Backend Engineer, Payments", "Pune"),
    ),
    (("Acme", "Full-Stack Developer", "Pune"), ("Acme", "Full Stack Developer", "Pune")),
    (("Acme", "DATA ENGINEER", "Pune"), ("Acme", "Data Engineer", "Pune")),
    (("Acme", "  DevOps   Engineer ", "Pune"), ("Acme", "DevOps Engineer", "Pune")),
    (("Zeta Pvt Ltd", "Backend Engineer", "Pune"), ("Zeta", "Backend Engineer", "Pune")),
    (("Zeta Private Limited", "QA Engineer", "Pune"), ("Zeta Pvt. Ltd.", "QA Engineer", "Pune")),
    (("Orbit Technologies", "Data Scientist", "Pune"), ("Orbit", "Data Scientist", "Pune")),
    (("Orbit Inc.", "Android Developer", "Pune"), ("ORBIT", "Android Developer", "Pune")),
    (("Acme", "Cloud Engineer", "Bangalore"), ("Acme", "Cloud Engineer", "Bengaluru")),
    (
        ("Acme", "SRE Engineer", "Bangalore, India"),
        ("Acme", "SRE Engineer", "Bengaluru, Karnataka"),
    ),
    (("Acme", "ML Engineer", "Gurgaon"), ("Acme", "ML Engineer", "Gurugram")),
    (("Acme", "Software Engineer II", "Pune"), ("Acme", "Software Engineer 2", "Pune")),
]
MUST_NOT_MERGE: list[Pair] = [
    (("Acme", "Junior Backend Engineer", "Pune"), ("Acme", "Senior Backend Engineer", "Pune")),
    (("Acme", "Backend Engineer", "Pune"), ("Acme", "Senior Backend Engineer", "Pune")),
    (("Acme", "Backend Engineer Intern", "Pune"), ("Acme", "Backend Engineer", "Pune")),
    (("Acme", "Software Engineer I", "Pune"), ("Acme", "Software Engineer III", "Pune")),
    (("Acme", "Lead Data Engineer", "Pune"), ("Acme", "Senior Data Engineer", "Pune")),
    (("Acme", "Backend Engineer", "Pune"), ("Acme", "Backend Engineer", "Hyderabad")),
    (("Acme", "Data Engineer", "Mumbai"), ("Acme", "Data Engineer", "Chennai")),
    (("Acme", "Backend Engineer", "Pune"), ("Zenith", "Backend Engineer", "Pune")),
    (("Acme Health", "Backend Engineer", "Pune"), ("Acme Bank", "Backend Engineer", "Pune")),
    (
        ("Acme", "Backend Engineer, Payments", "Pune"),
        ("Acme", "Backend Engineer, Search", "Pune"),
    ),
    (("Acme", "Backend Engineer", "Pune"), ("Acme", "Backend Engineer, Growth", "Pune")),
    (("Acme", "iOS Developer", "Pune"), ("Acme", "Android Developer", "Pune")),
    (("Acme", "Java Developer", "Pune"), ("Acme", "JavaScript Developer", "Pune")),
    (("Acme", "Frontend Engineer", "Pune"), ("Acme", "Backend Engineer", "Pune")),
]
# Different jobs that today's key does merge. Strict: a key fix must turn these into passes.
KNOWN_FALSE_MERGES: list[Pair] = [
    (("Acme", "C++ Developer", "Pune"), ("Acme", "C# Developer", "Pune")),
    (("Acme", "Staff Engineer", "Pune"), ("Acme", "Principal Engineer", "Pune")),
    (("Acme", "Software Engineer", "Pune"), ("Acme", "Software Engineer IV", "Pune")),
    (("Acme", "Backend Engineer", "Remote - US"), ("Acme", "Backend Engineer", "Remote - India")),
]


def normalized(side: Side, source: str = "remotive", sid: str = "1") -> NormalizedJob:
    company, title, location = side
    out = normalize_job(
        RawJob.model_validate(
            {
                "source": source,
                "source_job_id": sid,
                "url": f"https://jobs.test/{source}/{sid}",
                "title": title,
                "company_name": company,
                "location_text": location,
                "country_hint": None if location.startswith("Remote") else "IN",
                "region_hint": location if location.startswith("Remote") else None,
                "workplace_hint": "remote" if location.startswith("Remote") else "onsite",
                "category_hint": "Software Development",
                "posted_at": datetime(2026, 12, 1, tzinfo=UTC),
            }
        )
    )
    assert isinstance(out, NormalizedJob), (side, out)
    return out


@pytest.mark.parametrize(("a", "b"), MUST_MERGE)
def test_same_job_gets_one_key(a: Side, b: Side) -> None:
    assert normalized(a).dedupe_key == normalized(b).dedupe_key


@pytest.mark.parametrize(("a", "b"), MUST_NOT_MERGE)
def test_different_jobs_get_different_keys(a: Side, b: Side) -> None:
    assert normalized(a).dedupe_key != normalized(b).dedupe_key


@pytest.mark.parametrize(("a", "b"), KNOWN_FALSE_MERGES)
@pytest.mark.xfail(strict=True, reason="known false merge, see docs/evals/dedupe.md")
def test_known_false_merges(a: Side, b: Side) -> None:
    assert normalized(a).dedupe_key != normalized(b).dedupe_key


@pytest.mark.usefixtures("clean_db")
async def test_fixture_groups_in_the_database(engine: AsyncEngine) -> None:
    pairs = [(p, True) for p in MUST_MERGE] + [(p, False) for p in MUST_NOT_MERGE]
    assert len(pairs) >= 24
    rows = [
        normalized(side, source, str(n))
        for n, ((a, b), _) in enumerate(pairs)
        for side, source in ((a, "greenhouse"), (b, "remotive"))
    ]
    async with engine.begin() as conn:
        companies = await store.upsert_companies(
            conn, [(r.company_name, r.company_normalized, False) for r in rows]
        )
        await store.upsert_jobs(conn, 1, rows, companies, datetime.now(UTC))
        await recompute_dedupe(conn, [r.dedupe_key for r in rows])
        shown = {
            (str(r[0]), int(r[1])): int(r[2])
            for r in await conn.execute(
                text("SELECT source, source_job_id, COALESCE(canonical_job_id, id) FROM jobs")
            )
        }
    for n, (pair, merges) in enumerate(pairs):
        assert (shown[("greenhouse", n)] == shown[("remotive", n)]) is merges, pair


# --- report ----------------------------------------------------------------------------------

LONG = " ".join(f"alpha{i}" for i in range(60))
OTHER = " ".join(f"beta{i}" for i in range(60))


async def seed(
    engine: AsyncEngine, source: str, title: str, description: str = LONG, **kw: Any
) -> int:
    kw.setdefault("city", "Pune")
    kw.setdefault("company", "acme")
    jid = await add_job(engine, title=title, source=source, description=description, **kw)
    key = dedupe_key(kw["company"], title, kw.get("seniority", "unknown"), kw["city"] or "unknown")
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE jobs SET dedupe_key = :k WHERE id = :i"), {"k": key, "i": jid}
        )
        await recompute_dedupe(conn, [key])
    return jid


def test_shingle_similarity() -> None:
    assert shingle_similarity(LONG, LONG.upper()) == 1.0
    assert shingle_similarity(LONG, OTHER) == 0.0
    # Words a..h against a..g: 3 shared shingles of 4.
    assert shingle_similarity("a b c d e f g h", "a b c d e f g") == 0.75
    assert shingle_similarity("too short", LONG) is None


async def world(engine: AsyncEngine) -> dict[str, int]:
    ids = {
        "same_a": await seed(engine, "greenhouse", "Backend Engineer"),
        "same_b": await seed(engine, "remotive", "Backend Engineer", posted_days_ago=2),
        "clash_a": await seed(engine, "lever", "Data Engineer"),
        "clash_b": await seed(engine, "lever", "Data Engineer", OTHER, posted_days_ago=2),
        "short_a": await seed(engine, "lever", "Cloud Engineer"),
        "short_b": await seed(engine, "remotive", "Cloud Engineer", "tiny", posted_days_ago=2),
        "cut_a": await seed(engine, "lever", "Security Engineer"),
        "cut_b": await seed(engine, "remotive", "Security Engineer", OTHER, posted_days_ago=2),
    }
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE jobs SET description_truncated = true WHERE id = :i"),
            {"i": ids["cut_b"]},
        )
    return ids


@pytest.mark.usefixtures("clean_db")
async def test_report_counts_merges_and_flags(engine: AsyncEngine) -> None:
    ids = await world(engine)
    async with engine.connect() as conn:
        report = await dedupe_report(conn)
    assert (report["active_rows"], report["visible_rows"], report["merged_pairs"]) == (8, 4, 4)
    pairs = {p["sources"]: p for p in report["by_source_pair"]}
    assert pairs["greenhouse+remotive"]["merged"] == 1
    assert pairs["greenhouse+remotive"]["flagged"] == 0
    assert pairs["lever+lever"] == {
        "sources": "lever+lever",
        "merged": 1,
        "compared": 1,
        "not_comparable": 0,
        "flagged": 1,
        "flagged_share": 1.0,
    }
    # A short or truncated description is not evidence either way.
    assert pairs["lever+remotive"]["not_comparable"] == 2
    assert pairs["lever+remotive"]["flagged_share"] is None
    [flag] = report["flagged"]
    assert {flag["hidden_id"], flag["shown_id"]} == {ids["clash_a"], ids["clash_b"]}
    assert flag["similarity"] == 0.0


@pytest.mark.usefixtures("clean_db")
async def test_report_names_the_part_that_differs(engine: AsyncEngine) -> None:
    await seed(engine, "greenhouse", "Machine Learning Engineer")
    await seed(engine, "lever", "Machine Learning Engineers")  # title
    await seed(engine, "greenhouse", "Android Platform Developer", seniority="senior")
    await seed(engine, "lever", "Android Platform Developer")  # seniority
    await seed(engine, "greenhouse", "Kubernetes Administrator")
    await seed(engine, "lever", "Kubernetes Administrator", city=None)  # city against none
    await seed(engine, "greenhouse", "Salesforce Consultant")
    await seed(engine, "greenhouse", "Salesforce Consultants")  # same source: not a miss
    await seed(engine, "greenhouse", "Database Architect", company="zeta")
    await seed(engine, "lever", "Database Architect", company="orbit")  # other company
    async with engine.connect() as conn:
        report = await dedupe_report(conn)
    near = report["near_misses"]
    assert near["total"] == 3
    assert near["by_difference"] == {"location": 1, "seniority": 1, "title": 1}
    assert near["seniority_unknown_on_one_side"] == 1
    assert near["city_on_one_side_only"] == 1
    assert {tuple(p["differs"]) for p in near["pairs"]} == {
        ("title",),
        ("seniority",),
        ("location",),
    }
    assert all(p["sources"] == "greenhouse+lever" for p in near["pairs"])


@pytest.mark.usefixtures("clean_db")
async def test_report_is_read_only_and_quotes_no_description(engine: AsyncEngine) -> None:
    await world(engine)
    async with engine.connect() as conn:
        report = await dedupe_report(conn)
        with pytest.raises(DBAPIError, match="read-only"):
            await conn.execute(text("UPDATE jobs SET title = 'x'"))
    dumped = json.dumps(report)
    assert "alpha" not in dumped and "beta" not in dumped and "tiny" not in dumped


@pytest.mark.usefixtures("clean_db")
def test_cli_prints_json_and_summary(database_url: str) -> None:
    runner = CliRunner()
    out = runner.invoke(app, ["report-dedupe", "--json"])
    assert out.exit_code == 0, out.output
    assert json.loads(out.stdout.strip().splitlines()[-1])["active_rows"] == 0
    plain = runner.invoke(app, ["report-dedupe"])
    assert plain.exit_code == 0 and "active rows: 0" in plain.stdout
