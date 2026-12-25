"""Pure ranking: light signals on top of RRF, MMR, the company cap and the why-matched line.

No I/O. ``score_candidates`` adds freshness, region certainty and salary-known boosts and
ghost / unknown-seniority penalties to the normalised RRF score (D-11). ``mmr`` spreads out
similar jobs (RANK-10). ``apply_company_cap`` runs after it and defers extra jobs of one company
to just after the top ten without dropping any (D-13).
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Literal

import numpy as np

from ranker.search.config import Diversity, RankingConfig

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


def apply_company_cap[T: (Scored, Ranked)](
    items: list[T], max_per_company: int, top_n: int = 10
) -> list[T]:
    """At most ``max_per_company`` per company in the first ``top_n``; extras follow position
    ``top_n`` in their original relative order, then the untouched tail. Nothing is dropped."""
    selected: list[T] = []
    deferred: list[T] = []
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


type Vector = Sequence[float]


def mmr[T: (Scored, Ranked)](
    items: list[T], vectors: Mapping[int, Vector], lam: float, window: int
) -> list[T]:
    """Reorder the first ``window`` items, which arrive sorted by score then id.

    Each step takes the highest ``lam * score - (1 - lam) * max cosine to the items taken``, with
    scores min-max scaled over the window. Ties go to the earlier item. An item without a vector
    is like nothing else. Scores are not changed and nothing is dropped.
    """
    head = items[:window]
    if lam >= 1 or len(head) < 3:
        return items
    scores = np.array([item.score for item in head])
    spread = scores.max() - scores.min()
    gain = lam * (scores - scores.min()) / (spread if spread > 0 else 1.0)
    found = [vectors.get(item.candidate.id, ()) for item in head]
    unit = np.zeros((len(head), max(map(len, found))))
    for i, vector in enumerate(found):
        if len(vector) and (norm := float(np.linalg.norm(vector))) > 0:
            unit[i] = np.asarray(vector) / norm
    likeness = unit @ unit.T
    order = [0]
    left = np.ones(len(head), dtype=bool)
    left[0] = False
    nearest = likeness[0]
    while left.any():
        # Rounding keeps ties exact, so the order does not depend on the BLAS build.
        value = np.where(left, gain - (1 - lam) * nearest, -np.inf)
        pick = int(np.round(value, 12).argmax())
        order.append(pick)
        left[pick] = False
        nearest = np.maximum(nearest, likeness[pick])
    return [head[i] for i in order] + items[window:]


def diversify[T: (Scored, Ranked)](
    items: list[T], vectors: Mapping[int, Vector], cfg: Diversity
) -> list[T]:
    """MMR, then the company cap. The cap runs last so that its guarantee holds."""
    spread = mmr(items, vectors, cfg.mmr_lambda, cfg.mmr_window)
    return apply_company_cap(spread, cfg.max_per_company_top10)


def diversify_ranked(items: list[Ranked], cfg: Diversity) -> list[Ranked]:
    return diversify(items, {r.candidate.id: r.candidate.embedding for r in items}, cfg)


def _posted_text(posted: datetime, now: datetime) -> str:
    days = int((now - posted).total_seconds() // SECONDS_PER_DAY)
    return "posted today" if days < 1 else f"posted {days}d ago"


def why_matched(*, matched_terms: list[str], place: str, posted: datetime, now: datetime) -> str:
    """Rule-based explanation, e.g. ``Matches python, backend. Bengaluru, posted 2d ago``."""
    posted_text = _posted_text(posted, now)
    about = f"{place}, {posted_text}" if place else posted_text[0].upper() + posted_text[1:]
    if not matched_terms:
        return about
    return f"Matches {', '.join(matched_terms[:MAX_WHY_TERMS])}. {about}"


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
    include_industries: Sequence[str] = ()
    exclude_industries: Sequence[str] = ()
    avoid_company_stages: Sequence[str] = ()
    disliked_companies: Sequence[str] = ()
    avoided_cities: frozenset[str] = frozenset()
    avoided_skills: frozenset[str] = frozenset()
    avoided_seniority: frozenset[str] = frozenset()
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
    # Normalized model outputs permit a fast dot product. Keep the scaled
    # path for extremely large or small inputs where norms can overflow.
    if 1e-100 < x < 1e100 and 1e-100 < y < 1e100:
        return max(-1.0, min(1.0, math.sumprod(a, b) / (x * y)))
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
    name = (c.industry or "").casefold()
    known = name not in ("", "unknown")
    industry = known and name in {v.casefold() for v in u.exclude_industries}
    other = (
        known
        and bool(u.include_industries)
        and name not in {v.casefold() for v in u.include_industries}
    )
    stage = c.stage not in ("unknown", "") and c.stage in u.avoid_company_stages
    return max(0.0, 1.0 - (0.6 if industry else 0.2 * other) - 0.4 * stage)


def _features(
    c: ProfileCandidate, u: RankUser, cfg: RankingConfig, sem: float, lex: float, feedback: float
) -> dict[str, float]:
    priority = set(c.title_skills).union(u.must_have_skills)
    weights = {s: 1.5 if s in priority else 1.0 for s in sorted(set(c.skills))}
    overlap = sum(w for s, w in weights.items() if s in u.skills)
    roles = [v for role in u.role_vectors if (v := _cos(role, c.title_embedding)) is not None]
    age = max(0.0, (u.now - c.posted_or_first_seen).total_seconds() / SECONDS_PER_DAY)
    if (
        u.avoided_cities.intersection(c.cities)
        or u.avoided_skills.intersection(c.skills)
        or c.seniority in u.avoided_seniority
    ):
        feedback = 0.0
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
    """Candidates arrive in fused order. Pass diversify=False to select the rerank batch, which
    leaves out MMR and the company cap."""
    excluded = user.skipped_ids.union(user.saved_ids) if user.feed else user.skipped_ids
    pool = [c for c in candidates if c.id not in excluded][:100]
    if len({c.id for c in pool}) != len(pool):
        raise ValueError("duplicate candidate")
    weights = config.weights.normalized()
    sem = _scaled([_cos(user.query_vector, c.embedding) for c in pool])
    feedback = _scaled([_cos(user.feedback_vector, c.embedding) for c in pool])
    for c in pool:
        if c.lex_rank is not None and (type(c.lex_rank) is not int or c.lex_rank <= 0):
            raise ValueError("invalid lexical rank")
    lex = [1.0 / (config.retrieval.rrf_k + c.lex_rank) if c.lex_rank else 0.0 for c in pool]
    best = max(lex, default=0.0) or 1.0
    out: list[Ranked] = []
    for i, c in enumerate(pool):
        f = _features(c, user, config, sem[i], lex[i] / best, feedback[i])
        contributions = {k: w * f[k] for k, w in weights.items()}
        score = math.fsum(contributions.values())
        out.append(Ranked(c, score, f, contributions, score, None, "Stretch", [], [], []))
    out.sort(key=lambda r: (-r.score, r.candidate.id))
    shortlist = [_explain(row, user, config, i) for i, row in enumerate(out[:50])]
    shortlist.sort(key=lambda r: (-r.score, r.candidate.id))
    return diversify_ranked(shortlist, config.diversity) if diversify else shortlist


def fit_label(score: float, relevance: int | None) -> Literal["Strong fit", "Good fit", "Stretch"]:
    if relevance is not None:
        if type(relevance) is not int or not 0 <= relevance <= 3:
            raise ValueError("invalid relevance")
        return "Strong fit" if relevance == 3 else "Good fit" if relevance == 2 else "Stretch"
    return "Strong fit" if score >= 0.8 else "Good fit" if score >= 0.55 else "Stretch"


def _explain(row: Ranked, user: RankUser, config: RankingConfig, index: int) -> Ranked:
    c = row.candidate
    relevance = None
    if index < config.rerank.top_n and user.relevance is not None:
        relevance = user.relevance.get(c.id)
    score = row.feature_score
    label = fit_label(score, relevance)
    if relevance is not None:
        alpha = config.rerank.alpha
        score = alpha * (relevance / 3) + (1 - alpha) * score

    matched = sorted(set(c.skills).intersection(user.skills))
    days = max(0, (user.now - c.posted_or_first_seen).days)
    reasons = {"recency": "Listed today" if days == 0 else f"Listed {days}d ago"}
    if matched:
        reasons["skill"] = "Matches " + ", ".join(matched[:MAX_WHY_TERMS])
    if row.features["location"] >= 0.7:
        reasons["location"] = "Matches your location preferences"
    if row.features["seniority"] == 1:
        reasons["seniority"] = "Matches your seniority"
    if row.features["salary"] == 1:
        reasons["salary"] = "Salary range reaches your minimum"
    priority = sorted(reasons, key=row.feature_contributions.__getitem__, reverse=True)
    concerns: list[str] = []
    if row.features["pref"] < 1:
        concerns.append("Conflicts with a company, industry or stage preference")
    if (
        user.min_salary_inr_annual
        and c.salary_max_inr_annual is not None
        and c.salary_max_inr_annual < user.min_salary_inr_annual
    ):
        concerns.append("Salary range falls below your minimum")
    return replace(
        row,
        score=score,
        relevance=relevance,
        fit_label=label,
        reasons=[reasons[k] for k in priority[:3]],
        missing_skills=sorted(set(c.skills).difference(user.skills)),
        concerns=concerns,
    )
