"""Persona-grouped cross-validation on frozen, label-free candidate pools."""

import math
import random
from dataclasses import dataclass, replace
from statistics import mean
from typing import Any

from ranker.evals.metrics import bootstrap_ci, ndcg_at_k, recall_at_k
from ranker.search.config import ProfileWeights, RankingConfig
from ranker.search.rank import ProfileCandidate, RankUser, rank

SEED = 20261122
type Grades = dict[str, dict[int, int]]


@dataclass(frozen=True)
class Pool:
    candidates: list[ProfileCandidate]
    user: RankUser
    feedback: tuple[float, ...]
    lexical: list[int]
    vector: list[int]
    hybrid: list[int]


def order(
    pool: Pool,
    cfg: RankingConfig,
    weights: dict[str, float],
    scores: dict[int, int] | None = None,
    personal: bool = False,
) -> list[int]:
    user = replace(pool.user, relevance=scores, feedback_vector=pool.feedback if personal else ())
    config = cfg.model_copy(update={"weights": ProfileWeights.model_validate(weights)})
    return [r.candidate.id for r in rank(pool.candidates, user, config)]


def metrics(orders: dict[str, list[int]], grades: Grades) -> dict[str, Any]:
    ndcg = [ndcg_at_k(ids, grades[p]) for p, ids in orders.items()]
    recalls = [recall_at_k(ids, grades[p]) for p, ids in orders.items()]
    valid = [r for r in recalls if math.isfinite(r)]
    avg, lo, hi = bootstrap_ci(ndcg, seed=SEED)
    return dict(
        ndcg=avg,
        ci=[lo, hi],
        recall=mean(valid) if valid else None,
        recall_n=len(valid),
        per_persona=dict(zip(orders, ndcg, strict=True)),
    )


def tune(pools: dict[str, Pool], grades: Grades, cfg: RankingConfig) -> dict[str, Any]:
    """Inner validation holds out each training persona once per fixed weight vector.

    The vectors have no fitted parameters. Reuse the same label-free rankings across
    folds and use only inner validation IDs to choose a vector for each outer test.
    """
    ids = sorted(pools)
    if len(ids) < 3 or pools.keys() != grades.keys():
        raise ValueError("At least three independently judged personas required")
    base = cfg.weights.normalized()
    rng = random.Random(SEED)  # noqa: S311 - deterministic trial sampling
    grid = [base] + [
        ProfileWeights.model_validate(
            {k: v * 2 ** rng.uniform(-2, 2) for k, v in base.items()}
        ).normalized()
        for _ in range(24)
    ]
    orders = [{p: order(pools[p], cfg, w) for p in ids} for w in grid]

    def select(train: list[str]) -> int:
        return max(
            range(len(grid)), key=lambda i: mean(ndcg_at_k(orders[i][p], grades[p]) for p in train)
        )

    held: dict[str, list[int]] = {}
    folds: dict[str, dict[str, Any]] = {}
    for p in ids:
        train = [k for k in ids if k != p]
        choice = select(train)
        held[p] = orders[choice][p]
        folds[p] = dict(
            train=train,
            inner_folds=len(train),
            test_pairs=len(grades[p]),
            choice=choice,
            weights=grid[choice],
        )
    return dict(
        seed=SEED,
        grid_size=len(grid),
        folds=folds,
        held_out=metrics(held, grades),
        refit_weights=grid[select(ids)],
    )
