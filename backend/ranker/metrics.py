"""Prometheus metrics (OPS-06, D-14).

Counters live in memory, in the process that does the work. They are not read from tables:
``llm_calls`` rows go when a user erases their data, and Prometheus would take the drop as a
restart. Labels hold only route templates and fixed names, never a path, user, query or error text.
"""

import asyncio
import os
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from decimal import Decimal
from functools import wraps

import structlog
from prometheus_client import (
    REGISTRY,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
)
from prometheus_client.core import GaugeMetricFamily
from prometheus_client.multiprocess import MultiProcessCollector
from prometheus_client.registry import Collector
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

log = structlog.get_logger("ranker.metrics")

# 0.3 and 3 are the search targets (without and with the LLM), 30 is the LLM timeout.
_SECONDS = (0.01, 0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 1, 2, 3, 5, 10, 30)
_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})
_API_PREFIX = "/api"
DB_TIMEOUT_S = 3
DB_CACHE_S = 30

_http_requests = Counter("http_requests", "HTTP requests", ["method", "route", "status"])
_http_seconds = Histogram(
    "http_request_duration_seconds", "HTTP request time", ["method", "route"], buckets=_SECONDS
)
_searches = Counter("topfit_searches", "Searches ranked", ["surface", "degraded"])
_search_seconds = Histogram(
    "topfit_search_duration_seconds", "Search time", ["surface"], buckets=_SECONDS
)
_llm_calls = Counter("topfit_llm_calls", "LLM calls", ["purpose", "model", "outcome"])
_llm_tokens = Counter("topfit_llm_tokens", "LLM tokens", ["purpose", "model", "kind"])
_llm_cost = Counter("topfit_llm_cost_usd", "LLM cost in USD", ["purpose", "model"])
_llm_seconds = Histogram(
    "topfit_llm_duration_seconds", "LLM call time", ["purpose", "model"], buckets=_SECONDS
)
_ingest_runs = Counter("topfit_ingest_runs", "Finished ingest runs", ["source", "status"])
_ingest_jobs = Counter("topfit_ingest_jobs", "Jobs handled by ingest", ["source", "result"])


def _never_raise[**P](fn: Callable[P, None]) -> Callable[P, None]:
    """A metrics error must not fail a request, an LLM call or an import."""

    @wraps(fn)
    def safe(*args: P.args, **kwargs: P.kwargs) -> None:
        try:
            fn(*args, **kwargs)
        except Exception as exc:
            log.warning("metric_failed", metric=fn.__name__, error_type=type(exc).__name__)

    return safe


def route_label(path: str, template: str | None) -> str:
    """The full route template. A nested router's template leaves out the ``/api`` it is under."""
    if template is None:
        return "unmatched"
    if path.startswith(f"{_API_PREFIX}/") and not template.startswith(f"{_API_PREFIX}/"):
        return _API_PREFIX + template
    return template


@_never_raise
def count_request(
    *, method: str, path: str, template: str | None, status: int, seconds: float
) -> None:
    method = method if method in _METHODS else "OTHER"
    route = route_label(path, template)
    _http_requests.labels(method, route, str(status)).inc()
    _http_seconds.labels(method, route).observe(seconds)


@_never_raise
def count_search(*, surface: str, degraded: bool, seconds: float) -> None:
    _searches.labels(surface, str(degraded).lower()).inc()
    _search_seconds.labels(surface).observe(seconds)


@_never_raise
def count_llm_call(
    *,
    purpose: str,
    model: str,
    outcome: str,
    cost: Decimal = Decimal(0),
    latency_ms: int | None = None,
    tokens: Mapping[str, int | None] | None = None,
) -> None:
    """``model`` is the configured name. The one a router reports back is free text."""
    _llm_calls.labels(purpose, model, outcome).inc()
    if cost:
        _llm_cost.labels(purpose, model).inc(float(cost))
    if latency_ms is not None:
        _llm_seconds.labels(purpose, model).observe(latency_ms / 1000)
    for kind, n in (tokens or {}).items():
        if n:
            _llm_tokens.labels(purpose, model, kind).inc(n)


@_never_raise
def count_ingest_run(*, source: str, status: str, results: Mapping[str, int]) -> None:
    _ingest_runs.labels(source, status).inc()
    for result, n in results.items():
        _ingest_jobs.labels(source, result).inc(n)


def start_ingest_counters(sources: Iterable[str]) -> None:
    """Show each source at 0 before its first run. Prometheus cannot see a counter that appears
    at 1 as a change, and imports run only twice a day."""
    for source in sources:
        for status in ("succeeded", "partial", "failed"):
            _ingest_runs.labels(source, status)
        for result in ("inserted", "updated", "expired"):
            _ingest_jobs.labels(source, result)


def render() -> bytes:
    """This process's metrics, or every process's when PROMETHEUS_MULTIPROC_DIR is set."""
    if not os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        return generate_latest(REGISTRY)
    registry = CollectorRegistry()
    MultiProcessCollector(registry)
    return generate_latest(registry)


JOBS_SQL = text("SELECT source, status, count(*) FROM jobs GROUP BY 1, 2 ORDER BY 1, 2")
_LAST_SUCCESS_SQL = text(
    "SELECT source, extract(epoch FROM max(finished_at)) FROM ingest_runs "
    "WHERE status = 'succeeded' AND finished_at IS NOT NULL GROUP BY source"
)
_TASKS_SQL = text("SELECT status, count(*) FROM tasks GROUP BY status")


class _Families(Collector):
    def __init__(self, families: list[GaugeMetricFamily]) -> None:
        self._families = families

    def collect(self) -> Iterator[GaugeMetricFamily]:
        return iter(self._families)


async def _family(
    conn: AsyncConnection, sql: object, name: str, doc: str, labels: list[str]
) -> GaugeMetricFamily:
    """One gauge per row: the label columns first, the value last."""
    family = GaugeMetricFamily(name, doc, labels=labels)
    for row in await conn.execute(sql):  # pyright: ignore[reportArgumentType, reportCallIssue, reportUnknownVariableType]
        *names, value = row  # pyright: ignore[reportUnknownVariableType]
        family.add_metric([str(n) for n in names], float(value))  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
    return family


class DbGauges:
    """Job index and budget gauges read from Postgres, kept for ``DB_CACHE_S``."""

    def __init__(self, engine: AsyncEngine, month_limit_usd: float) -> None:
        self._engine = engine
        self._limit = month_limit_usd
        self._cached: bytes = b""
        self._until = 0.0

    async def _read(self) -> list[GaugeMetricFamily]:
        from ranker.llm.client import month_spend  # client counts calls through this module

        async with asyncio.timeout(DB_TIMEOUT_S):
            async with self._engine.connect() as conn:
                families = [
                    await _family(
                        conn, JOBS_SQL, "topfit_jobs", "Stored jobs", ["source", "status"]
                    ),
                    await _family(
                        conn,
                        _LAST_SUCCESS_SQL,
                        "topfit_ingest_last_success_timestamp_seconds",
                        "When each source last finished without errors",
                        ["source"],
                    ),
                    await _family(conn, _TASKS_SQL, "topfit_tasks", "Queued work", ["status"]),
                ]
            spent = await month_spend(self._engine)
        return [
            *families,
            GaugeMetricFamily(
                "topfit_llm_month_spend_usd", "LLM spend this UTC month", value=float(spent)
            ),
            GaugeMetricFamily(
                "topfit_llm_month_limit_usd", "Monthly LLM spend limit", value=self._limit
            ),
        ]

    async def render(self) -> bytes:
        if time.monotonic() < self._until:
            return self._cached
        families: list[GaugeMetricFamily] = []
        up = 1
        try:
            families = await self._read()
        except Exception as exc:  # the in-memory metrics are still worth serving
            log.warning("db_gauges_failed", error_type=type(exc).__name__)
            up = 0
        families.append(
            GaugeMetricFamily("topfit_db_gauges_up", "1 if the database gauges were read", value=up)
        )
        registry = CollectorRegistry()
        registry.register(_Families(families))
        self._cached = generate_latest(registry)
        self._until = time.monotonic() + DB_CACHE_S
        return self._cached
