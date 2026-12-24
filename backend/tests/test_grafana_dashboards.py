"""Dashboards and alerts use only metrics that exist, and show everything OPS-11 asks for."""

import inspect
import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from prometheus_client import REGISTRY

from ranker import metrics

MONITORING = Path(__file__).parents[2] / "deploy" / "monitoring"
DASHBOARDS = sorted((MONITORING / "grafana" / "dashboards").glob("*.json"))
# From node-exporter and Prometheus itself.
OTHERS = {
    "ALERTS",
    "up",
    "node_cpu_seconds_total",
    "node_filesystem_avail_bytes",
    "node_filesystem_size_bytes",
    "node_memory_MemAvailable_bytes",
    "node_memory_MemTotal_bytes",
}
WORDS = set(
    "sum by avg rate increase histogram_quantile label_replace vector time unless on and or".split()
)


def known() -> set[str]:
    memory = (MONITORING.parent / "container-memory.sh").read_text()
    names = OTHERS | set(re.findall(r"# TYPE (\w+)", memory))
    names |= set(re.findall(r'"(topfit_\w+)"', inspect.getsource(metrics.DbGauges)))
    for family in REGISTRY.collect():
        suffixes = {"counter": ["_total"], "histogram": ["_bucket", "_sum", "_count"]}
        names |= {family.name + s for s in suffixes.get(family.type, [""])}
    return names


def used(query: str) -> set[str]:
    query = re.sub(r'"[^"]*"', "", query)
    query = re.sub(r"\{[^}]*\}|\[[^\]]*\]|by \([^)]*\)", " ", query)
    return set(re.findall(r"[a-zA-Z_]\w*", query)) - WORDS - {"e6"}


def panels() -> list[dict[str, Any]]:
    return [p for file in DASHBOARDS for p in json.loads(file.read_text())["panels"]]


def alerts() -> list[dict[str, Any]]:
    groups = yaml.safe_load((MONITORING / "alerts.yml").read_text())["groups"]
    return [rule for group in groups for rule in group["rules"]]


def test_every_query_uses_a_metric_that_exists() -> None:
    queries = [t["expr"] for p in panels() for t in p["targets"]] + [r["expr"] for r in alerts()]
    assert len(queries) > 25
    names = known()
    for query in queries:
        found = used(query)
        assert found and found <= names, (query, found - names)


def test_a_renamed_metric_is_noticed() -> None:
    assert used('sum(rate(topfit_gone_total{a="b"}[5m]))') == {"topfit_gone_total"}
    assert "topfit_gone_total" not in known()
    assert "topfit_searches" not in known()  # the exported name ends in _total


@pytest.mark.parametrize(
    "needed",
    [
        "rate(http_requests_total",
        "0.5, sum by (le) (rate(http_request_duration_seconds",
        "0.95, sum by (le) (rate(http_request_duration_seconds",
        "0.99, sum by (le) (rate(http_request_duration_seconds",
        'http_requests_total{status=~"5.."',
        "topfit_search_duration_seconds",
        "topfit_llm_calls_total",
        "topfit_llm_tokens_total",
        "topfit_llm_cost_usd_total",
        'topfit_searches_total{degraded="true"}',
        "topfit_ingest_runs_total",
        "topfit_jobs{",
        "node_memory_MemAvailable_bytes",
        "container_memory_bytes",
    ],
)
def test_ops_11_items_have_a_panel(needed: str) -> None:
    assert any(needed in t["expr"] for p in panels() for t in p["targets"])


def test_panels_have_a_title_a_unit_and_the_provisioned_source() -> None:
    source = yaml.safe_load((MONITORING / "grafana" / "datasources" / "prometheus.yml").read_text())
    uid = source["datasources"][0]["uid"]
    for panel in panels():
        assert panel["title"] and panel["fieldConfig"]["defaults"]["unit"]
        assert {t["datasource"]["uid"] for t in panel["targets"]} == {uid}
    assert all(json.loads(f.read_text())["editable"] is False for f in DASHBOARDS)


def test_every_alert_says_what_is_wrong_and_has_instructions() -> None:
    guide = (MONITORING.parents[1] / "docs" / "operations" / "monitoring.md").read_text()
    for rule in alerts():
        assert rule["annotations"]["summary"]
        assert f"`{rule['alert']}`" in guide
