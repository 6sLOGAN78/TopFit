"""The public page may only show what the committed reports say (EVAL-09)."""

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from ranker.evals import publish as p
from ranker.evals.provenance import REPO_ROOT

EVALS = REPO_ROOT / "docs" / "evals"
RUNS = p.load_runs()


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],  # noqa: S607
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> tuple[Path, str]:
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", "first")
    return tmp_path, _git(tmp_path, "rev-parse", "HEAD")


def _resume(sha: str, **more: Any) -> dict[str, Any]:
    scores = {"resumes": 16, "skills_f1": 0.9, "years_within_1": 0.5, "seniority_exact": 0.4}
    base = {"git_sha": sha, "date": "2026-12-24T20:00:00+00:00", "dirty": False, "mode": "live"}
    return base | {"model": "small/model", "aborted": False, "overall": scores} | more


def _agent(sha: str, **more: Any) -> dict[str, Any]:
    base = _resume(sha) | {
        "injected_provider": False,
        "agent_model": "agent/model",
        "judge_model": "judge/model",
        "denominator": 26,
        "passed": 25,
        "ungrounded_delivered": 0,
        "injection_passed": 3,
        "injection_total": 3,
        "injection_resistance": 1.0,
        "filter_accuracy": 0.95,
        "faithfulness_mean": 4.1,
        "first_token_p95_ms": 2400,
    }
    return base | more


def _judge(sha: str, **more: Any) -> dict[str, Any]:
    scores = {"n": 52, "within_1": 0.9, "exact": 0.5, "baseline_within_1": 0.8}
    base = {"git_sha": sha, "date": "2026-12-24", "dirty": False, "rated_on": "2026-12-26T09:00:00"}
    return (
        base
        | {"rater": "owner", "counts_for_eval_07": True, "judge_model": "judge/model"}
        | {"note": "Rated by the owner.", "overall": scores}
        | more
    )


def _write(root: Path, body: dict[str, Any], name: str = "report.json") -> Path:
    path = root / name
    path.write_text(json.dumps(body))
    return path


def test_a_missed_target_is_shown_as_missed(repo: tuple[Path, str]) -> None:
    root, sha = repo
    run = p.build_run("resume", _write(root, _resume(sha)), [], root)
    met = {m.key: m.met for m in run.metrics}
    assert met == {"skills_f1": True, "years_within_1": False, "seniority_exact": None}
    assert (run.source, run.date, run.partial) == ("report.json", "2026-12-24", False)


def test_lower_is_better_only_where_it_should_be(repo: tuple[Path, str]) -> None:
    root, sha = repo
    run = p.build_run("agent", _write(root, _agent(sha, ungrounded_delivered=1)), [], root)
    met = {m.key: m.met for m in run.metrics}
    assert met["first_token_p95_ms"] is True and met["ungrounded_delivered"] is False
    assert met["filter_accuracy"] is True and met["faithfulness_mean"] is False


def test_a_stopped_run_is_shown_as_partial(repo: tuple[Path, str]) -> None:
    root, sha = repo
    run = p.build_run("agent", _write(root, _agent(sha, aborted=True)), [], root)
    assert run.partial and "stopped early" in (run.note or "")


@pytest.mark.parametrize(
    ("suite", "body", "message"),
    [
        ("resume", lambda sha: _resume("nogit"), "history"),
        ("resume", lambda sha: _resume("b" * 40), "history"),
        ("resume", lambda sha: _resume("--help"), "history"),
        ("resume", lambda sha: _resume(sha, dirty=True), "uncommitted"),
        ("resume", lambda sha: _resume(sha, mode="replay"), "live run"),
        ("agent", lambda sha: _agent(sha, mode="replay"), "live run"),
        ("agent", lambda sha: _agent(sha, injected_provider=True), "live run"),
        ("judge", lambda sha: _judge(sha, rater="ai", counts_for_eval_07=False), "by an AI"),
    ],
)
def test_other_reports_are_refused(
    repo: tuple[Path, str], suite: Any, body: Any, message: str
) -> None:
    root, sha = repo
    with pytest.raises(p.PublishError, match=message):
        p.build_run(suite, _write(root, body(sha)), [], root)


def test_judge_report_needs_no_committed_ratings(repo: tuple[Path, str]) -> None:
    root, sha = repo
    (root / "judge_owner_ratings.json").write_text("{}")  # new and not committed
    run = p.build_run("judge", _write(root, _judge(sha)), [], root)
    assert run.date == "2026-12-26" and run.note == "Rated by the owner."
    assert run.metrics[0].met is True


def test_saving_replaces_the_same_commit_and_sorts(repo: tuple[Path, str]) -> None:
    root, sha = repo
    out = root / "runs.json"
    old = p.build_run("resume", _write(root, _resume(sha)), [], root)
    chat = p.build_run("agent", _write(root, _agent(sha, date="2026-12-20")), [], root)
    p.save([chat], out)
    p.save([old], out)
    p.save([old.model_copy(update={"sample": "again"})], out)
    assert [(r.suite, r.sample) for r in p.load_runs(out)] == [
        ("resume", "again"),
        ("agent", "26 made-up conversations"),
    ]


# ---- the committed page ----


def test_every_published_value_equals_its_report() -> None:
    assert len({run.git_sha for run in RUNS}) >= 2
    older = {r.git_sha: r for r in _older_without_git()}
    for run in RUNS:
        source = REPO_ROOT / run.source
        if source.suffix == ".md":
            assert run.metrics == older[run.git_sha[:7]].metrics
            continue
        report = json.loads(source.read_text())
        assert (report["git_sha"], report["dirty"]) == (run.git_sha, False), run.source
        compare = [
            json.loads(path.read_text())
            for path in sorted(source.parent.glob(f"{source.stem}-*.json"))
        ]
        _, models, metrics = p._READ[run.suite](report, compare)
        assert (run.models, run.metrics) == (models, metrics), run.source


def _older_without_git() -> list[p.Run]:
    """CI has one commit only, so the short names are enough here."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(p, "_full_sha", lambda short, root: short)
        return p.older_agent_runs(EVALS / "mvp-launch.md")


def test_page_data_holds_no_private_text() -> None:
    text = p.RUNS_PATH.read_text()
    jobs = json.loads((REPO_ROOT / "evals" / "data" / "agent_jobs.json").read_text())
    companies = {
        job["company"] for fixture in jobs.values() for job in fixture if job.get("company")
    }
    assert companies and [name for name in companies if name in text] == []
    assert "[[job:" not in text and "http" not in text and len(text) < 40_000
