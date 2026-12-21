from collections import Counter

import pytest

from ranker.embeddings.embedder import FakeEmbedder
from ranker.spike.bench_clone import drop_database, retarget
from ranker.spike.bench_explain import recall_at_k
from ranker.spike.bench_synth import generate_bases, load


def test_bases():
    assert generate_bases(50, 7) == generate_bases(50, 7) != generate_bases(50, 8)
    rows = generate_bases(2000, 7)
    for key, expected in {
        "remote_type": {"remote": 0.2},
        "seniority": {"unknown": 0.3},
        "employment_type": {
            "full_time": 0.70,
            "contract": 0.08,
            "internship": 0.07,
            "part_time": 0.03,
            "unknown": 0.12,
        },
        "salary_min_inr_annual": {None: 0.6},
        "salary_is_estimate": {True: 0.1},
        "posted_at": {None: 0.15},
    }.items():
        counts = Counter(r[key] for r in rows)
        for value, share in expected.items():
            assert counts[value] / len(rows) == pytest.approx(share, abs=0.04)
    assert all(250 <= len(r["description_clean"].split()) <= 600 for r in rows)
    assert recall_at_k([1, 2, 3, 4], [2, 4, 5]) == 0.5


def test_load(database_url: str):
    with pytest.raises(ValueError, match="_bench"):
        load("postgresql://localhost/unsafe", 50, 7, FakeEmbedder())
    target = retarget(database_url, "ranker_synthsrc_bench")
    try:
        assert load(target, 50, 7, FakeEmbedder()) == 50
    finally:
        drop_database(target)


def test_git_optional(monkeypatch):
    from ranker.spike import bench_explain

    monkeypatch.setenv("PATH", "")
    assert bench_explain._git_sha() == "unknown"
