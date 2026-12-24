"""Hacker News "Ask HN: Who is hiring?" adapter (ING-03).

Each top-level comment goes through :func:`extract_comment` once and gives one job per role.
Attribution (ADR 0001): a job's ``url`` is always the comment's HN permalink, built here from
the comment id. It is never taken from the comment or the model.

``HN_ENABLED`` is the real switch, because reading new comments costs LLM money.
"""

import asyncio
import hashlib
import re
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal, cast

import httpx
import structlog
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.config_loader import load_config
from ranker.ingest.hn_extract import (
    CHARS_PER_TOKEN,
    ExtractStats,
    HNExtraction,
    HNRole,
    comment_text,
    estimate_cost,
    extract_comment,
    headline_says_remote,
    load_cached,
    storable,
)
from ranker.ingest.http import SourceHTTPError, build_client, get_json
from ranker.ingest.normalize.location import normalize_location
from ranker.ingest.sources import apiutil
from ranker.ingest.sources.base import (
    AdapterContext,
    BaseSourceConfig,
    FetchResult,
    RawJob,
    SourceAdapter,
    SourcesConfig,
    register,
)
from ranker.llm.client import build_gateway, month_spend
from ranker.llm.cost import cost_usd
from ranker.llm.errors import LLMError, LLMUnavailable, UnknownModelPrice
from ranker.settings import Settings

log = structlog.get_logger("ranker.ingest.hn")

PERMALINK = "https://news.ycombinator.com/item?id="
CONCURRENCY = 4
ROLES_PER_COMMENT = 1.3  # estimate only, not measured yet
ABROAD = "ZZ"  # ISO 3166 user-assigned code; only ever leads to a scope skip, never stored
_TITLE = re.compile(r"\s*Ask HN: Who is hiring\?", re.I)  # not "Who wants to be hired?"


class HNConfig(BaseSourceConfig):
    api_url: str = "https://hn.algolia.com/api/v1"
    ttl_days: int = 45
    max_comments_per_run: int = 400


@dataclass(frozen=True)
class Thread:
    id: str
    created_at: datetime


@dataclass(frozen=True)
class Comment:
    id: str
    html: str
    created_at: datetime
    thread: Thread


async def list_threads(
    client: httpx.AsyncClient,
    cfg: HNConfig,
    now: datetime,
    on_attempt: Callable[[], None] | None = None,
) -> list[Thread]:
    """Hiring threads whose jobs have not all expired yet."""
    payload = await get_json(
        client,
        f"{cfg.api_url}/search_by_date",
        params={"tags": "story,author_whoishiring", "hitsPerPage": 10},
        sleep=lambda sec: apiutil.sleep(sec),
        on_attempt=on_attempt,
    )
    hits = cast(dict[str, Any], payload).get("hits") if isinstance(payload, dict) else None
    threads: list[Thread] = []
    for hit in cast(list[Any], hits) if isinstance(hits, list) else []:
        if not isinstance(hit, dict):
            continue
        fields = cast(dict[str, Any], hit)
        thread_id, title = str(fields.get("objectID")), apiutil.s(fields.get("title")) or ""
        created = apiutil.parse_iso(fields.get("created_at"))
        if not (thread_id.isascii() and thread_id.isdigit()) or created is None:
            continue
        if _TITLE.match(title) and created > now - timedelta(days=cfg.ttl_days):
            threads.append(Thread(thread_id, created))
    return threads


async def fetch_comments(
    client: httpx.AsyncClient,
    cfg: HNConfig,
    thread: Thread,
    on_attempt: Callable[[], None] | None = None,
) -> list[Comment]:
    """Top-level comments that still have text; deleted ones have none, replies are ignored."""
    payload = await get_json(
        client,
        f"{cfg.api_url}/items/{thread.id}",
        sleep=lambda sec: apiutil.sleep(sec),
        on_attempt=on_attempt,
    )
    children = cast(dict[str, Any], payload).get("children") if isinstance(payload, dict) else None
    if not isinstance(children, list):
        raise SourceHTTPError(None, "InvalidPayload")
    comments: list[Comment] = []
    for child in cast(list[Any], children):
        if not isinstance(child, dict):
            continue
        fields = cast(dict[str, Any], child)
        comment_id, html = fields.get("id"), fields.get("text")
        if type(comment_id) is not int or not isinstance(html, str) or not html.strip():
            continue
        created = apiutil.parse_iso(fields.get("created_at")) or thread.created_at
        comments.append(Comment(str(comment_id), storable(html), created, thread))
    return comments


def _workplace(role: HNRole, html: str) -> str | None:
    """None lets the shared rules search the whole comment, where "remote" may belong to another
    role. So a role that states nothing is on-site unless the first line mentions remote work."""
    if role.work_mode != "unknown":
        return role.work_mode
    return None if headline_says_remote(html) else "onsite"


def _country_hint(role: HNRole, html: str) -> str | None:
    """ADR 0002 keeps an on-site job whose country is unknown, which suits Indian feeds. This
    thread is worldwide and mostly names foreign cities alone ("San Francisco"), so a named
    place the rules cannot put in India counts as abroad, unless the role may be remote. A role
    without a place takes it from the comment, which usually names the office in its first line.
    """
    if _workplace(role, html) in (None, "remote"):
        return None
    if role.location is None:
        place = normalize_location(comment_text(html), workplace_hint="onsite")
        return None if place.country_code == "IN" else ABROAD
    known = normalize_location(role.location, workplace_hint="onsite").country_code
    return None if known else ABROAD


def _to_raw(comment: Comment, company: str, role: HNRole, ttl_days: int) -> RawJob:
    digest = hashlib.sha1(
        f"{role.title}|{role.location or ''}".encode(), usedforsecurity=False
    ).hexdigest()
    remote = role.work_mode == "remote"
    return RawJob(
        source="hn",
        source_job_id=f"{comment.id}-{digest[:8]}",
        source_scope=comment.thread.id,
        url=cast(Any, f"{PERMALINK}{comment.id}"),
        title=role.title,
        company_name=company,
        description_raw=comment.html,
        description_is_html=True,
        location_text=role.location,
        country_hint=_country_hint(role, comment.html),
        workplace_hint=_workplace(role, comment.html),
        # "Remote | USA" often comes back as a location; it still limits who may apply.
        region_hint=role.remote_region or (role.location if remote else None),
        region_hint_only=True,  # the comment also names the regions of other roles
        posted_at=comment.created_at,
        expires_at=comment.thread.created_at + timedelta(days=ttl_days),
        salary_text=role.salary_text,
        employment_type_hint=None if role.employment_type == "unknown" else role.employment_type,
    )


async def estimate(engine: AsyncEngine, settings: Settings, now: datetime) -> dict[str, object]:
    """What a run would cost right now. Reads HN and the cache; no LLM call and no write."""
    from ranker.ingest import enrich  # it imports the task queue, which adapters do not need

    section = load_config("sources.yaml", SourcesConfig).root.get("hn") or BaseSourceConfig()
    cfg = HNConfig.model_validate(section.model_dump())
    async with build_client() as client:
        threads = await list_threads(client, cfg, now)
        comments = [c for t in threads for c in await fetch_comments(client, cfg, t)]
    cached = await load_cached(engine, [(c.id, c.html) for c in comments])
    texts = [comment_text(c.html) for c in comments if c.id not in cached]
    model = build_gateway(engine, settings).model_for_provider(None, "fast")
    out: dict[str, object] = {
        "threads": [t.id for t in threads],
        "total_comments": len(comments),
        "cached": len(cached),
        "per_run": cfg.max_comments_per_run,
        "extract": estimate_cost(texts, model),
        "spent_usd": await month_spend(engine),
        "budget_usd": settings.llm_monthly_budget_usd,
    }
    # Every stored job with an unknown field costs one small enrichment call later.
    jobs = round(len(texts) * ROLES_PER_COMMENT)
    limit = enrich.HEAD_CHARS + enrich.TAIL_CHARS
    chars = sum(min(len(t), limit) + len(enrich.SYSTEM_PROMPT) + 600 for t in texts)
    tokens = round(chars * ROLES_PER_COMMENT) // CHARS_PER_TOKEN
    try:
        out["enrich_usd"] = cost_usd(model, input_tokens=tokens, output_tokens=jobs * 100)
        out["enrich_calls"] = jobs
    except UnknownModelPrice:
        out["enrich_usd"] = None
    return out


class HNAdapter:
    name = "hn"
    expiry_policy: Literal["absence", "ttl"] = "ttl"

    def __init__(self, ctx: AdapterContext) -> None:
        self._ctx = ctx
        self._cfg = HNConfig.model_validate(ctx.config.model_dump())
        self._gateway = build_gateway(ctx.engine, ctx.settings)
        self._result = FetchResult()

    def configured(self) -> bool:
        return self._ctx.settings.hn_enabled and self._gateway.available()

    def _count_attempt(self) -> None:
        self._result.calls_used += 1

    async def _read_threads(self) -> list[Comment]:
        """Comments of every thread in the window. A thread that fails is a failed scope."""
        failed = self._result.failed_scopes
        comments: list[Comment] = []
        async with build_client() as client:
            try:
                threads = await list_threads(client, self._cfg, self._ctx.now, self._count_attempt)
            except SourceHTTPError as exc:
                failed["threads"] = str(exc)
                return []
            if not threads:  # there is a new one every month, so the search is broken
                failed["threads"] = "NoRecentThread"
            for thread in threads:
                try:
                    comments += await fetch_comments(client, self._cfg, thread, self._count_attempt)
                    self._result.complete_scopes.add(thread.id)
                except SourceHTTPError as exc:
                    failed[thread.id] = str(exc)
        return comments

    def _jobs(self, comment: Comment, extraction: HNExtraction) -> Iterator[RawJob]:
        if extraction.company is None:
            return
        for role in extraction.roles:
            try:
                job = _to_raw(comment, extraction.company, role, self._cfg.ttl_days)
            except ValidationError:
                self._result.invalid_items += 1
                continue
            counts = self._result.scope_counts
            counts[comment.thread.id] = counts.get(comment.thread.id, 0) + 1
            yield job

    def _unfinished(self, comments: Sequence[Comment], reason: str) -> None:
        for thread_id in {c.thread.id for c in comments}:
            self._result.failed_scopes[thread_id] = reason
            self._result.complete_scopes.discard(thread_id)

    async def fetch(self) -> AsyncIterator[RawJob]:
        self._result = FetchResult()
        notes = self._result.extra_notes
        stats = ExtractStats()
        comments = await self._read_threads()
        for scope, reason in self._result.failed_scopes.items():
            log.warning("source_fetch_failed", source=self.name, scope=scope, error=reason)

        # Known comments first, so a budget stop never hides their jobs from this run.
        cached = await load_cached(self._ctx.engine, [(c.id, c.html) for c in comments])
        for comment in comments:
            if comment.id in cached:
                for job in self._jobs(comment, cached[comment.id]):
                    yield job
        new = [c for c in comments if c.id not in cached]
        batch = new[: self._cfg.max_comments_per_run]
        notes.update(comments=len(comments), from_cache=len(cached), deferred=len(new) - len(batch))
        for start in range(0, len(batch), CONCURRENCY):
            chunk = batch[start : start + CONCURRENCY]
            results = await asyncio.gather(
                *(
                    extract_comment(self._ctx.engine, self._gateway, c.id, c.html, stats)
                    for c in chunk
                ),
                return_exceptions=True,
            )
            errors: list[LLMError] = []
            for comment, result in zip(chunk, results, strict=True):
                if isinstance(result, LLMError):
                    errors.append(result)
                    self._unfinished([comment], type(result).__name__)
                elif isinstance(result, BaseException):
                    raise result
                else:
                    for job in self._jobs(comment, result):
                        yield job
            # One comment that times out must not block the rest every day, so an outage is a
            # whole round without a result. Any other error (no budget) stops at once.
            outage = len(errors) == len(chunk)
            if errors and (outage or any(not isinstance(e, LLMUnavailable) for e in errors)):
                self._unfinished(batch[start:], type(errors[-1]).__name__)
                notes["stopped"] = type(errors[-1]).__name__
                log.warning("hn_extraction_stopped", error_type=type(errors[-1]).__name__)
                break
        notes.update(
            extracted=stats.extracted,
            dropped_roles=stats.dropped_roles,
            invalid_outputs=stats.invalid_outputs,
        )

    def result(self) -> FetchResult:
        return self._result


def _factory(ctx: AdapterContext) -> SourceAdapter:
    return HNAdapter(ctx)


register("hn", _factory)
