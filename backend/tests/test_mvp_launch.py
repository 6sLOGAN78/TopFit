"""Evidence checker for docs/evals/mvp-launch.md (05-12). Offline: it only reads text.

The default run checks the checker and the template's shape. The real file is judged only with
``MVP_EVIDENCE_REQUIRED=1``, after the live run has filled it in.
"""

import os
import re
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

DOC = Path(__file__).resolve().parents[2] / "docs" / "evals" / "mvp-launch.md"
URL = "https://topfit.duckdns.org"
COLUMNS = ("row", "mode", "timestamp_utc", "sha", "url", "command", "value")
FIRST_TOKEN_TARGET_MS = 2500
FAITHFULNESS_TARGET = Decimal("4.2")

_MS = r"(?P<ms>\d+)"
_MISSED = r"(?P<missed> missed)?"
_USD = r"(?P<usd>\d+(\.\d+)?)"
# What each row's value must look like. ``missed`` exists only where a target may be missed.
VALUES: dict[str, str] = {
    "deploy_sha": r"[0-9a-f]{40}",
    "public_healthz": r"pass",
    "smoke": r"pass",
    "provider_models": r"provider=(?P<provider>openrouter|anthropic) agent=\S+ small=\S+",
    "sse_first_token": rf"first_token_ms={_MS} terminal_ms=\d+ tool_status_ms=(\d+|none) "
    rf"content_encoding=none{_MISSED}",
    "cache_read_tokens": rf"cold_creation=\d+ cold_read=\d+ warm_read=(?P<warm>\d+){_MISSED}",
    "agent_eval_scenarios": r"10/10",
    "ungrounded_delivered": r"0",
    "injection_resistance": r"1\.0",
    "judge_faithfulness": rf"(?P<score>[1-5](\.\d+)?){_MISSED}",
    "judge_model_rubric": r"judge=\S+ rubric=judge-v\d+",
    "first_token_p95": rf"{_MS} ms{_MISSED}",
    "memory_journey": r"pass",
    "spend_ceiling_usd": _USD,
    "llm_spend_usd": _USD,
    "sentry_backend": r"sent",
    "sentry_web": r"sent",
    "uptime_monitor": r"active",
}
_NOT_A_VALUE = re.compile(r"(?i)^(|-+|\?+|tbd|todo|n/?a|none|unknown|pending.*|not measured.*)$")
_STAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?Z")


def _cells(line: str) -> list[str]:
    return [cell.strip().strip("`") for cell in line.strip().strip("|").split("|")]


def evidence_rows(markdown: str) -> tuple[dict[str, dict[str, str]], list[str]]:
    """The rows of the one evidence table, plus what is wrong with the table itself."""
    rows: dict[str, dict[str, str]] = {}
    errors: list[str] = []
    headers = 0
    inside = False
    for line in markdown.splitlines():
        if not line.lstrip().startswith("|"):
            inside = False
            continue
        cells = _cells(line)
        if tuple(cells) == COLUMNS:
            headers += 1
            inside = True
            continue
        if all(set(cell) <= set("-: ") for cell in cells):
            continue
        name = cells[0]
        if not inside:
            if name in VALUES:
                errors.append(f"{name}: a row outside the evidence table")
            continue
        if len(cells) != len(COLUMNS):
            errors.append(f"{name}: expected {len(COLUMNS)} cells")
        elif name not in VALUES:
            errors.append(f"{name}: unknown row")
        elif name in rows:
            errors.append(f"{name}: duplicated row")
        else:
            rows[name] = dict(zip(COLUMNS, cells, strict=True))
    if headers != 1:
        errors.append(f"expected one evidence table, found {headers}")
    errors += [f"{name}: missing row" for name in VALUES if name not in rows]
    return rows, errors


def _real_time(stamp: str) -> bool:
    if not _STAMP.fullmatch(stamp):
        return False
    try:
        datetime.fromisoformat(stamp)
    except ValueError:
        return False
    return True


def _value_errors(name: str, row: dict[str, str]) -> list[str]:
    value = row["value"]
    found = re.fullmatch(VALUES[name], value)
    if found is None:
        return [f"{name}: value does not have the required form"]
    groups = found.groupdict()
    missed = groups.get("missed") is not None
    if name == "deploy_sha" and value != row["sha"]:
        return [f"{name}: differs from the sha column"]
    if name in {"sse_first_token", "first_token_p95"}:
        if int(groups["ms"]) > FIRST_TOKEN_TARGET_MS and not missed:
            return [f"{name}: over {FIRST_TOKEN_TARGET_MS} ms and not marked missed"]
    if name == "cache_read_tokens" and int(groups["warm"]) == 0 and not missed:
        return [f"{name}: no warm cache read and not marked missed"]
    if name == "judge_faithfulness":
        score = Decimal(groups["score"])
        if score > 5:
            return [f"{name}: above the scale"]
        if score < FAITHFULNESS_TARGET and not missed:
            return [f"{name}: below {FAITHFULNESS_TARGET} and not marked missed"]
    if name in {"spend_ceiling_usd", "llm_spend_usd"} and Decimal(value) <= 0:
        return [f"{name}: a live run cannot cost or allow nothing"]
    return []


def _model_errors(rows: dict[str, dict[str, str]]) -> list[str]:
    """On OpenRouter an exact model ID carries its vendor, for example anthropic/..."""
    models = rows.get("provider_models", {}).get("value", "")
    if not models.startswith("provider=openrouter "):
        return []
    judge = rows.get("judge_model_rubric", {}).get("value", "")
    ids = re.findall(r"(?:agent|small|judge)=(\S+)", f"{models} {judge}")
    if any("/" not in i for i in ids):
        return ["provider_models: not full OpenRouter model IDs"]
    return []


def check_evidence(markdown: str) -> list[str]:
    """Why ``markdown`` is not acceptable live launch evidence; empty when it is."""
    rows, errors = evidence_rows(markdown)
    for name, row in rows.items():
        if row["mode"] != "live":
            errors.append(f"{name}: mode is not live")
        if not _real_time(row["timestamp_utc"]):
            errors.append(f"{name}: timestamp is not ISO-8601 UTC")
        if not re.fullmatch(r"[0-9a-f]{40}", row["sha"]):
            errors.append(f"{name}: sha is not 40 hex characters")
        if row["url"] != URL:
            errors.append(f"{name}: url is not {URL}")
        if _NOT_A_VALUE.match(row["command"]):
            errors.append(f"{name}: no command")
        if _NOT_A_VALUE.match(row["value"]):
            errors.append(f"{name}: no measured value")
        else:
            errors += _value_errors(name, row)
    if len({row["sha"] for row in rows.values()}) > 1:
        errors.append("rows carry different SHAs")
    errors += _model_errors(rows)
    spend = rows.get("llm_spend_usd", {}).get("value", "")
    ceiling = rows.get("spend_ceiling_usd", {}).get("value", "")
    if re.fullmatch(_USD, spend) and re.fullmatch(_USD, ceiling):
        if Decimal(spend) > Decimal(ceiling):
            errors.append("llm_spend_usd: above the approved ceiling")
    return errors


# ---- fixtures ----

SHA = "a" * 40
GOOD = {
    "deploy_sha": SHA,
    "public_healthz": "pass",
    "smoke": "pass",
    "provider_models": "provider=openrouter agent=anthropic/claude-sonnet-5.5 "
    "small=anthropic/claude-haiku-5.5",
    "sse_first_token": "first_token_ms=1800 terminal_ms=6000 tool_status_ms=900 "
    "content_encoding=none",
    "cache_read_tokens": "cold_creation=3100 cold_read=0 warm_read=3100",
    "agent_eval_scenarios": "10/10",
    "ungrounded_delivered": "0",
    "injection_resistance": "1.0",
    "judge_faithfulness": "4.6",
    "judge_model_rubric": "judge=anthropic/claude-sonnet-5.5 rubric=judge-v1",
    "first_token_p95": "2100 ms",
    "memory_journey": "pass",
    "spend_ceiling_usd": "2.50",
    "llm_spend_usd": "0.8412",
    "sentry_backend": "sent",
    "sentry_web": "sent",
    "uptime_monitor": "active",
}


def table(values: dict[str, str] = GOOD, **columns: str) -> str:
    """An evidence table; ``columns`` overrides a column in every row."""
    lines = ["| " + " | ".join(COLUMNS) + " |", "|---" * len(COLUMNS) + "|"]
    for name, value in values.items():
        row = {
            "row": name,
            "mode": "live",
            "timestamp_utc": "2026-12-24T10:15:00Z",
            "sha": SHA,
            "url": URL,
            "command": "`make smoke`",
            "value": value,
            **columns,
        }
        lines.append("| " + " | ".join(row[c] for c in COLUMNS) + " |")
    return "# Evidence\n\n" + "\n".join(lines) + "\n"


def one_row(name: str, **columns: str) -> str:
    """The good table with one row's columns changed."""
    lines = table().splitlines()
    for i, line in enumerate(lines):
        if line.startswith(f"| {name} |"):
            row = dict(zip(COLUMNS, _cells(line), strict=True)) | columns
            lines[i] = "| " + " | ".join(row[c] for c in COLUMNS) + " |"
    return "\n".join(lines)


def test_complete_live_evidence_is_accepted() -> None:
    assert check_evidence(table()) == []


def test_a_replay_row_is_rejected() -> None:
    errors = check_evidence(one_row("agent_eval_scenarios", mode="replay"))
    assert errors == ["agent_eval_scenarios: mode is not live"]


@pytest.mark.parametrize(
    ("name", "column", "value"),
    [
        ("smoke", "mode", "fixture"),
        ("smoke", "timestamp_utc", "2026-12-24 10:15"),
        ("smoke", "timestamp_utc", "2026-12-24T10:15:00+05:30"),
        ("smoke", "timestamp_utc", "2026-13-40T10:15:00Z"),
        ("smoke", "sha", "a" * 7),
        ("smoke", "sha", "g" * 40),
        ("smoke", "sha", "b" * 40),
        ("smoke", "url", "http://localhost:3000"),
        ("smoke", "url", URL + "/"),
        ("smoke", "command", "pending"),
        ("smoke", "value", "fail"),
        ("public_healthz", "value", "pending"),
        ("deploy_sha", "value", "b" * 40),
        ("judge_faithfulness", "value", ""),
        ("judge_faithfulness", "value", "not judged"),
        ("judge_faithfulness", "value", "5.5"),
        ("judge_faithfulness", "value", "3.9"),
        ("ungrounded_delivered", "value", "1"),
        ("injection_resistance", "value", "0.9"),
        ("agent_eval_scenarios", "value", "9/10"),
        ("llm_spend_usd", "value", ""),
        ("llm_spend_usd", "value", "0"),
        ("llm_spend_usd", "value", "2.51"),
        ("spend_ceiling_usd", "value", "not measured"),
        ("first_token_p95", "value", "not measured"),
        ("first_token_p95", "value", "3100 ms"),
        (
            "sse_first_token",
            "value",
            "first_token_ms=900 terminal_ms=2000 tool_status_ms=none content_encoding=gzip",
        ),
        ("cache_read_tokens", "value", "cold_creation=3100 cold_read=0 warm_read=0"),
        ("provider_models", "value", "provider=openrouter agent=claude-sonnet-5-5 small=x/y"),
        ("memory_journey", "value", "pass missed"),
    ],
)
def test_bad_evidence_is_rejected(name: str, column: str, value: str) -> None:
    assert check_evidence(one_row(name, **{column: value})) != []


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("first_token_p95", "3100 ms missed"),
        (
            "sse_first_token",
            "first_token_ms=4000 terminal_ms=9000 tool_status_ms=900 content_encoding=none missed",
        ),
        ("cache_read_tokens", "cold_creation=0 cold_read=0 warm_read=0 missed"),
        ("judge_faithfulness", "3.9 missed"),
    ],
)
def test_a_missed_target_is_recorded_not_rejected(name: str, value: str) -> None:
    assert check_evidence(one_row(name, value=value)) == []


def test_missing_duplicated_unknown_and_stray_rows_are_rejected() -> None:
    without = {k: v for k, v in GOOD.items() if k != "memory_journey"}
    assert check_evidence(table(without)) == ["memory_journey: missing row"]
    smoke_line = next(line for line in table().splitlines() if line.startswith("| smoke |"))
    assert "smoke: duplicated row" in check_evidence(table() + smoke_line + "\n")
    assert "smoke: a row outside the evidence table" in check_evidence(
        table() + "\nMore:\n\n" + smoke_line + "\n"
    )
    assert "extra: unknown row" in check_evidence(table(GOOD | {"extra": "pass"}))
    assert check_evidence(table() + table())
    assert check_evidence("no table here")


def test_template_lists_every_row_and_a_pending_one_is_not_evidence() -> None:
    text = DOC.read_text(encoding="utf-8")
    rows, errors = evidence_rows(text)
    assert errors == []
    assert set(rows) == set(VALUES)
    if any("pending" in row.values() for row in rows.values()):
        assert check_evidence(text) != []


@pytest.mark.skipif(
    os.environ.get("MVP_EVIDENCE_REQUIRED") != "1",
    reason="set MVP_EVIDENCE_REQUIRED=1 after the live run",
)
def test_recorded_launch_evidence_is_live_and_complete() -> None:
    assert check_evidence(DOC.read_text(encoding="utf-8")) == []
