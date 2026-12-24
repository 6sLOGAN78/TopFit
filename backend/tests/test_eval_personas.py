"""The ranking test set is broad enough to publish, and its first version never changes (D-03)."""

import hashlib
import json
import re
from pathlib import Path

from ranker.evals.ranking_eval import load_judgments, load_personas

EVALS = Path(__file__).resolve().parents[2] / "evals"
DATA = EVALS / "data"
PERSONAS_V1_SHA = "0f18a17edd636c5960057c950b0285a3ad06f0a9a2295ca192e319b0be78eb37"
POOL_V1_SHA = "f4bc88af0b3143d7d069bf1ddf36187c5310715396ec256219b880841956f5e7"

PEOPLE = load_personas(DATA / "personas.jsonl")
TEXT = {p.id: f"{p.query} {p.notes}".lower() for p in PEOPLE}
LEVELS = ("intern", "junior|fresher", "mid", "senior", "lead")
FAMILIES = (
    "backend|back-end",
    "frontend",
    "full-stack|full stack",
    "data (engineer|analyst|scien)",
    r"\bml\b|machine learning",
    "devops",
    "mobile",
)
CITIES = (
    "bengaluru|banglore pune hyderabad chennai mumbai gurugram|gurgaon noida "
    "kochi trivandrum ahmedabad indore kolkata"
).split()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _matching(pattern: str) -> set[str]:
    return {i for i, t in TEXT.items() if re.search(pattern, t)}


def test_ids_are_unique_and_every_level_and_role_is_covered() -> None:
    assert len(TEXT) == len(PEOPLE) >= 33
    for pattern in (*LEVELS, *FAMILIES):
        assert _matching(pattern), pattern


def test_places_remote_work_and_pay_are_covered() -> None:
    assert len(_matching(r"\bremote|wfh|work from home")) >= 8
    assert sum(bool(_matching(city)) for city in CITIES) >= 8
    with_salary = _matching(r"\blpa\b")
    assert len(with_salary) >= 8
    assert len(TEXT) - len(with_salary) >= 8
    assert len(_matching("casual")) >= 3


def test_the_first_version_is_frozen() -> None:
    lines = (DATA / "personas.jsonl").read_bytes().splitlines(keepends=True)
    assert _sha(b"".join(lines[:13])) == PERSONAS_V1_SHA
    old = (DATA / "pool_v1.jsonl").read_bytes()
    assert _sha(old) == POOL_V1_SHA
    assert (DATA / "pool.jsonl").read_bytes().startswith(old)


def test_every_pooled_job_is_graded_once_and_the_baseline_describes_it() -> None:
    judgments = load_judgments(DATA / "judgments.jsonl")
    graded = [(j.persona_id, j.job_id) for j in judgments]
    rows = map(json.loads, (DATA / "pool.jsonl").read_text().splitlines())
    assert sorted(graded) == sorted((r["persona_id"], r["job_id"]) for r in rows)
    assert len(set(graded)) == len(graded)
    people = {p for p, _ in graded}
    assert len(people) >= 30

    baseline = json.loads((EVALS / "baseline.json").read_text())
    assert baseline["personas"] == len(people)
    assert baseline["judged_by_summary"]["pairs"] == len(graded)
    assert baseline["judged_by_summary"]["human_reviewed"] == 0
    assert baseline["judgments_sha256"] == _sha((DATA / "judgments.jsonl").read_bytes())
    before = json.loads((EVALS / "baseline_v1.json").read_text())
    assert baseline["previous"]["ndcg_at_10"] == before["ndcg_at_10"]
    assert baseline["previous"]["personas"] == before["personas"] == 12
