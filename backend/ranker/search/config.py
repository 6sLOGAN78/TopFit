"""Typed ranking configuration (config/ranking.yaml) and the pipeline version hash."""

import hashlib
import math
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ranker.config_loader import config_dir, load_config


class Retrieval(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lexical_k: int
    vector_k: int
    rrf_k: int
    fused_k: int
    vector_mode: Literal["exact", "hnsw"]
    skill_rank_weight: float
    set_aside_universe_k: int
    # Compute set-aside/relax counts only when fewer than this many candidates were fused
    # (they exist to explain a short result list). 0 = always compute (ADR 0004).
    set_aside_when_results_below: int = 0


class GuestWeights(BaseModel):
    """Weights of the light guest signals added to the normalised RRF score (D-11)."""

    model_config = ConfigDict(extra="forbid")

    rrf: float = 1.0
    recency: float = 0.15
    region_certain: float = 0.10
    salary_known: float = 0.05
    ghost_penalty: float = 0.25
    unknown_seniority_penalty: float = 0.05


class Diversity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_per_company_top10: int = 2
    # Weight of the score against likeness to the jobs already placed. 1.0 = off.
    mmr_lambda: float = Field(default=1.0, gt=0, le=1, allow_inf_nan=False)
    mmr_window: int = Field(default=50, ge=1, le=100)


Weight = Annotated[float, Field(ge=0, allow_inf_nan=False, strict=True)]


class ProfileWeights(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    sem: Weight = 0.22
    lex: Weight = 0.08
    skill: Weight = 0.20
    role: Weight = 0.12
    seniority: Weight = 0.10
    location: Weight = 0.08
    salary: Weight = 0.05
    recency: Weight = 0.05
    pref: Weight = 0.05
    feedback: Weight = 0.05

    @model_validator(mode="after")
    def check_total(self) -> Self:
        self.normalized()
        return self

    def normalized(self) -> dict[str, float]:
        values: dict[str, float] = self.model_dump()
        total = sum(values.values())
        if not math.isfinite(total) or total <= 0 or min(values.values()) < 0:
            raise ValueError("invalid profile weights")
        return {k: v / total for k, v in values.items()}


class RerankConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    top_n: int = Field(default=20, ge=1, le=20)
    alpha: float = Field(default=0.5, ge=0, le=1)
    enabled: bool = False
    timeout_s: float = Field(default=2.0, gt=0, le=3)


class RankingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int
    retrieval: Retrieval
    page_size: int = 20
    weights: ProfileWeights = ProfileWeights()
    rerank: RerankConfig = RerankConfig()
    guest_weights: GuestWeights = GuestWeights()
    recency_half_life_days: float = Field(default=14, gt=0, allow_inf_nan=False)
    diversity: Diversity = Diversity()
    # False ignores the learned vector. Attribute skips still act through the avoid sets.
    use_feedback_vector: bool = True


def ranking_config() -> RankingConfig:
    return load_config("ranking.yaml", RankingConfig)


def pipeline_version(prompt_version: str) -> str:
    """First 12 hex chars of sha256(ranking.yaml bytes + prompt version)."""
    raw = (config_dir() / "ranking.yaml").read_bytes()
    return hashlib.sha256(raw + prompt_version.encode()).hexdigest()[:12]
