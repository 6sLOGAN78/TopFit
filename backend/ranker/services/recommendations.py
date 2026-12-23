"""Resolve owner-scoped inputs and batch scoring for search and the feed."""

import json
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from functools import lru_cache
from typing import Any
from uuid import UUID

import anyio.to_thread
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.embeddings.embedder import Embedder
from ranker.ingest.normalize.company import normalize_company_name
from ranker.ingest.normalize.dealbreakers import industry_key
from ranker.ingest.normalize.location import normalize_location
from ranker.ingest.skills import default_matcher
from ranker.llm.client import LLMGateway
from ranker.llm.schemas import CandidateProfile
from ranker.search.config import RankingConfig, ranking_config
from ranker.search.models import SearchFilters
from ranker.search.rank import ProfileCandidate, Ranked, RankUser, diversify_ranked, rank
from ranker.search.sql import hydrated_vector
from ranker.services.company_tags import CompanyTag, company_tags
from ranker.services.interactions import load_feedback
from ranker.services.memory import effective_preferences
from ranker.services.preferences import FeedbackState
from ranker.services.profile_models import Preferences
from ranker.services.rerank import rerank
from ranker.services.rerank_cache import PostgresRerankCache


def _industry(tag: CompanyTag | None, job_industry: str | None) -> str | None:
    """The reviewed company tag, else what ingestion stored on the job."""
    return industry_key(tag.industry if tag else None) or industry_key(job_industry)


def _stage(tag: CompanyTag | None, job_stage: str) -> str:
    """The reviewed company tag, else what ingestion stored on the job."""
    return tag.stage if tag and tag.stage != "unknown" else job_stage


def _industry_keys(values: list[str]) -> list[str]:
    return [key for value in values if (key := industry_key(value))]


@dataclass(frozen=True)
class Context:
    owner: UUID
    profile: CandidateProfile | None
    prefs: Preferences
    vector: list[float]
    version: str | None
    feedback: FeedbackState
    feedback_vector: Sequence[float] = ()

    def query(self) -> str:
        if not self.profile:
            return ""
        roles = self.prefs.target_roles or self.profile.primary_roles
        return " ".join([*roles, *self.profile.skills[:8]]) or self.profile.headline or "jobs"

    def filters(self, f: SearchFilters) -> SearchFilters:
        p = self.prefs
        return f.model_copy(
            update=dict(
                cities=f.cities or [normalize_location(c).city or c for c in p.cities],
                remote_ok=f.remote_ok or (not f.cities and "remote" in p.remote_types),
                work_modes=f.work_modes or p.remote_types,
                seniority=f.seniority or p.seniority,
                employment_types=f.employment_types or p.employment_types,
                min_salary_lpa=f.min_salary_lpa
                if f.min_salary_lpa is not None
                else p.min_salary_inr_annual // 100000
                if p.min_salary_inr_annual
                else None,
            )
        )

    def dislikes(self, company_key: str, job_industry: str | None, job_stage: str) -> bool:
        """The user asked to avoid this company, its industry or its stage."""
        p = self.prefs
        if company_key in {normalize_company_name(name) for name in p.disliked_companies}:
            return True
        tag = company_tags().companies.get(company_key)
        if _stage(tag, job_stage) in p.avoid_company_stages:
            return True
        industry = _industry(tag, job_industry)
        return industry is not None and industry in _industry_keys(p.exclude_industries)


async def load_context(engine: AsyncEngine, owner: UUID, model: str) -> Context:
    async with engine.connect() as conn:
        row = (
            (
                await conn.execute(
                    text("""SELECT profile,preferences,profile_hash,embedding_model,
        embedding::text AS vec,feedback_vector::text AS feedback_vec,feedback_vector_model
        FROM user_profiles WHERE user_id=:owner"""),
                    {"owner": owner},
                )
            )
            .mappings()
            .first()
        )
        state = await load_feedback(conn, owner)
        stored = Preferences.model_validate(row["preferences"]) if row else Preferences()
        prefs = await effective_preferences(conn, owner, stored)
    # The vector may trail the latest save or skip until its task runs. The saved or skipped job
    # itself is already hidden through ``state``.
    learned = (
        json.loads(row["feedback_vec"])
        if ranking_config().use_feedback_vector
        and row
        and row["feedback_vec"]
        and row["feedback_vector_model"] == model
        else ()
    )
    return Context(
        owner,
        CandidateProfile.model_validate(row["profile"]) if row and row["profile"] else None,
        prefs,
        json.loads(row["vec"]) if row and row["vec"] and row["embedding_model"] == model else [],
        row["profile_hash"] if row else None,
        state,
        learned,
    )


_titles: OrderedDict[tuple[str, str], list[float]] = OrderedDict()


@lru_cache(maxsize=4096)
def title_skills(title: str) -> tuple[str, ...]:
    return tuple(default_matcher().extract(title))


async def vectors(
    embedder: Embedder, model: str, titles: list[str], roles: list[str]
) -> dict[str, list[float]]:
    # Cache only public titles. User-written roles stay local to this request.
    found = {t: _titles[model, t] for t in titles if (model, t) in _titles}
    missing = list(dict.fromkeys(t for t in titles + roles if t not in found))
    if missing:
        result = await anyio.to_thread.run_sync(embedder.embed, missing)
        found.update(zip(missing, result, strict=True))
    for title in titles:
        _titles[model, title] = found[title]
        _titles.move_to_end((model, title))
    while len(_titles) > 4096:
        _titles.popitem(last=False)
    return found


async def personalize(
    engine: AsyncEngine,
    embedder: Embedder | None,
    model: str,
    gateway: LLMGateway | None,
    ctx: Context,
    cfg: RankingConfig,
    now: datetime,
    q: str,
    qvec: list[float] | None,
    filters: SearchFilters,
    rows: dict[int, Any],
    hits: dict[int, Any],
    feed: bool,
    query_skills: list[str],
    salary: int | None,
) -> tuple[list[Ranked], bool]:
    p, profile, fb = ctx.prefs, ctx.profile, ctx.feedback
    if profile is None:
        raise ValueError("approved profile required")
    roles = p.target_roles or profile.primary_roles
    ids = [i for i in hits if i not in fb.saved_ids and i not in fb.skipped_ids][:100]
    degraded = False
    vecs: dict[str, list[float]] = {}
    if embedder:
        try:
            vecs = await vectors(embedder, model, [rows[i]["title"] for i in ids], roles)
        except Exception:
            degraded = True
    user = RankUser(
        now=now,
        query_vector=qvec or [],
        role_vectors=[vecs[r] for r in roles if r in vecs],
        skills=profile.skills,
        must_have_skills=p.must_have_skills,
        seniority=filters.seniority or [profile.seniority],
        cities=filters.cities,
        remote_types=filters.work_modes,
        min_salary_inr_annual=salary,
        include_industries=_industry_keys(p.include_industries),
        exclude_industries=_industry_keys(p.exclude_industries),
        avoid_company_stages=p.avoid_company_stages,
        disliked_companies=[normalize_company_name(name) for name in p.disliked_companies],
        avoided_skills=fb.avoided_skills.difference(query_skills),
        avoided_cities=fb.avoided_cities.difference(filters.cities),
        avoided_seniority=fb.avoided_seniority.difference(filters.seniority),
        feedback_vector=ctx.feedback_vector,
        feed=feed,
    )
    tags = company_tags().companies
    candidates: list[ProfileCandidate] = []
    for i in ids:
        r = rows[i]
        key = r["company_key"] or f"job-{i}"
        tag = tags.get(key)
        candidates.append(
            ProfileCandidate(
                id=i,
                company_key=key,
                posted_or_first_seen=r["posted_at"] or r["first_seen_at"],
                lex_rank=hits[i].lex_rank,
                embedding=hydrated_vector(r["vec"]),
                title_embedding=vecs.get(r["title"], []),
                skills=r["skills"] or [],
                title_skills=title_skills(r["title"]),
                seniority=r["seniority"],
                cities=r["cities"] or ([r["city"]] if r["city"] else []),
                remote_type=r["remote_type"],
                salary_max_inr_annual=r["salary_max_inr_annual"],
                industry=_industry(tag, r["industry"]),
                stage=_stage(tag, r["company_stage"]),
            )
        )
    shortlist = rank(candidates, user, cfg, diversify=False)
    if cfg.rerank.enabled and shortlist:
        if gateway is None:
            degraded = True
        else:
            jobs: dict[int, dict[str, object]] = {}
            for ranked in shortlist[: cfg.rerank.top_n]:
                c = ranked.candidate
                jobs[c.id] = {
                    "title": rows[c.id]["title"],
                    "skills": c.skills,
                    "cities": c.cities,
                    "content_hash": rows[c.id]["content_hash"],
                    "seniority": c.seniority,
                }
            outcome = await rerank(
                gateway=gateway,
                cache=PostgresRerankCache(engine),
                config=cfg.rerank,
                owner=ctx.owner,
                profile_hash=f"{ctx.version}:{fb.preference_hash}",
                profile={"skills": profile.skills, "roles": roles, "seniority": profile.seniority},
                query=q,
                filters=filters.model_dump(),
                jobs=jobs,
            )
            degraded |= outcome.degraded
            if outcome.scores:
                return rank(candidates, replace(user, relevance=outcome.scores), cfg), degraded
    return diversify_ranked(shortlist, cfg.diversity), degraded
