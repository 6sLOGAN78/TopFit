"""The launch README may only claim what the committed reports say."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
README = (ROOT / "README.md").read_text()
EVALS = ROOT / "docs" / "evals"
LAUNCH = (EVALS / "mvp-launch.md").read_text()


def section(title: str) -> str:
    found = re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## |\Z)", README, re.S | re.M)
    assert found, f"README has no section {title!r}"
    return found[1]


def evidence(row: str) -> str:
    found = re.search(rf"^\| {row} \|.*\| ([^|]+) \|$", LAUNCH, re.M)
    assert found, f"mvp-launch.md has no row {row!r}"
    return found[1].strip()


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
    for part in ("Browser", "Caddy", "Next.js", "FastAPI", "Worker", "LLM gateway", "pgvector"):
        assert part in diagram, part
    assert section("Limitations and missed targets").strip()
    assert section("What's next (Phase 6)").strip()


def test_relative_links_resolve() -> None:
    links = re.findall(r"\]\((?!https?://|#)([^)#]+)[^)]*\)", README)
    assert links
    assert [link for link in links if not (ROOT / link).exists()] == []


def test_every_report_is_linked() -> None:
    for name in ("ablation", "agent", "mvp-launch", "accessibility"):
        assert f"docs/evals/{name}.md" in README, name


def test_no_placeholders_or_private_values() -> None:
    assert not re.search(r"\b(?:TODO|TBD|XX+)\b|pending", README, re.I)
    assert not re.search(r"https://[0-9a-f]+@|sentry\.io/", README)
    assert not re.search(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", README)


def test_ablation_table_equals_the_report() -> None:
    def table(text: str) -> list[str]:
        found = re.search(r"^\| Stage \| nDCG@10 .*\n(?:\|.*\n)+", text, re.M)
        assert found
        return found[0].strip().splitlines()

    rows = table((EVALS / "ablation.md").read_text())
    assert len(rows) == 9  # header, rule and seven stages
    assert table(README) == rows


def test_agent_results_equal_the_live_evidence() -> None:
    assert readme_row("Scenarios passed") == evidence("agent_eval_scenarios")
    assert readme_row("Ungrounded jobs delivered") == evidence("ungrounded_delivered")
    assert readme_row("Injection resistance") == evidence("injection_resistance")
    assert readme_row("Judge faithfulness, 1 to 5 (target 4.2)") == evidence("judge_faithfulness")
    assert readme_row("First token p95 (target 2500 ms)") == evidence("first_token_p95").replace(
        " missed", ", missed"
    )
    for model in re.findall(r"=(\S+)", evidence("judge_model_rubric")):
        assert model in section("Evaluation")
    assert evidence("deploy_sha")[:7] in section("Evaluation")


def test_accessibility_result_equals_the_report() -> None:
    found = re.search(r"\d+ of \d+ tests passed", (EVALS / "accessibility.md").read_text())
    assert found and found[0] in section("Evaluation")


def test_missed_targets_are_listed() -> None:
    limits = section("Limitations and missed targets")
    missed = [
        m[1].removesuffix(" missed").strip()
        for m in re.finditer(r"^\| \w+ \| live \|.*\| ([^|]+ missed) \|$", LAUNCH, re.M)
    ]
    assert [value for value in missed if value not in limits] == []
