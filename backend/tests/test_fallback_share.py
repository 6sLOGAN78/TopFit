from pathlib import Path


def test_share(tmp_path: Path):
    from ranker.spike.fallback_share import report

    f = tmp_path / "queries.txt"
    f.write_text(
        "# test\npython\njava near whitefield\nbackend engineer\npython near Koramangala\n"
    )
    r = report([f])
    assert (r["total"], r["would_call"], r["share"]) == (4, 2, 0.5)
    assert len(r["fragments"]) == 2


def test_recency_is_not_a_salary_hint():
    from ranker.search.parse import fallback_fragment

    assert fallback_fragment("python fintech last 7 days") is None
    assert fallback_fragment("python fintech 42 last 7 days") == "fintech 42"
