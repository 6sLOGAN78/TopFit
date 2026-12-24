from datetime import UTC, datetime

import pytest

from ranker.evals import ablation, tune
from ranker.search.config import ranking_config
from ranker.search.rank import ProfileCandidate, RankUser


def fixture():
    now = datetime(2026, 11, 22, tzinfo=UTC)
    cs = [ProfileCandidate(i, str(i), now, embedding=(1, i), lex_rank=i) for i in (1, 2)]
    return {
        k: tune.Pool(cs, RankUser(now, query_vector=(0, 1)), (1, 0), [1, 2], [2, 1], [1, 2])
        for k in ("a", "b", "c")
    }


def test_folds(monkeypatch):
    pools = fixture()
    labels = {k: {1: 0, 2: 2} for k in pools}
    called = []
    real = tune.rank

    def spy(*args, **kwargs):
        called.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(tune, "rank", spy)
    first = tune.tune(pools, labels, ranking_config())
    assert called and first == tune.tune(pools, labels, ranking_config())
    for key, row in first["folds"].items():
        assert set(row["train"]) == set(pools) - {key}
    labels["a"] = {1: 3, 2: 0}
    assert (
        first["folds"]["a"]["choice"]
        == tune.tune(pools, labels, ranking_config())["folds"]["a"]["choice"]
    )


def test_provenance():
    row = dict(
        persona_id="a",
        job_id=1,
        grade=2,
        graded_by="anthropic/claude-haiku-5.5",
        rubric_version="grade-v1",
    )
    with pytest.raises(ValueError):
        ablation.labels([row], {("a", 1)})
    with pytest.raises(ValueError):
        ablation.labels([], {("a", 1)})
    assert ablation.labels([dict(row, human_grade=1)], {("a", 1)}) == {"a": {1: 1}}


def test_seven_rows():
    pools = fixture()
    grades = {k: {1: 0, 2: 2} for k in pools}
    scores = {k: {1: 3, 2: 0} for k in pools}
    cfg = ranking_config()
    fit = tune.tune(pools, grades, cfg)
    rows = ablation.compare(pools, grades, scores, cfg, fit)
    assert list(rows) == [
        "lexical",
        "vector",
        "hybrid",
        "features",
        "tuned",
        "+ rerank",
        "+ personalisation",
    ]
    assert rows == ablation.compare(pools, grades, scores, cfg, fit)
    del scores["b"][1]
    with pytest.raises(ValueError):
        ablation.compare(pools, grades, scores, cfg, fit)


def test_redaction_and_cap():
    from decimal import Decimal

    row = ablation.redact(
        dict(
            id=4,
            title="Acme Software Engineer https://private.example",
            company="Acme",
            remote_type="onsite",
            city="123 private street",
            skills=["python", "Acme"],
        )
    )
    assert row == dict(job_id=4, title="software engineer", location="unknown", skills=["python"])
    for n, cost in [(24, "0"), (1, "0.50")]:
        with pytest.raises(ValueError):
            ablation.check_budget(n, Decimal(cost), "test")


def test_missing_cache_refuses_offline_substitution(tmp_path, monkeypatch):
    monkeypatch.setattr(ablation, "CACHE", tmp_path / "missing.jsonl")
    with pytest.raises(ValueError, match="Missing cached rerank scores"):
        ablation.replay({"key": ("a", [1], "unused")})


def test_frozen_grader_coverage():
    pairs = {(r["persona_id"], r["job_id"]) for r in ablation.read(ablation.POOL_V1)}
    labels = ablation.labels(
        ablation.read(ablation.DATA / "codex_grader.jsonl")
        + ablation.read(ablation.DATA / "ablation_grader.jsonl"),
        pairs,
    )
    assert len(labels) == 12 and len(pairs) == 243
    assert len(ablation.people_v1()) == 13


@pytest.mark.usefixtures("clean_db")
async def test_changed_salary_rejects_frozen_label(engine):
    from sqlalchemy import text

    from tests.fixtures.search.jobs_seed import add_job

    job = await add_job(engine, title="Engineer", salary_max_inr=1200000)
    before = await ablation.input_rows(engine)
    digest = ablation.input_digest(before)
    assert await ablation.verified_inputs(engine, digest) == before
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE jobs SET salary_max_inr_annual = 1300000 WHERE id=:id"), {"id": job}
        )
    after = await ablation.input_rows(engine)
    assert [r["id"] for r in before] == [r["id"] for r in after] == [job]
    with pytest.raises(ValueError, match="differ from the verified frozen snapshot"):
        await ablation.verified_inputs(engine, digest)
