"""Offline comparison of MMR and of the feedback vector (RANK-10, RANK-09)."""

import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from typer.testing import CliRunner

from ranker import cli
from ranker.embeddings.embedder import FakeEmbedder
from ranker.evals import diversity_eval
from ranker.evals.diversity_eval import evaluate_feedback, evaluate_mmr, verdict
from ranker.evals.ranking_eval import load_judgments, load_personas
from ranker.evals.tune import Pool
from ranker.search.config import ranking_config
from ranker.search.rank import ProfileCandidate, RankUser
from ranker.settings import get_settings
from tests.test_eval_gate import AS_OF, FIXTURES, _seed_jobs
from tests.test_feedback_vector import axis

NOW = datetime(2026, 11, 22, tzinfo=UTC)


def pool(vectors: dict[int, list[float]]) -> Pool:
    jobs = [
        ProfileCandidate(i, f"c{i}", NOW, embedding=v, lex_rank=n)
        for n, (i, v) in enumerate(vectors.items(), 1)
    ]
    order = list(vectors)
    return Pool(jobs, RankUser(NOW, query_vector=axis(0)), (), order, order, order)


def alike_and_unlike() -> Pool:
    """Ten copies that the lexical score puts first, then twenty unlike jobs."""
    return pool({i: axis(0, 1) if i <= 10 else axis(0, i) for i in range(1, 31)})


async def compare(engine: AsyncEngine, tmp_path: Path) -> dict[str, Any]:
    await _seed_jobs(engine)
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps({"ndcg_at_10": 0.0}))
    return await evaluate_mmr(
        engine,
        FakeEmbedder(),
        get_settings(),
        load_personas(FIXTURES / "personas.jsonl"),
        load_judgments(FIXTURES / "judgments.jsonl"),
        {"a": alike_and_unlike(), "b": alike_and_unlike(), "tiny": pool({1: axis(0)})},
        {"a": {1: 3, 11: 2}, "b": {2: 3}, "tiny": {1: 2}},
        as_of=AS_OF,
        baseline_path=baseline,
    )


@pytest.mark.usefixtures("clean_db")
async def test_mmr_report(engine: AsyncEngine, tmp_path: Path) -> None:
    report = await compare(engine, tmp_path)
    assert (report["lambda_off"], report["lambda_on"]) == (1.0, 0.8)
    personal = report["personal"]
    assert personal["similarity_at_10"]["change"]["mean"] < 0
    # A single job has no pair, so it says nothing about similarity.
    assert personal["per_persona"]["tiny"]["off"]["similarity_at_10"] is None
    for surface in (report["guest"], personal):
        for name in ("ndcg_at_10", "similarity_at_10", "companies_at_10", "unjudged_at_10"):
            row = surface[name]
            change = row["change"]
            assert change["mean"] == pytest.approx(row["on"] - row["off"])
            assert change["lo"] <= change["mean"] <= change["hi"]
    assert report["guest"]["personas"] == 3 and report["gate"]["gate"] == "passed"
    json.dumps(report, allow_nan=False)


def test_feedback_holds_out_the_saved_job(monkeypatch: pytest.MonkeyPatch) -> None:
    scored: list[tuple[bool, set[int]]] = []
    real = diversity_eval.order

    def spy(p: Pool, *args: Any, **kwargs: Any) -> list[int]:
        ids = real(p, *args, **kwargs)
        scored.append((bool(kwargs.get("personal")), set(ids)))
        return ids

    monkeypatch.setattr(diversity_eval, "order", spy)
    # Jobs 1, 2 and 3 share a trait. Jobs 4 to 14 do not, and are all graded 0.
    vectors = {i: axis(0, 1) if i <= 3 else axis(0, i) for i in range(14, 0, -1)}
    pools = {"likes": pool(vectors), "one": pool(vectors), "none": pool(vectors)}
    grades = {
        "likes": {i: 3 if i <= 3 else 0 for i in vectors},
        "one": {i: 2 if i == 1 else 0 for i in vectors},
        "none": dict.fromkeys(vectors, 1),
    }
    report = evaluate_feedback(pools, grades, ranking_config())
    assert report["evidence"] == "simulated"
    assert report["skipped"] == ["none", "one"]
    saved = report["variants"]["save"]
    assert saved["personas"] == 1 and saved["trials"] == 3
    assert saved["change"]["mean"] > 0
    assert all(len(ids) == 13 for _, ids in scored[:6])
    trials = saved["per_persona"]["likes"]["held_out"]
    assert trials == [1, 2, 3]
    for n, held_out in enumerate(trials):
        assert all(held_out not in ids for _, ids in scored[2 * n : 2 * n + 2])
    both = report["variants"]["save_and_skip"]
    assert both["personas"] == 1 and all(len(ids) == 12 for _, ids in scored[6:])
    assert report == evaluate_feedback(pools, grades, ranking_config())


def test_feedback_averages_within_a_persona_first() -> None:
    vectors = {i: axis(0, 1) if i <= 3 else axis(0, i) for i in range(14, 0, -1)}
    many = {i: 3 if i <= 3 else 0 for i in vectors}
    flat = {1: 2, 2: 2}
    pools = {"many": pool(vectors), "flat": pool({1: axis(0, 1), 2: axis(0, 1)})}
    report = evaluate_feedback(pools, {"many": many, "flat": flat}, ranking_config())
    rows = report["variants"]["save"]
    changes = [rows["per_persona"][p]["change"] for p in ("many", "flat")]
    assert changes[1] == 0
    assert rows["change"]["mean"] == pytest.approx(sum(changes) / 2)
    # "flat" has no job graded 0 to skip.
    assert report["variants"]["save_and_skip"]["skipped"] == ["flat"]


def mmr_result(**change: Any) -> dict[str, Any]:
    base = dict(guest=-0.02, personal=-0.02, guest_sim=-0.01, personal_sim=-0.01, gate="passed")
    v = base | change

    def surface(name: str) -> dict[str, Any]:
        return {
            "ndcg_at_10": {"change": {"mean": v[name]}},
            "similarity_at_10": {"change": {"mean": v[f"{name}_sim"]}},
        }

    return {
        "guest": surface("guest"),
        "personal": surface("personal"),
        "gate": {"gate": v["gate"]},
    }


def feedback_result(save: float = -0.02, both: float = -0.02) -> dict[str, Any]:
    return {
        "variants": {
            "save": {"change": {"mean": save}},
            "save_and_skip": {"change": {"mean": both}},
        }
    }


def test_verdict_accepts_the_limits() -> None:
    out = verdict(mmr_result(), feedback_result())
    assert (out["mmr_pass"], out["feedback_pass"], out["open_requirements"]) == (True, True, [])


@pytest.mark.parametrize(
    "change",
    [
        {"guest": -0.0201},
        {"personal": -0.0201},
        {"guest_sim": 0.0},
        {"personal_sim": 0.0},
        {"gate": "failed"},
        {"gate": "no_baseline"},
        {"guest": None},
    ],
)
def test_verdict_rejects_mmr(change: dict[str, Any]) -> None:
    out = verdict(mmr_result(**change), feedback_result())
    assert (out["mmr_pass"], out["open_requirements"]) == (False, ["RANK-10"])


@pytest.mark.parametrize("bad", [{"save": -0.0201}, {"both": -0.0201}, {"both": None}])
def test_verdict_rejects_feedback(bad: dict[str, Any]) -> None:
    out = verdict(mmr_result(), feedback_result(**bad))
    assert (out["feedback_pass"], out["open_requirements"]) == (False, ["RANK-09"])


def test_a_blocked_run_still_reports(
    database_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("snapshot.sha256", "snapshot.meta.json"):
        (tmp_path / name).write_bytes((diversity_eval.DATA / name).read_bytes())
    monkeypatch.setattr(diversity_eval, "DATA", tmp_path)
    monkeypatch.setenv("DATABASE_URL", database_url)
    get_settings.cache_clear()
    out = tmp_path / "out"
    result = CliRunner().invoke(cli.app, ["eval", "diversity", "--out", str(out)])
    assert result.exit_code == 1, result.output
    report = json.loads((out / "diversity.json").read_text())
    assert report["status"] == "blocked" and "not found" in report["reason"]
    assert report["open_requirements"] == ["RANK-10", "RANK-09"]
    for name in ("diversity.md", "feedback.md"):
        assert "blocked" in (out / name).read_text()


@pytest.mark.usefixtures("clean_db")
async def test_reports_say_what_the_evidence_is(engine: AsyncEngine, tmp_path: Path) -> None:
    mmr = await compare(engine, tmp_path)
    vectors = {i: axis(0, 1) if i <= 3 else axis(0, i) for i in range(14, 0, -1)}
    grades = {i: 3 if i <= 3 else 0 for i in vectors}
    feedback = evaluate_feedback({"p": pool(vectors)}, {"p": grades}, ranking_config())
    report = dict(
        status="measured",
        snapshot_sha256="abc",
        mmr=mmr,
        feedback=feedback,
        **verdict(mmr, feedback),
    )
    first = diversity_eval.feedback_markdown(report).split("\n\n")[1]
    assert "simulated" in first and "AI grades" in first and "not that users benefit" in first
    page = diversity_eval.mmr_markdown(report)
    assert "graded by AI models, not by people" in page and "nan" not in page.lower()
    async with engine.connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM llm_calls")) == 0
    assert math.isfinite(feedback["variants"]["save"]["change"]["mean"])
