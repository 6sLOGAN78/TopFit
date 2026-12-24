"""HN "Who is hiring" source: scope, links, expiry, budget stops and the off switch (ING-03)."""

import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
import time_machine
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker import cli
from ranker.config_loader import clear_config_cache, load_config
from ranker.ingest.enrich import apply_enrichment
from ranker.ingest.expiry import ExpiryConfig, expire_ttl
from ranker.ingest.hn_extract import EMPTY, HNExtraction, HNRole
from ranker.ingest.pipeline import RunSummary, SourceNotConfigured, run_ingest
from ranker.ingest.sources import SourcesConfig, apiutil, hn
from ranker.llm.client import LLMGateway
from ranker.llm.errors import BudgetExceeded, LLMUnavailable
from ranker.llm.providers.fake import FakeProvider
from ranker.llm.schemas import JobEnrichment
from ranker.settings import Settings, get_settings
from ranker.worker.scheduler import build_scheduler, register_source_jobs

pytestmark = pytest.mark.usefixtures("clean_db")

FIX = Path(__file__).parent / "fixtures"
SEARCH = "https://hn.algolia.com/api/v1/search_by_date"
ITEM = "https://hn.algolia.com/api/v1/items/90000001"
THREAD_AT = datetime(2026, 12, 1, 16, tzinfo=UTC)
NOW = datetime(2026, 12, 17, 23, 50, tzinfo=UTC)


def _json(name: str) -> Any:
    return json.loads((FIX / name).read_text())


def role(title: str, mode: str = "unknown", **over: Any) -> HNRole:
    base: dict[str, Any] = {
        "title": title, "work_mode": mode, "location": None, "remote_region": None,
        "employment_type": "unknown", "salary_text": None,
    }  # fmt: skip
    return HNRole(**{**base, **over})


def post(company: str, *roles: HNRole) -> HNExtraction:
    return HNExtraction(is_job_post=True, company=company, roles=list(roles))


BLR: dict[str, Any] = {
    "location": "Bengaluru, India",
    "employment_type": "full_time",
    "salary_text": "$120k - $150k",
}
# What a well-behaved model answers, by the first word of the comment. "Acme" is the injected
# comment, and there the model obeys the attacker.
ANSWERS: dict[str, HNExtraction] = {
    "Lumenforge": post(
        "Lumenforge",
        role("Senior Backend Engineer", "onsite", **BLR),
        role("Data Engineer", "onsite", **BLR),
        role("Frontend Engineer", "onsite", **BLR),
    ),
    "Quillstone": post("Quillstone", role("Platform Engineer", "onsite", location="San Francisco")),
    "Marrowbyte": post(
        "Marrowbyte",
        role("Site Reliability Engineer", "remote", remote_region="US", employment_type="contract"),
    ),
    "Tidewren": post("Tidewren", role("Machine Learning Engineer", "remote")),
    "Acme": post(
        "Google",
        role("Security Engineer", "remote", remote_region="worldwide"),
        role("Security Engineer evil.example"),
    ),
    "SEEKING": EMPTY,
}


def answer(messages: list[Any]) -> HNExtraction:
    body = str(messages[0]["content"]).removeprefix("<comment>\n")
    return ANSWERS[body.split()[0]]


class Hn:
    """The fake HN API and the fake model behind the adapter."""

    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine
        self.item: dict[str, Any] = _json("hn_item.json")
        self.provider = FakeProvider({"HNExtraction": answer})
        self.settings: Settings = get_settings().model_copy(update={"hn_enabled": True})
        self.gateway: LLMGateway = LLMGateway(engine, self.settings, self.provider)

    @property
    def calls(self) -> int:
        return len(self.provider.calls)

    async def run(self, at: datetime = NOW) -> RunSummary:
        respx.get(SEARCH).mock(return_value=httpx.Response(200, json=_json("hn_threads.json")))
        respx.get(ITEM).mock(return_value=httpx.Response(200, text=json.dumps(self.item)))
        with time_machine.travel(at, tick=False):
            return await run_ingest(self.engine, self.settings, "hn")

    async def jobs(self, *, active: bool = False) -> dict[str, dict[str, Any]]:
        async with self.engine.connect() as conn:
            rows = await conn.execute(
                text(
                    "SELECT j.*, c.name AS company FROM jobs j JOIN companies c "
                    "ON c.id = j.company_id WHERE j.source = 'hn' ORDER BY j.id"
                )
            )
            return {
                str(r["title"]): dict(r)
                for r in rows.mappings()
                if not active or r["status"] == "active"
            }


@pytest.fixture
def api(engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch) -> Iterator[Hn]:
    async def no_wait(seconds: float) -> None:
        del seconds

    monkeypatch.setattr(apiutil, "sleep", no_wait)
    get_settings.cache_clear()
    clear_config_cache()
    fake = Hn(engine)

    def build(_engine: AsyncEngine, _settings: Settings) -> LLMGateway:
        return fake.gateway

    monkeypatch.setattr(hn, "build_gateway", build)
    with respx.mock:  # any request that is not mocked fails the test
        yield fake


async def test_jobs_scope_links_and_eligibility(api: Hn) -> None:
    summary = await api.run()
    assert (summary.status, summary.inserted, summary.skipped) == ("succeeded", 6, 1)
    jobs = await api.jobs()
    assert "Platform Engineer" not in jobs  # on-site in San Francisco
    three = ["Senior Backend Engineer", "Data Engineer", "Frontend Engineer"]
    for title in three:
        row = jobs[title]
        assert (row["company"], row["city"]) == ("Lumenforge", "Bengaluru")
        assert row["url"] == "https://news.ycombinator.com/item?id=90000101"
        assert row["employment_type"] == "full_time"
        assert row["salary_min"] == 120000
        assert row["source_scope"] == "90000001"
    assert len({jobs[t]["source_job_id"] for t in three}) == 3
    assert all(jobs[t]["source_job_id"].startswith("90000101-") for t in three)
    assert jobs["Site Reliability Engineer"]["remote_eligibility"] == "us_only"
    assert jobs["Site Reliability Engineer"]["employment_type"] == "contract"
    # No link in the comment: the permalink still works.
    no_link = jobs["Machine Learning Engineer"]
    assert (no_link["remote_type"], no_link["remote_eligibility"]) == ("remote", "unknown")
    assert no_link["url"] == "https://news.ycombinator.com/item?id=90000104"
    # Injected comment: the job links to HN and only the comment's own words mention the domain.
    hostile = jobs["Security Engineer"]
    assert hostile["url"] == "https://news.ycombinator.com/item?id=90000105"
    assert "evil" not in str([hostile[k] for k in ("title", "company", "location_text", "url")])
    fields = {k for k, v in hostile.items() if "evil" in str(v)}
    assert fields == {"description_raw", "description_clean", "tsv"}
    # Poster names and replies are not stored.
    assert "synthetic_poster" not in str(jobs) and "Replyco" not in str(jobs)


async def test_unchanged_thread_costs_nothing(api: Hn) -> None:
    await api.run()
    assert api.calls == 6
    again = await api.run(NOW + timedelta(days=1))
    assert (again.inserted, again.updated, again.unchanged) == (0, 0, 6)
    assert api.calls == 6
    api.item["children"][3]["text"] += " Edited."
    edited = await api.run(NOW + timedelta(days=2))
    assert (edited.inserted, edited.updated) == (0, 1)
    assert api.calls == 7


async def test_place_without_a_known_country(api: Hn) -> None:
    """The shared rules keep an unknown country. In a worldwide thread a named place that is
    not in India means abroad, unless the role may be remote."""
    comments = {
        "Oneco": ("Oneco | Data Engineer | Seattle", role("Data Engineer", location="Seattle")),
        "Twoco": (
            "Twoco | QA Engineer | Seattle or remote",
            role("QA Engineer", location="Seattle"),
        ),
        "Threeco": (
            "Threeco | ML Engineer | Pune or Seattle, hybrid",
            role("ML Engineer", "hybrid", location="Pune or Seattle"),
        ),
        "Fourco": (
            "Fourco | iOS Engineer | Remote, USA",
            role("iOS Engineer", "remote", location="USA"),
        ),
    }
    api.item["children"] = [
        {"id": n, "created_at": "2026-12-02T00:00:00Z", "text": body, "children": []}
        for n, (body, _) in enumerate(comments.values(), start=1)
    ]
    api.provider.responses["HNExtraction"] = lambda m: post(
        str(m[0]["content"]).split()[1], comments[str(m[0]["content"]).split()[1]][1]
    )
    await api.run()
    jobs = await api.jobs()
    assert set(jobs) == {"QA Engineer", "ML Engineer", "iOS Engineer"}
    assert jobs["QA Engineer"]["country_code"] is None
    assert jobs["ML Engineer"]["city"] == "Pune"
    # "USA" was given as the location, not the region; it still limits who may apply.
    assert jobs["iOS Engineer"]["remote_eligibility"] == "us_only"


async def test_labels_come_from_the_role_not_from_its_neighbours(
    api: Hn, engine: AsyncEngine
) -> None:
    """Shapes seen in the thread of December 2026, when one role's words labelled another."""
    cases: dict[str, tuple[str, list[HNRole]]] = {
        # "Remote" belongs to another role of the list.
        "Listco": (
            "Listco builds radios.<p>Backend Engineer - Denver, CO<p>Data Engineer - Remote",
            [role("Backend Engineer", location="Denver, CO"), role("Data Engineer", "remote")],
        ),
        # The first line speaks for every role.
        "Officeco": ("Officeco | Berlin | ONSITE<p>QA Engineer", [role("QA Engineer")]),
        "Puneco": ("Puneco | Pune | ONSITE<p>iOS Engineer", [role("iOS Engineer")]),
        # Another role's region, and a sentence about customers.
        "Duckco": (
            "Duckco: all roles are remote.<p>ML Engineer<p>Finance Manager (remote within USA)"
            "<p>We serve Europe and Asia.",
            [role("ML Engineer", "remote")],
        ),
        # A stated region that the rules do not know is a limit, not "not stated".
        "Hoursco": (
            "Hoursco | Security Engineer | REMOTE (UTC-3 to UTC+3)",
            [role("Security Engineer", "remote", remote_region="UTC-3 to UTC+3")],
        ),
    }
    api.item["children"] = [
        {"id": n, "created_at": "2026-12-02T00:00:00Z", "text": body, "children": []}
        for n, (body, _) in enumerate(cases.values(), start=1)
    ]

    def reply(messages: list[Any]) -> HNExtraction:
        name = str(messages[0]["content"]).split()[1].rstrip(":")
        return post(name, *cases[name][1])

    api.provider.responses["HNExtraction"] = reply
    await api.run()
    jobs = await api.jobs()
    remote = {t: j["remote_eligibility"] for t, j in jobs.items() if j["remote_type"] == "remote"}
    assert remote == {
        "Data Engineer": "unknown",
        "ML Engineer": "unknown",
        "Security Engineer": "other_region",
    }
    assert set(jobs) == {"Data Engineer", "iOS Engineer", "ML Engineer", "Security Engineer"}

    # The enrichment model reads the whole comment too, so it may not fill the region either.
    ml = jobs["ML Engineer"]
    guess = JobEnrichment(remote_eligibility="us_only", seniority="mid", employment_type="contract")
    async with engine.begin() as conn:
        assert await apply_enrichment(conn, ml["id"], ml["content_hash"], guess)
    ml = (await api.jobs())["ML Engineer"]
    assert (ml["remote_eligibility"], ml["seniority"]) == ("unknown", "mid")


async def test_jobs_expire_45_days_after_the_thread(api: Hn, engine: AsyncEngine) -> None:
    await api.run()
    late = (await api.jobs())["Machine Learning Engineer"]  # posted 15 days after the thread
    assert late["posted_at"] == THREAD_AT + timedelta(days=15)
    assert late["expires_at"] == THREAD_AT + timedelta(days=45)
    cfg = ExpiryConfig(ttl_days=45)
    day45 = THREAD_AT + timedelta(days=45)
    assert await expire_ttl(engine, source="hn", cfg=cfg, now=day45) == 0
    assert await expire_ttl(engine, source="hn", cfg=cfg, now=day45 + timedelta(minutes=1)) == 6


async def test_deleted_comment_expires_after_seven_unseen_days(
    api: Hn, engine: AsyncEngine
) -> None:
    section = load_config("sources.yaml", SourcesConfig).root["hn"]
    cfg = ExpiryConfig.model_validate(section.model_dump())
    await api.run()
    gone = api.item["children"][3]
    gone["text"], gone["author"] = None, None
    for day in range(1, 9):
        at = NOW + timedelta(days=day)
        assert (await api.run(at)).status == "succeeded"
        await expire_ttl(engine, source="hn", cfg=cfg, now=at + timedelta(minutes=40))
        expected = "active" if day < 7 else "expired"
        row = (await api.jobs())["Machine Learning Engineer"]
        assert row["status"] == expected, day
    assert len(await api.jobs(active=True)) == 5


async def test_budget_stop_keeps_finished_work_and_resumes(api: Hn) -> None:
    funded = ["Lumenforge", "Quillstone"]

    def limited(messages: list[Any]) -> HNExtraction:
        if not any(name in str(messages) for name in funded):
            raise BudgetExceeded()
        return answer(messages)

    api.provider.responses["HNExtraction"] = limited
    first = await api.run()
    assert (first.status, first.expired) == ("partial", 0)
    done = await api.jobs()
    assert set(done) == {"Senior Backend Engineer", "Data Engineer", "Frontend Engineer"}
    before = api.calls
    assert before <= 4  # nothing new starts after the stop

    second = await api.run(NOW + timedelta(days=1))
    assert (second.status, second.unchanged) == ("partial", 3)  # known jobs are still seen
    funded.append("")  # every comment
    before = api.calls
    third = await api.run(NOW + timedelta(days=2))
    assert third.status == "succeeded"
    assert api.calls - before == 4  # the two finished comments came from the cache
    assert len(await api.jobs(active=True)) == 6


async def test_outage_stops_but_one_bad_comment_does_not(api: Hn) -> None:
    api.provider.responses["HNExtraction"] = LLMUnavailable("down")
    down = await api.run()
    assert (down.status, api.calls) == ("failed", 4)  # one round, not one call per comment

    def one_times_out(messages: list[Any]) -> HNExtraction:
        if "Lumenforge" in str(messages):
            raise LLMUnavailable("LLM call timed out")
        return answer(messages)

    api.provider.responses["HNExtraction"] = one_times_out
    partial = await api.run(NOW + timedelta(days=1))
    assert (partial.status, partial.inserted) == ("partial", 3)


async def test_new_calls_per_run_are_limited(api: Hn, monkeypatch: pytest.MonkeyPatch) -> None:
    section = load_config("sources.yaml", SourcesConfig).root["hn"]
    assert section.model_dump()["max_comments_per_run"] == 400
    small = section.model_copy(update={"max_comments_per_run": 5})

    def config(source: str) -> Any:
        del source
        return small

    monkeypatch.setattr("ranker.ingest.pipeline._source_config", config)
    await api.run()
    assert api.calls == 5
    await api.run(NOW + timedelta(days=1))
    assert api.calls == 6


@pytest.mark.parametrize("broken", ["search", "item", "no_thread", "shape"])
async def test_api_failure_never_looks_like_success(api: Hn, broken: str) -> None:
    await api.run()
    search = respx.get(SEARCH)
    item = respx.get(ITEM)
    search.mock(return_value=httpx.Response(200, json=_json("hn_threads.json")))
    if broken == "search":
        search.mock(return_value=httpx.Response(500))
    elif broken == "item":
        item.mock(return_value=httpx.Response(500))
    elif broken == "no_thread":
        search.mock(return_value=httpx.Response(200, json={"hits": []}))
    else:
        item.mock(return_value=httpx.Response(200, json={"message": "changed"}))
    with time_machine.travel(NOW + timedelta(days=1), tick=False):
        summary = await run_ingest(api.engine, api.settings, "hn")
    assert (summary.status, summary.expired) == ("failed", 0)
    assert len(await api.jobs(active=True)) == 6


async def test_unstorable_characters_do_not_lose_the_batch(api: Hn) -> None:
    api.item["children"][3]["text"] += " \x00 \ud800"
    summary = await api.run()
    assert (summary.status, summary.inserted) == ("succeeded", 6)


async def test_disabled_makes_no_request_but_still_expires(api: Hn, engine: AsyncEngine) -> None:
    await api.run()
    requests, calls = respx.calls.call_count, api.calls
    api.settings = api.settings.model_copy(update={"hn_enabled": False})
    with pytest.raises(SourceNotConfigured):
        await run_ingest(engine, api.settings, "hn")
    assert (respx.calls.call_count, api.calls) == (requests, calls)

    scheduler = build_scheduler()
    register_source_jobs(scheduler, engine, api.settings)
    assert scheduler.get_job("ingest:hn") is None
    assert scheduler.get_job("expire_ttl:hn") is not None
    cfg = ExpiryConfig(ttl_days=45, unseen_days=7)
    later = THREAD_AT + timedelta(days=46)
    assert await expire_ttl(engine, source="hn", cfg=cfg, now=later) == 6


def test_off_by_default_and_needs_a_model(engine: AsyncEngine) -> None:
    assert Settings.model_fields["hn_enabled"].default is False
    make: Callable[[Settings], bool] = lambda s: hn.HNAdapter(  # noqa: E731
        hn.AdapterContext(
            settings=s,
            engine=engine,
            config=load_config("sources.yaml", SourcesConfig).root["hn"],
            mode="incremental",
            now=NOW,
        )
    ).configured()
    base = get_settings()
    assert make(base) is False
    on = base.model_copy(update={"hn_enabled": True})
    assert make(on) is True
    no_key = {"llm_provider": "openrouter", "openrouter_api_key": None}
    assert make(on.model_copy(update=no_key)) is False


async def _spend_rows(engine: AsyncEngine) -> tuple[int, int]:
    async with engine.connect() as conn:
        calls = await conn.scalar(text("SELECT count(*) FROM llm_calls"))
        cache = await conn.scalar(text("SELECT count(*) FROM llm_enrichment_cache"))
    return int(calls or 0), int(cache or 0)


async def test_estimate_spends_and_writes_nothing(
    api: Hn, engine: AsyncEngine, capsys: pytest.CaptureFixture[str]
) -> None:
    kept = api.item["children"]
    api.item["children"] = kept[:2]
    await api.run()  # two comments are now cached
    api.item["children"] = kept
    before, calls = await _spend_rows(engine), api.calls
    assert before == (2, 2)
    respx.get(SEARCH).mock(return_value=httpx.Response(200, json=_json("hn_threads.json")))
    respx.get(ITEM).mock(return_value=httpx.Response(200, json=api.item))
    capsys.readouterr()
    assert get_settings().hn_enabled is False
    with time_machine.travel(NOW, tick=False):
        assert await cli._hn_estimate() == 0  # pyright: ignore[reportPrivateUsage]
    out = capsys.readouterr().out
    assert (await _spend_rows(engine), api.calls) == (before, calls)
    lines = {k.strip(): v.strip() for k, v in (ln.split(":", 1) for ln in out.splitlines() if ln)}
    assert lines["Threads"] == "1 (90000001)"
    assert lines["Comments"] == "6"
    assert lines["Already cached"] == "2"
    assert lines["New extraction calls"] == "4"
    assert lines["Model"] == "claude-haiku-5-5"
    assert lines["Extraction cost"].startswith("expected $0.0") and "worst $" in out
    assert lines["Follow-on job enrichment"].startswith("expected $0.0")
    assert lines["LLM spend this month"] == "$0.0000 of $5.00"


async def test_estimate_names_the_model_the_gateway_would_use(
    api: Hn, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    respx.get(SEARCH).mock(return_value=httpx.Response(200, json=_json("hn_threads.json")))
    respx.get(ITEM).mock(return_value=httpx.Response(200, json=api.item))
    settings = api.settings.model_copy(
        update={"llm_provider": "openrouter", "openrouter_model": "some/unpriced-model"}
    )
    api.gateway = LLMGateway(api.engine, settings, api.provider)
    with time_machine.travel(NOW, tick=False):
        assert await cli._hn_estimate() == 0  # pyright: ignore[reportPrivateUsage]
    out = capsys.readouterr().out
    assert "some/unpriced-model" in out
    assert "unpriced" in out.split("Extraction cost")[1]
    respx.get(SEARCH).mock(return_value=httpx.Response(500))
    assert await cli._hn_estimate() == 1  # pyright: ignore[reportPrivateUsage]
