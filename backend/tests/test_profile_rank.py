from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from ranker.search.config import ProfileWeights, ranking_config
from ranker.search.rank import ProfileCandidate, RankUser, rank

NOW = datetime(2026, 12, 21, tzinfo=UTC)
U = RankUser(
    now=NOW,
    query_vector=(1, 0),
    role_vectors=((1, 0),),
    skills=("python",),
    seniority=("mid",),
    cities=("Delhi",),
    min_salary_inr_annual=100,
)
C = ProfileCandidate(
    1,
    "test",
    NOW,
    lex_rank=1,
    embedding=(1, 0),
    title_embedding=(1, 0),
    skills=("python", "go"),
    title_skills=("python",),
    seniority="senior",
    cities=("Delhi",),
    remote_type="hybrid",
    salary_max_inr_annual=75,
)


def test_features_and_purity():
    rows = [C, replace(C, id=2, lex_rank=None, embedding=(0, 1))]
    results = rank(rows, U, ranking_config())
    assert results == rank(rows, U, ranking_config())
    a, b = results
    assert a.features == pytest.approx(
        dict(
            sem=1,
            lex=1,
            role=1,
            skill=0.6,
            seniority=0.6,
            location=0.7,
            salary=0.5,
            feedback=0.5,
            pref=1,
            recency=1,
        )
    )
    assert b.features["lex"] == 0 and b.features["sem"] == 0
    assert a.feature_score == pytest.approx(sum(a.feature_contributions.values()))
    assert a.feature_contributions["skill"] == pytest.approx(0.12)
    assert rank([C], U, ranking_config())[0].features["sem"] == 0.5


@pytest.mark.parametrize("bad", [-1, float("inf"), float("nan")])
def test_weight_guard(bad: float):
    with pytest.raises(ValidationError):
        ProfileWeights(lex=bad)
    with pytest.raises(ValueError):
        rank([replace(C, embedding=(float("nan"), bad))], U, ranking_config())


def test_unknown_and_avoidance():
    u = replace(
        U, exclude_industries=("fintech", "unknown"), avoid_company_stages=("early", "unknown")
    )
    unknown = ProfileCandidate(2, "not-tagged", NOW - timedelta(days=14))
    a = rank([unknown], u, ranking_config())[0].features
    assert a["recency"] == pytest.approx(0.36787944)
    assert a["seniority"] == a["salary"] == a["feedback"] == 0.5
    assert a["location"] == 0.3 and a["skill"] == 0 and a["pref"] == 1
    for job, want in [
        (replace(C, industry="fintech"), 0.4),
        (replace(C, stage="early"), 0.6),
        (replace(C, industry="fintech", stage="early"), 0),
    ]:
        assert rank([job], u, ranking_config())[0].features["pref"] == pytest.approx(want)
    assert (
        rank([C], replace(u, disliked_companies=("test",)), ranking_config())[0].features["pref"]
        == 0
    )
