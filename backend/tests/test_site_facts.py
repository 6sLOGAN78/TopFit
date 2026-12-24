"""/about and /privacy may only say what the code does.

Both pages render ``web/src/content/site-facts.json``. When one of these tests fails, a retention
period, a table, a model call or a ranking value has changed: check the text of both pages and
``docs/privacy-evidence.md``, then update the facts.
"""

import ast
import json
import re
from pathlib import Path
from typing import Any

import pytest

from ranker.config_loader import load_config
from ranker.ingest.sources import SourcesConfig
from ranker.search import ratelimit
from ranker.search.config import ranking_config
from ranker.services import log_budget, sessions
from ranker.services.erasure import OWNED_TABLES
from ranker.settings import Settings
from ranker.worker import scheduler

ROOT = Path(__file__).resolve().parents[2]
RANKER = ROOT / "backend" / "ranker"
FACTS: dict[str, Any] = json.loads((ROOT / "web/src/content/site-facts.json").read_text())
RETENTION = FACTS["retention"]
DAY = 86_400

# Public job data and ingest records. A new table must be put here or disclosed.
PUBLIC_TABLES = {
    "companies",
    "ingest_runs",
    "jobs",
    "search_generation",
    "source_boards",
}
# Calls about public job text. They must never carry a user.
JOB_PURPOSES = {"hn_extract", "job_enrich"}


def test_every_user_table_is_disclosed_once() -> None:
    disclosed = [table for group in FACTS["storedData"] for table in group["tables"]]
    assert len(disclosed) == len(set(disclosed))
    assert set(disclosed) == OWNED_TABLES


def test_no_table_is_left_out() -> None:
    created: set[str] = set()
    for path in (ROOT / "backend/migrations/versions").glob("*.py"):
        sql = path.read_text()
        created |= set(re.findall(r"CREATE (?:UNLOGGED )?TABLE (?:IF NOT EXISTS )?(\w+)", sql))
    assert created >= OWNED_TABLES
    assert created == OWNED_TABLES | set(FACTS["unownedTables"]) | PUBLIC_TABLES


def test_retention_equals_the_code() -> None:
    assert RETENTION["sessionDays"] * DAY == sessions.MAX_AGE
    assert RETENTION["searchCookieDays"] * DAY == ratelimit.COOKIE_MAX_AGE
    assert RETENTION["searchLogDays"] == scheduler.SEARCH_LOG_RETENTION_DAYS
    assert RETENTION["searchLogMinDays"] == log_budget.MIN_AGE_DAYS
    assert RETENTION["openedJobDays"] == scheduler.SEARCH_LOG_RETENTION_DAYS
    assert RETENTION["finishedTaskDays"] == scheduler.TASK_RETENTION_DAYS
    assert RETENTION["counterDays"] == scheduler.COUNTER_RETENTION_DAYS


def test_service_counters_are_kept_as_long_as_the_page_says() -> None:
    compose = (ROOT / "deploy/compose.prod.yaml").read_text()
    assert f"--storage.tsdb.retention.time={RETENTION['metricsDays']}d\n" in compose


def test_server_log_limit_equals_the_docker_setting() -> None:
    script = (ROOT / "deploy/bootstrap.sh").read_text()
    found = re.search(r'"max-size":"(\d+)m","max-file":"(\d+)"', script)
    assert found
    assert int(found[1]) * int(found[2]) == RETENTION["serverLogMegabytes"]


@pytest.mark.parametrize(
    ("path", "days"),
    [
        ("deploy/backup.sh", r"^readonly RETENTION_DAYS=(\d+)$"),
        ("deploy/backup-repo/retention.yml", r'^\s+RETENTION_DAYS: "(\d+)"$'),
    ],
)
def test_backup_retention_and_its_exception(path: str, days: str) -> None:
    script = (ROOT / path).read_text()
    found = re.search(days, script, re.M)
    assert found
    # Pruning runs once a day, so a backup can be a day older than the limit.
    assert int(found[1]) + 1 == RETENTION["backupDays"]
    keeps_newest = "select(.id != $newest.id and at < now - $days * 86400)" in script
    assert keeps_newest is RETENTION["backupKeepsNewest"] is True


def test_ranking_equals_the_config() -> None:
    cfg = ranking_config()
    facts = FACTS["ranking"]
    assert facts["weights"] == pytest.approx(cfg.weights.normalized())
    assert facts["candidatesPerSearch"] == cfg.retrieval.lexical_k == cfg.retrieval.vector_k
    assert facts["rrfK"] == cfg.retrieval.rrf_k
    assert facts["pagePool"] == cfg.retrieval.fused_k
    assert facts["companyCap"] == cfg.diversity.max_per_company_top10
    assert facts["mmrLambda"] == cfg.diversity.mmr_lambda
    assert facts["useFeedbackVector"] is cfg.use_feedback_vector
    assert facts["aiRerank"] is cfg.rerank.enabled


def test_sources_and_closing_rules_equal_the_config() -> None:
    sources = load_config("sources.yaml", SourcesConfig).root
    enabled = {name: cfg.model_dump() for name, cfg in sources.items() if cfg.enabled}
    assert {source["key"] for source in FACTS["sources"]} == set(enabled)

    # Refusals happen on the server, so this list is kept by hand (docs/privacy-evidence.md).
    assert set(FACTS["blockedSources"]) <= set(enabled)

    closing = FACTS["closing"]
    recent = set(closing["recentOnlySources"])
    ttl = {name for name, cfg in enabled.items() if cfg["expiry_policy"] == "ttl"}
    assert ttl == recent | {"hn"}
    for name in recent:
        assert enabled[name]["ttl_days"] == closing["recentOnlyDays"]
        assert enabled[name]["unseen_days"] == closing["recentOnlyUnseenDays"]
    assert enabled["hn"]["ttl_days"] == closing["hackerNewsDays"]
    for name in set(enabled) - ttl:
        assert enabled[name]["absence_missed_runs"] == closing["missedChecks"]
    for name in set(enabled) - {"hn"}:
        assert len(enabled[name]["schedule"]) == FACTS["sourceChecksPerDay"]


def _purpose(node: ast.expr, tree: ast.Module) -> str:
    """The value of ``purpose=``: a literal, or a constant of the same module."""
    if isinstance(node, ast.Name):
        for item in tree.body:
            if isinstance(item, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == node.id for t in item.targets
            ):
                node = item.value
                break
    assert isinstance(node, ast.Constant) and isinstance(node.value, str), (
        "purpose must be a constant, so that this test can read it"
    )
    return node.value


def _calls() -> list[tuple[str, bool, bool]]:
    """(purpose, has a user, asks for no collection) of every model call the site makes."""
    out: list[tuple[str, bool, bool]] = []
    for path in sorted(RANKER.rglob("*.py")):
        # Offline tools: they use made-up people and public jobs, and never run in production.
        if path.relative_to(RANKER).parts[0] in {"evals", "spike"}:
            continue
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in {"structured", "run_tools"}
            ):
                continue
            args = {k.arg: k.value for k in node.keywords}
            user = args.get("user_id")
            has_user = user is not None and not (
                isinstance(user, ast.Constant) and user.value is None
            )
            private = args.get("private")
            # run_tools always asks the provider not to collect.
            # Search words: true for our own model, not for Jev, which the page says.
            no_collection = node.func.attr == "run_tools" or (
                private is not None and ast.unparse(private) in {"True", "provider == 'haiku'"}
            )
            out.append((_purpose(args["purpose"], tree), has_user, no_collection))
    return out


def test_every_model_call_about_a_user_is_disclosed() -> None:
    calls = _calls()
    listed = {p["purpose"]: p for p in FACTS["ai"]["userPurposes"]}
    assert {purpose for purpose, user, _ in calls if user} == set(listed)
    assert {purpose for purpose, user, _ in calls if not user} == JOB_PURPOSES
    for purpose, user, no_collection in calls:
        if user:
            assert listed[purpose]["noCollection"] is no_collection, purpose
            assert listed[purpose]["sends"] and listed[purpose]["when"]
    active = {name for name, p in listed.items() if p["active"]}
    rerank = {"guest_rerank"} if ranking_config().rerank.enabled else set[str]()
    assert active == (set(listed) - {"guest_rerank"}) | rerank


def test_openrouter_is_asked_not_to_collect_private_text() -> None:
    source = (RANKER / "llm/providers/openrouter.py").read_text()
    assert source.count('{"data_collection": "deny"}') == 2  # chat, and calls marked private


def test_the_named_provider_and_models_exist() -> None:
    """Which provider production uses is not in the repository (docs/privacy-evidence.md)."""
    providers = Settings.model_fields["llm_provider"].annotation
    assert FACTS["ai"]["provider"].lower() in str(providers)
    chat = Settings.model_fields["openrouter_agent_model"].default
    assert chat == "anthropic/" + FACTS["ai"]["chatModel"].lower().replace(" ", "-")


def test_features_that_are_not_on_yet_have_a_flag() -> None:
    assert set(FACTS["features"]) == {"backups", "hackerNews"}
    assert all(type(value) is bool for value in FACTS["features"].values())
