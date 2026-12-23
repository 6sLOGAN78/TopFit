"""One job in full: the agent's ``get_job_details`` record and the job page (UI-10)."""

import re
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from ranker.embeddings.embedder import Embedder
from ranker.search.config import RankingConfig, pipeline_version, ranking_config
from ranker.search.models import JobResult, SearchFilters
from ranker.search.service import PROMPT_VERSION, job_cards, source_display_name
from ranker.search.sql import PERSONAL_HYDRATE_SQL, SELF_DESCRIBED_EARLY_SQL
from ranker.services.recommendations import Context, load_context, personalize
from ranker.settings import Settings

# Scaled against the other jobs in a result list, so they say nothing about one job alone.
_POOL_RELATIVE: tuple[str, ...] = ("sem", "lex", "feedback")

_LINE_BREAKS = re.compile(r"\r\n?|[\u2028\u2029]")
# Control characters except newline and tab, and the marks that reorder text on screen.
# Joiners stay, because Indic scripts and emoji need them.
_UNSAFE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")


class JobSource(BaseModel):
    job_id: int
    source: str
    source_display_name: str
    url: str


class MatchFeature(BaseModel):
    name: str
    contribution: float
    # The feature's weight. Unknown when the ranking used an older configuration.
    maximum: float | None


class MatchBreakdown(BaseModel):
    basis: Literal["search", "profile"]
    fit_label: Literal["Strong fit", "Good fit", "Stretch"] | None = None
    reasons: list[str] = []
    missing_skills: list[str] = []
    concerns: list[str] = []
    features: list[MatchFeature]
    omitted: list[str] = []


class JobDetail(BaseModel):
    job: JobResult
    description: str
    description_truncated: bool
    status: Literal["open", "closed"]
    canonical_id: int
    sources: list[JobSource]
    match: MatchBreakdown | None


async def get_active_job(conn: AsyncConnection, job_id: int) -> JobResult | None:
    """The job's record, or None when it is unknown or no longer open."""
    cards, closed = await job_cards(conn, [job_id])
    return cards[0] if cards and job_id not in closed else None


def _plain(value: str) -> str:
    return _UNSAFE.sub("", _LINE_BREAKS.sub("\n", value))


async def _stored_match(
    conn: AsyncConnection, owner: UUID, log_id: UUID, job_id: int
) -> MatchBreakdown | None:
    """Why the job ranked where it did in the owner's own search.

    Someone else's log, a deleted one and one without this job all give None.
    """
    row = (
        await conn.execute(
            text("""
        SELECT l.pipeline_version, r->'evidence' AS evidence
        FROM search_logs l CROSS JOIN LATERAL jsonb_array_elements(l.results) r
        WHERE l.id = :log_id AND l.user_id = :owner AND :job_id = ANY(l.ranked_ids)
          AND (r->>'job_id')::bigint = :job_id
        LIMIT 1
    """),
            {"log_id": log_id, "owner": owner, "job_id": job_id},
        )
    ).first()
    if row is None or not row.evidence:
        return None
    evidence: dict[str, Any] = row.evidence
    weights = (
        ranking_config().weights.normalized()
        if row.pipeline_version == pipeline_version(PROMPT_VERSION)
        else {}
    )
    return MatchBreakdown(
        basis="search",
        fit_label=evidence["fit_label"],
        reasons=evidence["reasons"],
        missing_skills=evidence["missing_skills"],
        concerns=evidence["concerns"],
        features=[
            MatchFeature(name=name, contribution=value, maximum=weights.get(name))
            for name, value in evidence["feature_contributions"].items()
        ],
    )


async def _profile_match(
    engine: AsyncEngine, embedder: Embedder | None, model: str, ctx: Context, job_id: int
) -> MatchBreakdown | None:
    """Score one open job against the profile, keeping only what one job can show."""
    if ctx.profile is None:
        return None
    async with engine.connect() as conn:
        row = (await conn.execute(PERSONAL_HYDRATE_SQL, {"ids": [job_id]})).mappings().first()
        if row is None:
            return None
        if "early" in ctx.prefs.avoid_company_stages and await conn.scalar(
            SELF_DESCRIBED_EARLY_SQL, {"ids": [job_id]}
        ):
            row = {**row, "company_stage": "early"}
    # Lists hide saved and skipped jobs. A page opened on purpose does not.
    visible = replace(ctx.feedback, saved_ids=frozenset(), skipped_ids=frozenset())
    config: RankingConfig = ranking_config()
    config = config.model_copy(
        update={"rerank": config.rerank.model_copy(update={"enabled": False})}
    )
    ranked, failed = await personalize(
        engine=engine,
        embedder=embedder,
        model=model,
        gateway=None,
        ctx=replace(ctx, feedback=visible),
        cfg=config,
        now=datetime.now(UTC),
        q="",
        qvec=None,
        filters=ctx.filters(SearchFilters()),
        rows={job_id: row},
        hits={job_id: SimpleNamespace(lex_rank=None)},
        feed=False,
        query_skills=[],
        salary=ctx.prefs.min_salary_inr_annual,
    )
    if not ranked:
        return None
    omitted = list(_POOL_RELATIVE)
    has_roles = bool(ctx.prefs.target_roles or ctx.profile.primary_roles)
    if failed or embedder is None or not has_roles:
        omitted.append("role")  # ranking falls back to a neutral guess, which is not evidence
    result = ranked[0]
    weights = config.weights.normalized()
    return MatchBreakdown(
        basis="profile",
        reasons=result.reasons,
        missing_skills=result.missing_skills,
        concerns=result.concerns,
        features=[
            MatchFeature(name=name, contribution=value, maximum=weights[name])
            for name, value in result.feature_contributions.items()
            if name not in omitted
        ],
        omitted=omitted,
    )


async def get_job_page(
    engine: AsyncEngine,
    embedder: Embedder | None,
    settings: Settings,
    job_id: int,
    owner: UUID | None,
    search_log_id: UUID | None,
) -> JobDetail | None:
    """Everything the job page shows, or None when the job is unknown or removed."""
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("""
            SELECT status, description_clean, description_truncated, dedupe_key,
                COALESCE(canonical_job_id, id) AS canonical_id
            FROM jobs WHERE id = :id AND status IN ('active', 'expired')
        """),
                {"id": job_id},
            )
        ).first()
        cards, _ = await job_cards(conn, [job_id])
        if row is None or not cards:
            return None
        # A closed job has left its group, but shares the key of the listings still open.
        sources = await conn.execute(
            text("""
            SELECT id, source, url FROM jobs WHERE status = 'active' AND dedupe_key = :key
            ORDER BY canonical_job_id IS NOT NULL, id
        """),
            {"key": row.dedupe_key},
        )
        listed = [
            JobSource(
                job_id=s.id,
                source=s.source,
                source_display_name=source_display_name(s.source),
                url=s.url,
            )
            for s in sources
        ]
        match = (
            await _stored_match(conn, owner, search_log_id, job_id)
            if owner and search_log_id
            else None
        )
    is_open = row.status == "active"
    if match is None and owner and is_open:
        ctx = await load_context(engine, owner, settings.embed_model)
        match = await _profile_match(engine, embedder, settings.embed_model, ctx, job_id)
    job = cards[0]
    return JobDetail(
        job=job.model_copy(
            update={"title": _plain(job.title), "company": job.company and _plain(job.company)}
        ),
        description=_plain(row.description_clean),
        description_truncated=row.description_truncated,
        status="open" if is_open else "closed",
        canonical_id=row.canonical_id,
        sources=listed,
        match=match,
    )
