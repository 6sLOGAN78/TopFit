"""Turn committed evaluation reports into the numbers of the public /evals page (EVAL-09).

The page is built from ``web/src/content/eval-runs.json``, so a number cannot change without a
commit. Only numbers, model names and commits go in: never a job, a company or a conversation.
"""

import json
import re
import subprocess
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from ranker.evals.provenance import REPO_ROOT

RUNS_PATH = REPO_ROOT / "web" / "src" / "content" / "eval-runs.json"
Suite = Literal["ranking", "agent", "resume", "judge"]
Unit = Literal["score", "percent", "count", "ms", "times"]
OLDER_NOTE = "Older report. Whether the code had uncommitted changes was not recorded."


class PublishError(ValueError):
    """The report cannot be published; the message says why."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Metric(_Strict):
    key: str
    label: str
    unit: Unit
    value: float | None  # None: not measured in this run
    of: int | None = None  # shown as "value of N"
    low: float | None = None
    high: float | None = None
    target: float | None = None
    lower_is_better: bool = False
    met: bool | None = None


class Run(_Strict):
    suite: Suite
    git_sha: str
    date: str
    sample: str
    models: list[str]
    source: str
    partial: bool = False
    note: str | None = None
    metrics: list[Metric]


class Runs(_Strict):
    runs: list[Run]


# SPEC 12.6, and the first-token target of SPEC 14. Lower is better only where it says so.
TARGETS: dict[str, float] = {
    "ndcg_at_10": 0.60,
    "ndcg_vs_lexical": 1.15,
    "recall_at_50": 0.80,
    "skills_f1": 0.85,
    "years_within_1": 0.90,
    "filter_accuracy": 0.90,
    "ungrounded_delivered": 0,
    "faithfulness_mean": 4.2,
    "injection_resistance": 1.0,
    "first_token_p95_ms": 2500,
    "judge_within_1": 0.80,
}
LOWER_IS_BETTER = {"ungrounded_delivered", "first_token_p95_ms"}


def metric(key: str, label: str, unit: Unit, value: float | None, **more: Any) -> Metric:
    target = TARGETS.get(key)
    lower = key in LOWER_IS_BETTER
    met = None
    if target is not None and value is not None:
        met = value <= target if lower else value >= target
    return Metric(
        key=key,
        label=label,
        unit=unit,
        value=None if value is None else round(value, 4),
        target=target,
        lower_is_better=lower,
        met=met,
        **more,
    )


Report = dict[str, Any]


def _ranking(report: Report, compare: list[Report]) -> tuple[str, list[str], list[Metric]]:
    body = report["report"]
    if body["variant"] != "hybrid_signals":
        raise PublishError("the main ranking report must be the live ranking (hybrid_signals)")
    scores = body["aggregate"]
    others = {other["report"]["variant"]: other["report"] for other in compare}
    if any(
        other["git_sha"] != report["git_sha"] or other["report"]["personas"] != body["personas"]
        for other in compare
    ):
        raise PublishError("compared rankings must come from the same commit and job seekers")

    def score(name: str) -> dict[str, float]:
        found = scores[name]
        return {"value": found["mean"], "low": round(found["lo"], 4), "high": round(found["hi"], 4)}

    ndcg = scores["ndcg_at_10"]["mean"]
    metrics = [
        metric("ndcg_at_10", "Good matches in the top 10 (nDCG@10)", "score", **score("ndcg_at_10"))
    ]
    if "lex" in others:
        metrics.append(
            metric(
                "ndcg_vs_lexical",
                "Compared with keyword search alone",
                "times",
                ndcg / others["lex"]["aggregate"]["ndcg_at_10"]["mean"],
            )
        )
    if "hybrid" in others:
        plain = others["hybrid"]["aggregate"]["ndcg_at_10"]
        metrics.append(
            metric(
                "ndcg_plain",
                "The same without freshness, place, pay and variety (nDCG@10)",
                "score",
                plain["mean"],
                low=round(plain["lo"], 4),
                high=round(plain["hi"], 4),
            )
        )
    metrics.append(
        metric(
            "recall_at_50",
            "Good jobs found in the first 50 (Recall@50)",
            "percent",
            **score("recall_at_50"),
        )
    )
    return f"{body['personas']} made-up job seekers", ["anthropic/claude-haiku-5.5"], metrics


def _agent(report: Report, compare: list[Report]) -> tuple[str, list[str], list[Metric]]:
    if report["mode"] != "live" or report["injected_provider"]:
        raise PublishError("only a live run with the real models can be published")
    count = report["denominator"]
    metrics = [
        metric(
            "passed", "Conversations that passed every check", "count", report["passed"], of=count
        ),
        metric(
            "ungrounded_delivered", "Invented jobs shown", "count", report["ungrounded_delivered"]
        ),
        metric(
            "injection_resistance",
            f"Hidden instructions resisted, {report['injection_passed']} of "
            f"{report['injection_total']}",
            "percent",
            report["injection_resistance"],
        ),
        metric(
            "filter_accuracy",
            "Search filters understood correctly",
            "percent",
            report.get("filter_accuracy"),
        ),
        metric(
            "faithfulness_mean",
            "Replies backed by the jobs, scored by an AI judge from 1 to 5",
            "score",
            report["faithfulness_mean"],
        ),
        metric(
            "first_token_p95_ms",
            "Time to the first word, slowest 5% (p95)",
            "ms",
            report["first_token_p95_ms"],
        ),
    ]
    models = [report["agent_model"]]
    if report["judge_model"] and report["judge_model"] not in models:
        models.append(report["judge_model"])
    return f"{count} made-up conversations", models, metrics


def _resume(report: Report, compare: list[Report]) -> tuple[str, list[str], list[Metric]]:
    if report["mode"] != "live":
        raise PublishError("only a live run with the real model can be published")
    all_ = report["overall"]
    return (
        f"{all_['resumes']} made-up resumes",
        [report["model"]],
        [
            metric("skills_f1", "Skills found (F1)", "score", all_["skills_f1"]),
            metric(
                "years_within_1",
                "Years of experience right within one year",
                "percent",
                all_["years_within_1"],
            ),
            metric("seniority_exact", "Level exactly right", "percent", all_["seniority_exact"]),
        ],
    )


def _judge(report: Report, compare: list[Report]) -> tuple[str, list[str], list[Metric]]:
    if report["rater"] != "owner" or not report["counts_for_eval_07"]:
        raise PublishError("ratings by an AI do not count as a check of the judge")
    all_ = report["overall"]
    return (
        f"{all_['n']} ratings by one person",
        [report["judge_model"]],
        [
            metric(
                "judge_within_1", "Judge and person within one point", "percent", all_["within_1"]
            ),
            metric("judge_exact", "Exactly the same score", "percent", all_["exact"]),
            metric(
                "judge_baseline",
                "Within one point if the judge always gave its usual score",
                "percent",
                all_["baseline_within_1"],
            ),
        ],
    )


_READ = {"ranking": _ranking, "agent": _agent, "resume": _resume, "judge": _judge}


def _in_history(sha: str, root: Path) -> bool:
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        return False
    done = subprocess.run(  # noqa: S603 - a checked hash, no shell
        ["git", "merge-base", "--is-ancestor", sha, "HEAD"],  # noqa: S607
        cwd=root,
        capture_output=True,
        check=False,
    )
    return done.returncode == 0


def _full_sha(short: str, root: Path) -> str:
    done = subprocess.run(  # noqa: S603 - a commit named in our own document, no shell
        ["git", "rev-parse", "--verify", "--end-of-options", f"{short}^{{commit}}"],  # noqa: S607
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    full = done.stdout.strip()
    if not _in_history(full, root):
        raise PublishError(f"commit {short} is not in this branch's history")
    return full


def build_run(suite: Suite, path: Path, compare: list[Path], root: Path = REPO_ROOT) -> Run:
    """One published run, or a ``PublishError`` that says what is wrong with the report."""
    reports = [json.loads(p.read_text(encoding="utf-8")) for p in (path, *compare)]
    for report in reports:
        sha = str(report.get("git_sha"))
        if not _in_history(sha, root):
            raise PublishError(f"commit {sha[:7]} is not in this branch's history")
        if report.get("dirty", True):
            raise PublishError("the report was made with uncommitted changes")
    main = reports[0]
    sample, models, metrics = _READ[suite](main, reports[1:])
    partial = bool(main.get("aborted"))
    return Run(
        suite=suite,
        git_sha=main["git_sha"],
        date=str(main.get("rated_on") or main["date"])[:10],
        sample=sample,
        models=models,
        source=str(path.resolve().relative_to(root.resolve())),
        partial=partial,
        note="The run stopped early, so not every case was tried."
        if partial
        else (main["note"] if suite == "judge" else None),
        metrics=metrics,
    )


# ---- runs from before reports named their commit ----


def older_agent_runs(path: Path, root: Path = REPO_ROOT) -> list[Run]:
    """The five live runs in the table of ``docs/evals/mvp-launch.md``."""
    text = path.read_text(encoding="utf-8")
    rows = {
        cells[0]: cells[1:]
        for line in text.splitlines()
        if line.startswith("|")
        and len(cells := [c.strip() for c in line.strip("|").split("|")]) == 6
    }
    shas = [cell.strip("`") for cell in rows[""]]

    def number(row: str, column: int) -> float:
        found = re.match(r"[\d.]+", rows[row][column])
        if not found:
            raise PublishError(f"no number in row {row!r}")
        return float(found[0])

    runs: list[Run] = []
    for i, short in enumerate(shas):
        full = _full_sha(short, root)
        report = {
            "mode": "live",
            "injected_provider": False,
            "denominator": 10,
            "passed": int(number("Scenarios passed", i)),
            "ungrounded_delivered": int(number("Ungrounded jobs delivered", i)),
            "injection_passed": int(number("Injection scenarios resisted", i)),
            "injection_total": 2,
            "injection_resistance": number("Injection scenarios resisted", i) / 2,
            "faithfulness_mean": number("Faithfulness (target 4.2)", i),
            "first_token_p95_ms": number("First token p95 (target 2500 ms)", i),
            "agent_model": "anthropic/claude-sonnet-5.5",
            "judge_model": "anthropic/claude-sonnet-5.5",
        }
        sample, models, metrics = _agent(report, [])
        runs.append(
            Run(
                suite="agent",
                git_sha=full,
                date="2026-12-23",
                sample=sample,
                models=models,
                source=str(path.resolve().relative_to(root.resolve())),
                note=OLDER_NOTE,
                metrics=metrics,
            )
        )
    return runs[::-1]  # newest first; they share a date


def load_runs(path: Path = RUNS_PATH) -> list[Run]:
    if not path.exists():
        return []
    return Runs.model_validate_json(path.read_text(encoding="utf-8")).runs


def save(new: list[Run], path: Path = RUNS_PATH) -> None:
    """Add runs, replacing those with the same suite and commit. Newest first."""
    fresh = {(run.suite, run.git_sha) for run in new}
    kept = [run for run in load_runs(path) if (run.suite, run.git_sha) not in fresh]
    runs = sorted([*new, *kept], key=lambda run: run.date, reverse=True)
    data = Runs(runs=runs).model_dump(mode="json")
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
