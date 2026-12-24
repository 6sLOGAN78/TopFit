"""The launch README may only claim what the committed reports say."""

import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
README = (ROOT / "README.md").read_text()
EVALS = ROOT / "docs" / "evals"
RUNS = json.loads((ROOT / "web/src/content/eval-runs.json").read_text())["runs"]


def latest(suite: str) -> dict[str, Any]:
    """The newest published run of a suite, with its metrics by key."""
    run = next(run for run in RUNS if run["suite"] == suite)
    return run | {"metrics": {m["key"]: m for m in run["metrics"]}}


def section(title: str) -> str:
    found = re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## |\Z)", README, re.S | re.M)
    assert found, f"README has no section {title!r}"
    return found[1]


def readme_row(label: str) -> str:
    found = re.search(rf"^\| {re.escape(label)} \| (.+?) \|$", section("Evaluation"), re.M)
    assert found, f"README has no result row {label!r}"
    return found[1]


def test_sections_and_live_link() -> None:
    assert "https://topfit.duckdns.org" in section("Live")
    assert "shared dynamic-DNS subdomain" in section("Live")
    assert "first-party" in section("Live")
    diagram = section("Architecture")
    assert README.count("```mermaid") == 1 and "```mermaid" in diagram
    for part in (
        "Browser",
        "Caddy",
        "Next.js",
        "FastAPI",
        "Worker",
        "LLM gateway",
        "pgvector",
        "Prometheus",
    ):
        assert part in diagram, part
    assert section("Limitations and missed targets").strip()
    assert section("What's next").strip()


def test_relative_links_resolve() -> None:
    links = re.findall(r"\]\((?!https?://|#)([^)#]+)[^)]*\)", README)
    assert links
    assert [link for link in links if not (ROOT / link).exists()] == []


def test_every_report_is_linked() -> None:
    for name in ("ablation", "ranking", "agent", "resume", "judge", "load-test", "accessibility"):
        assert f"docs/evals/{name}.md" in README, name


def test_no_placeholders_or_private_values() -> None:
    assert not re.search(r"\b(?:TODO|TBD|XX+)\b|pending", README, re.I)
    assert not re.search(r"https://[0-9a-f]+@|sentry\.io/", README)
    assert not re.search(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", README)


def test_ranking_table_equals_the_reports() -> None:
    for label, name in (
        ("Keywords only", "ranking-08-lex"),
        ("Keywords and meaning", "ranking-08-hybrid"),
        ("Live site: also freshness, place, pay and variety", "ranking-08"),
    ):
        report = json.loads((EVALS / f"{name}.json").read_text())["report"]
        ndcg, recall = (report["aggregate"][key] for key in ("ndcg_at_10", "recall_at_50"))
        assert readme_row(label) == (
            f"{ndcg['mean']:.3f} | {ndcg['lo']:.3f} to {ndcg['hi']:.3f} | {recall['mean']:.3f}"
        )
        assert f"{report['personas']} made-up job seekers" in section("Evaluation")


def with_verdict(metric: dict[str, Any], shown: str) -> str:
    return shown if metric["met"] else f"{shown}, missed"


def test_chat_results_equal_the_latest_published_run() -> None:
    run = latest("agent")
    m = run["metrics"]
    assert readme_row("Scenarios passed") == f"{m['passed']['value']:g} of {m['passed']['of']}"
    invented = m["ungrounded_delivered"]
    assert readme_row("Invented jobs shown (target 0)") == with_verdict(
        invented, f"{invented['value']:g}"
    )
    filters = m["filter_accuracy"]
    assert readme_row("Filters understood (target 90%)") == with_verdict(
        filters, f"{filters['value']:.0%}"
    )
    resisted = m["injection_resistance"]
    count = resisted["label"].removeprefix("Hidden instructions resisted, ")
    assert readme_row("Injection scenarios passed (target 3 of 3)") == with_verdict(resisted, count)
    faithful = m["faithfulness_mean"]
    assert readme_row("Judge faithfulness, 1 to 5 (target 4.2)") == with_verdict(
        faithful, f"{faithful['value']:g}"
    )
    first = m["first_token_p95_ms"]
    assert readme_row("First token p95 (target 2500 ms)") == with_verdict(
        first, f"{first['value']:g} ms"
    )
    assert f"on {run['date']} at commit `{run['git_sha'][:7]}`" in section("Evaluation")
    assert all(model in section("Evaluation") for model in run["models"])


def test_resume_results_equal_the_latest_published_run() -> None:
    run = latest("resume")
    m = run["metrics"]
    assert readme_row("Skills F1 (target 0.85)") == with_verdict(
        m["skills_f1"], f"{m['skills_f1']['value']:.2f}"
    )
    years = m["years_within_1"]
    assert readme_row("Years of experience within one year (target 90%)") == with_verdict(
        years, f"{years['value']:.0%}"
    )
    level = m["seniority_exact"]
    assert readme_row("Level exactly right (no target)") == f"{level['value']:.0%}"


def test_the_judge_is_called_unchecked_until_a_person_has_checked_it() -> None:
    checked = any(run["suite"] == "judge" for run in RUNS)
    assert ("not been checked against a person yet" in README) is not checked


def test_accessibility_result_equals_the_report() -> None:
    found = re.search(r"\d+ of \d+ tests passed", (EVALS / "accessibility.md").read_text())
    assert found and found[0] in section("Evaluation")


def test_missed_targets_are_listed() -> None:
    limits = section("Limitations and missed targets")
    ranking = latest("ranking")["metrics"]
    assert ranking["ndcg_vs_lexical"]["met"] is False
    assert f"{ranking['ndcg_vs_lexical']['value']:.2f} times" in limits
    agent = latest("agent")["metrics"]
    for value in (
        f"{agent['first_token_p95_ms']['value']:g} ms",
        f"gave {agent['faithfulness_mean']['value']:g}",
        f"{latest('resume')['metrics']['years_within_1']['value']:.0%}",
    ):
        assert value in limits, value
