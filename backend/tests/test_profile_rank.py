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


def test_shortlist_and_blend():
    pool = [replace(C, id=i, company_key=str(i)) for i in range(102, 0, -1)]
    user = replace(U, saved_ids=frozenset({102}), skipped_ids=frozenset({101}), feed=True)
    rows = rank(pool, user, ranking_config(), diversify=False)
    assert [r.candidate.id for r in rows] == list(range(1, 51))
    judged = rank(
        pool,
        replace(
            user, relevance={r.candidate.id: 3 if r.candidate.id == 20 else 0 for r in rows[:20]}
        ),
        ranking_config(),
    )
    assert judged[0].candidate.id == 20 and judged[0].fit_label == "Strong fit"
    assert judged[0].score == pytest.approx(0.5 + 0.5 * rows[0].feature_score)
    assert judged[1].candidate.id == 21 and judged[1].score == rows[20].feature_score
    assert judged[-1].fit_label == "Stretch"
    assert rank([pool[0]], replace(user, feed=False), ranking_config())
    assert not rank([pool[1]], replace(user, feed=False), ranking_config())


def test_evidence_and_diversity():
    pool = [replace(C, id=i, company_key="a" if i <= 3 else str(i)) for i in range(1, 13)]
    rows = rank(pool, U, ranking_config())
    assert rows[10].candidate.id == 3
    assert rows[0].missing_skills == ["go"]
    assert "python" in " ".join(rows[0].reasons)
    assert "%" not in str(rows[0].reasons)
    no_skills = rank([replace(C, skills=())], U, ranking_config())[0]
    assert not no_skills.missing_skills
    assert rank([C], replace(U, relevance={1: 2}), ranking_config())[0].fit_label == "Good fit"


@pytest.mark.parametrize(
    ("score", "label"),
    [(0.8, "Strong fit"), (0.79, "Good fit"), (0.55, "Good fit"), (0.549, "Stretch")],
)
def test_fit_boundaries(score: float, label: str):
    from ranker.search.rank import fit_label

    assert fit_label(score, None) == label


def test_tags():
    from ranker.services.company_tags import CompanyTags, coverage

    entry = {
        "industry": "fintech",
        "stage": "early",
        "source": "https://example.org",
        "reviewed_on": "2026-01-01",
    }

    def load(name: str, **overrides: object):
        return CompanyTags.model_validate({"version": 1, "companies": {name: entry | overrides}})

    tags = load("abc")
    assert coverage({"abc": 3, None: 1}, tags)["unknown_share"] == 0.25
    for name, bad in [
        ("abc", {"source": ""}),
        ("abc", {"reviewed_on": None}),
        ("unknown", {}),
        ("abc", {"stage": "made up"}),
    ]:
        with pytest.raises(ValidationError):
            load(name, **bad)


@pytest.mark.parametrize("invalid", [0, -1, float("nan")])
def test_invalid_lex_rank(invalid):
    with pytest.raises(ValueError):
        rank([replace(C, lex_rank=invalid)], U, ranking_config())


@pytest.mark.parametrize("invalid", [True, 4, -1, float("inf")])
def test_invalid_relevance(invalid):
    with pytest.raises(ValueError):
        rank([C], replace(U, relevance={1: invalid}), ranking_config())


def test_tail_ignores_relevance():
    candidates = [replace(C, id=i, company_key=str(i)) for i in range(1, 22)]
    rows = rank(candidates, replace(U, relevance={21: 3}), ranking_config())
    assert rows[-1].candidate.id == 21 and rows[-1].relevance is None


def test_industry_preference_case_and_precedence() -> None:
    user = replace(U, include_industries=["Fintech"], exclude_industries=["RETAIL"])
    jobs = [
        replace(C, id=i, industry=tag) for i, tag in enumerate(["retail", "travel", "fintech"], 1)
    ]
    assert [r.candidate.id for r in rank(jobs, user, ranking_config())] == [3, 2, 1]
