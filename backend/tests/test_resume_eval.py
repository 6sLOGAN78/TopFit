"""The resume eval: scoring by hand-computed values, canned model replies, no network."""

import asyncio
import json
import re
import subprocess
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from ranker import cli
from ranker.config_loader import load_config
from ranker.evals import resume_eval
from ranker.evals.agent_eval import (
    EvalDatabase,
    EvalReport,
    LiveConfigError,
    disposable_database,
)
from ranker.evals.provenance import read_provenance
from ranker.evals.resume_eval import (
    RESUMES_DIR,
    ResumeGold,
    ResumeReport,
    compare,
    load_gold,
    run_resume_eval,
    score,
)
from ranker.ingest.skills import SkillsConfig
from ranker.llm.errors import LLMOutputInvalid
from ranker.llm.schemas import CandidateProfile


@pytest.fixture(scope="module")
async def database() -> AsyncIterator[EvalDatabase]:
    async with disposable_database() as db:
        yield db


def profile(skills: list[str], years: float, level: str) -> CandidateProfile:
    return CandidateProfile.model_validate(
        {
            "full_name": "Made Up",
            "headline": None,
            "years_experience": years,
            "seniority": level,
            "skills": skills,
            "primary_roles": [],
            "location": None,
        }
    )


def gold(id_: str, skills: list[str], years: float, level: str) -> ResumeGold:
    return ResumeGold.model_validate(
        {
            "id": id_,
            "file": "r01_backend.txt",
            "layout": "text",
            "skills": skills,
            "years_experience": years,
            "seniority": level,
        }
    )


# ---- which code was measured ----


def test_a_clean_and_a_changed_tree_are_told_apart(tmp_path: Path) -> None:
    def git(*args: str) -> str:
        done = subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],  # noqa: S607
            cwd=tmp_path,
            check=True,
            capture_output=True,
            text=True,
        )
        return done.stdout.strip()

    code, report = tmp_path / "backend" / "a.py", tmp_path / "docs" / "report.json"
    for file in (code, report):
        file.parent.mkdir()
        file.write_text("1")
    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "one")
    clean = read_provenance(tmp_path)
    assert (clean.git_sha, clean.dirty) == (git("rev-parse", "HEAD"), False)
    assert datetime.fromisoformat(clean.date).tzinfo is not None

    report.write_text("2")
    assert not read_provenance(tmp_path).dirty, "a written report does not change the code"
    new = tmp_path / "backend" / "new.py"
    new.write_text("1")
    assert read_provenance(tmp_path).dirty, "a new file counts"
    new.unlink()
    code.write_text("2")
    assert read_provenance(tmp_path).dirty


def test_without_git_a_run_is_never_clean(tmp_path: Path) -> None:
    assert read_provenance(tmp_path / "nowhere").dirty


def test_every_report_says_which_code_it_measured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wanted = {"git_sha", "date", "dirty"}
    assert wanted <= set(EvalReport.model_fields) and wanted <= set(ResumeReport.model_fields)

    class Report:
        def model_dump(self, **_: Any) -> dict[str, Any]:
            return {}

    class Engine:
        async def dispose(self) -> None: ...

    class Gate:
        status = "pass"

        def as_json(self) -> dict[str, Any]:
            return {}

    async def run(*_: Any, **__: Any) -> Report:
        return Report()

    for name, stand_in in {
        "get_settings": lambda: None,
        "load_personas": lambda _: [],
        "load_judgments": lambda _: {},
        "create_engine_from_settings": lambda _: Engine(),
        "build_embedder": lambda _: None,
        "run_ranking_eval": run,
        "check_gate": lambda *_: Gate(),
        "ranking_markdown": lambda _: "",
    }.items():
        monkeypatch.setattr(cli, name, stand_in)
    here = tmp_path / "x"
    now = datetime.now(UTC)
    asyncio.run(cli._eval_ranking(here, here, now, "hybrid", None, 0.02, None, tmp_path))
    [written] = tmp_path.glob("*.json")
    assert wanted <= set(json.loads(written.read_text()))


# ---- the resumes and their labels ----


def test_labels_match_the_files_and_the_skill_list() -> None:
    loaded = load_gold()
    known = {s.canonical for s in load_config("skills.yaml", SkillsConfig).skills}
    assert len(loaded) == len({g.id for g in loaded}) == 16
    assert {g.file for g in loaded} == {p.name for p in RESUMES_DIR.iterdir()}
    for item in loaded:
        assert item.skills and set(item.skills) <= known, item.id
        assert len(set(item.skills)) == len(item.skills)
    assert sorted(g.layout for g in loaded if g.layout != "text") == [
        "pdf",
        "pdf",
        "pdf_two_columns",
        "pdf_two_columns",
    ]
    assert {g.seniority for g in loaded} == {"intern", "junior", "mid", "senior", "lead"}


async def test_resumes_are_made_up_and_readable() -> None:
    for item in load_gold():
        text = await resume_eval._resume_text(RESUMES_DIR / item.file)
        assert len(text) > 300, item.id
        addresses = re.findall(r"\S+@\S+", text)
        assert addresses and all(a.endswith("@example.com") for a in addresses), item.id
        assert not re.search(r"\+\d|\d[\d\s()-]{7,}\d", re.sub(r"\d{4} - ", "", text)), item.id


# ---- scoring ----


def test_scores_against_hand_computed_values() -> None:
    first = gold("a", ["python", "django", "redis"], 4.0, "mid")
    second = gold("b", ["java"], 10.0, "lead")
    results = [
        compare(first, profile(["python", "django", "aws"], 5.0, "mid")),  # 2 right, 1 of each
        compare(second, None, "LLMOutputInvalid"),
    ]
    # 2 correct; 3 found; 4 wanted. The failed parse counts as wrong everywhere.
    scores = score(results)
    assert scores.skills_precision == pytest.approx(2 / 3, abs=1e-4)
    assert scores.skills_recall == 0.5
    assert scores.skills_f1 == pytest.approx(4 / 7, abs=1e-4)
    assert (scores.years_within_1, scores.seniority_exact) == (0.5, 0.5)
    assert (results[0].skills_missed, results[0].skills_extra) == (["redis"], ["aws"])


@pytest.mark.parametrize(
    ("years", "ok"), [(3.2, True), (5.2, True), (3.1, False), (5.3, False), (4.2, True)]
)
def test_years_may_be_off_by_exactly_one(years: float, ok: bool) -> None:
    assert compare(gold("a", ["python"], 4.2, "mid"), profile([], years, "mid")).years_ok is ok


async def test_canned_answers_go_through_the_production_parser(database: EvalDatabase) -> None:
    items = [
        gold("a", ["python", "nodejs"], 4.0, "mid"),
        gold("b", ["python"], 1.0, "junior"),
        gold("c", ["python"], 1.0, "junior").model_copy(
            update={"file": "r11_tech_lead_two_columns_pdf.pdf", "layout": "pdf_two_columns"}
        ),
    ]
    report = await run_resume_eval(
        "replay",
        database=database,
        gold=items,
        answers={
            # "Node.js" is only right after the production code has normalised it.
            "a": lambda: profile(["Python", "Node.js"], 4.0, "mid"),
            "b": LLMOutputInvalid("not a profile"),
            "c": lambda: profile(["Python"], 1.0, "junior"),
        },
    )
    by_id = {r.id: r for r in report.results}
    assert by_id["a"].skills_correct == 2 and by_id["a"].error is None
    assert by_id["b"].error == "LLMOutputInvalid" and not by_id["b"].seniority_ok
    assert (report.failures, report.overall.resumes) == (1, 3)
    assert {k: s.resumes for k, s in report.by_source.items()} == {"text": 2, "pdf": 1}
    assert report.by_source["pdf"].skills_f1 == 1.0
    assert report.spent_usd is None and report.model == "scripted"


async def test_live_refuses_a_model_that_may_keep_resumes(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_database() -> Any:
        raise AssertionError("no database may start")

    monkeypatch.setattr(resume_eval, "disposable_database", no_database)
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "not-a-key")
    monkeypatch.setenv("OPENROUTER_MODEL", "some/model:free")
    with pytest.raises(LiveConfigError, match="may keep"):
        await run_resume_eval("live", max_usd=0.05)
    with pytest.raises(LiveConfigError, match="above 0"):
        await run_resume_eval("live", max_usd=0)
