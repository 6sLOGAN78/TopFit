"""Pure ranking: light signals on top of RRF, the company cap and the why-matched line.

No I/O. ``score_candidates`` adds freshness, region certainty and salary-known boosts and
ghost / unknown-seniority penalties to the normalised RRF score (D-11). ``apply_company_cap``
defers extra jobs of one company to just after the top ten without dropping any (D-13).
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from ranker.search.config import RankingConfig

MAX_WHY_TERMS = 3
SECONDS_PER_DAY = 86_400


@dataclass(frozen=True)
class Candidate:
    id: int
    rrf: float
    lex_rank: int | None
    vec_rank: int | None
    cos: float | None
    company_key: str
    posted_or_first_seen: datetime
    region_certain: bool
    salary_known: bool
    ghost: bool
    seniority_unknown: bool


@dataclass(frozen=True)
class Scored:
    candidate: Candidate
    score: float
    features: dict[str, float | None]


def score_candidates(
    cands: list[Candidate],
    cfg: RankingConfig,
    *,
    now: datetime,
    salary_filter: bool,
    seniority_filter: bool,
) -> list[Scored]:
    """Score and sort (score DESC, id ASC). RRF is divided by its fixed maximum, 2 / (k + 1)."""
    w = cfg.guest_weights
    max_rrf = 2.0 / (cfg.retrieval.rrf_k + 1)
    tau = cfg.recency_half_life_days
    out: list[Scored] = []
    for c in cands:
        rrf_norm = c.rrf / max_rrf
        age_days = max((now - c.posted_or_first_seen).total_seconds() / SECONDS_PER_DAY, 0.0)
        recency = math.exp(-age_days / tau)
        region = 1.0 if c.region_certain else 0.0
        salary = 1.0 if (salary_filter and c.salary_known) else 0.0
        ghost = 1.0 if c.ghost else 0.0
        unknown_sen = 1.0 if (seniority_filter and c.seniority_unknown) else 0.0
        score = (
            w.rrf * rrf_norm
            + w.recency * recency
            + w.region_certain * region
            + w.salary_known * salary
            - w.ghost_penalty * ghost
            - w.unknown_seniority_penalty * unknown_sen
        )
        out.append(
            Scored(
                c,
                score,
                {
                    "rrf": c.rrf,
                    "lex_rank": None if c.lex_rank is None else float(c.lex_rank),
                    "vec_rank": None if c.vec_rank is None else float(c.vec_rank),
                    "cos": c.cos,
                    "recency": recency,
                    "region": region,
                    "salary_known": 1.0 if c.salary_known else 0.0,
                    "ghost": ghost,
                },
            )
        )
    out.sort(key=lambda s: (-s.score, s.candidate.id))
    return out


def apply_company_cap(items: list[Scored], max_per_company: int, top_n: int = 10) -> list[Scored]:
    """At most ``max_per_company`` per company in the first ``top_n``; extras follow position
    ``top_n`` in their original relative order, then the untouched tail. Nothing is dropped."""
    selected: list[Scored] = []
    deferred: list[Scored] = []
    counts: dict[str, int] = {}
    pos = 0
    while pos < len(items) and len(selected) < top_n:
        item = items[pos]
        pos += 1
        key = item.candidate.company_key
        if counts.get(key, 0) >= max_per_company:
            deferred.append(item)
        else:
            counts[key] = counts.get(key, 0) + 1
            selected.append(item)
    return selected + deferred + items[pos:]


def _posted_text(posted: datetime, now: datetime) -> str:
    days = int((now - posted).total_seconds() // SECONDS_PER_DAY)
    return "posted today" if days < 1 else f"posted {days}d ago"


def why_matched(*, matched_terms: list[str], place: str, posted: datetime, now: datetime) -> str:
    """Rule-based explanation, e.g. ``Matches python, backend · Bengaluru · posted 2d ago``."""
    parts: list[str] = []
    if matched_terms:
        parts.append("Matches " + ", ".join(matched_terms[:MAX_WHY_TERMS]))
    if place:
        parts.append(place)
    parts.append(_posted_text(posted, now))
    return " · ".join(parts)


type Vector = Sequence[float]
_LEVELS = ("intern", "junior", "mid", "senior", "lead")


@dataclass(frozen=True)
class ProfileCandidate:
    id: int
    company_key: str
    posted_or_first_seen: datetime
    lex_rank: int | None = None
    embedding: Vector = ()
    title_embedding: Vector = ()
    skills: Sequence[str] = ()
    title_skills: Sequence[str] = ()
    seniority: str = "unknown"
    cities: Sequence[str] = ()
    remote_type: str = "unknown"
    salary_max_inr_annual: float | None = None
    industry: str | None = None
    stage: str = "unknown"


@dataclass(frozen=True)
class RankUser:
    """Resolved preferences, after the caller applies explicit query overrides."""

    now: datetime
    query_vector: Vector = ()
    role_vectors: Sequence[Vector] = ()
    skills: Sequence[str] = ()
    must_have_skills: Sequence[str] = ()
    seniority: Sequence[str] = ()
    cities: Sequence[str] = ()
    remote_types: Sequence[str] = ()
    min_salary_inr_annual: float | None = None
    exclude_industries: Sequence[str] = ()
    avoid_company_stages: Sequence[str] = ()
    disliked_companies: Sequence[str] = ()
    feedback_vector: Vector = ()
    skipped_ids: frozenset[int] = frozenset()
    saved_ids: frozenset[int] = frozenset()
    feed: bool = False
    relevance: Mapping[int, int] | None = None


@dataclass(frozen=True)
class Ranked:
    candidate: ProfileCandidate
    score: float
    features: dict[str, float]
    feature_contributions: dict[str, float]
    feature_score: float
    relevance: int | None
    fit_label: Literal["Strong fit", "Good fit", "Stretch"]
    reasons: list[str]
    missing_skills: list[str]
    concerns: list[str]


def _cos(a: Vector, b: Vector) -> float | None:
    if not len(a) or not len(b):
        return None
    if len(a) != len(b):
        raise ValueError("incompatible embedding dimensions")
    x, y = math.hypot(*a), math.hypot(*b)
    if not math.isfinite(x) or not math.isfinite(y):
        raise ValueError("non-finite vector")
    if not x or not y:
        return None
    return max(-1.0, min(1.0, math.fsum((i / x) * (j / y) for i, j in zip(a, b, strict=True))))


def _scaled(values: list[float | None]) -> list[float]:
    present = [v for v in values if v is not None]
    lo, hi = min(present, default=0.0), max(present, default=0.0)
    return [0.5 if v is None or hi == lo else (v - lo) / (hi - lo) for v in values]


def _seniority(c: ProfileCandidate, u: RankUser) -> float:
    if c.seniority not in _LEVELS:
        return 0.5
    level = _LEVELS.index(c.seniority)
    distances = [abs(level - _LEVELS.index(s)) for s in u.seniority if s in _LEVELS]
    return (1.0, 0.6, 0.1)[min(2, min(distances))] if distances else 0.5


def _location(c: ProfileCandidate, u: RankUser) -> float:
    if c.remote_type == "remote" and "remote" in u.remote_types:
        return 1.0
    if set(c.cities).intersection(u.cities):
        return 0.7 if c.remote_type == "hybrid" else 1.0
    return 0.3 if not c.cities or not u.cities else 0.0


def _salary(c: ProfileCandidate, u: RankUser) -> float:
    floor, maximum = u.min_salary_inr_annual, c.salary_max_inr_annual
    if any(v is not None and (not math.isfinite(v) or v < 0) for v in (floor, maximum)):
        raise ValueError("invalid salary")
    if not floor or maximum is None:
        return 0.5
    return min(1.0, max(0.0, 2.0 * float(maximum) / float(floor) - 1.0))


def _preference(c: ProfileCandidate, u: RankUser) -> float:
    if c.company_key in u.disliked_companies:
        return 0.0
    industry = c.industry not in (None, "unknown", "") and c.industry in u.exclude_industries
    stage = c.stage not in ("unknown", "") and c.stage in u.avoid_company_stages
    return max(0.0, 1.0 - 0.6 * industry - 0.4 * stage)


def _features(
    c: ProfileCandidate, u: RankUser, cfg: RankingConfig, sem: float, lex: float, feedback: float
) -> dict[str, float]:
    priority = set(c.title_skills).union(u.must_have_skills)
    weights = {s: 1.5 if s in priority else 1.0 for s in sorted(set(c.skills))}
    overlap = sum(w for s, w in weights.items() if s in u.skills)
    roles = [v for role in u.role_vectors if (v := _cos(role, c.title_embedding)) is not None]
    age = max(0.0, (u.now - c.posted_or_first_seen).total_seconds() / SECONDS_PER_DAY)
    return dict(
        sem=sem,
        lex=lex,
        skill=overlap / (sum(weights.values()) or 1.0),
        role=max(0.0, max(roles, default=0.5)),
        seniority=_seniority(c, u),
        location=_location(c, u),
        salary=_salary(c, u),
        recency=math.exp(-age / cfg.recency_half_life_days),
        pref=_preference(c, u),
        feedback=feedback,
    )


def rank(
    candidates: Sequence[ProfileCandidate],
    user: RankUser,
    config: RankingConfig,
    *,
    diversify: bool = True,
) -> list[Ranked]:
    """Candidates arrive in fused order. Pass diversify=False to select the rerank batch."""
    excluded = user.skipped_ids.union(user.saved_ids) if user.feed else user.skipped_ids
    pool = [c for c in candidates if c.id not in excluded][:100]
    if len({c.id for c in pool}) != len(pool):
        raise ValueError("duplicate candidate")
    weights = config.weights.normalized()
    sem = _scaled([_cos(user.query_vector, c.embedding) for c in pool])
    feedback = _scaled([_cos(user.feedback_vector, c.embedding) for c in pool])
    lex = [1.0 / (config.retrieval.rrf_k + c.lex_rank) if c.lex_rank else 0.0 for c in pool]
    best = max(lex, default=0.0) or 1.0
    out: list[Ranked] = []
    for i, c in enumerate(pool):
        f = _features(c, user, config, sem[i], lex[i] / best, feedback[i])
        contributions = {k: w * f[k] for k, w in weights.items()}
        score = math.fsum(contributions.values())
        out.append(Ranked(c, score, f, contributions, score, None, "Stretch", [], [], []))
    out.sort(key=lambda r: (-r.score, r.candidate.id))
    return out[:50]
