"""The rating page and the comparison with the AI judge (EVAL-07)."""

import json
import re
from collections.abc import Callable
from pathlib import Path

import pytest

from ranker.evals import judge_calibration as jc
from ranker.evals.agent_eval import Transcripts

EVIL = "</script><img src=x onerror=alert(1)>"


def _transcripts(path: Path, count: int = 26, judge: Callable[[int], int] = lambda i: 4) -> Path:
    job = {"title": "Backend Engineer", "company": "Made Up Ltd", "skills": ["python", "sql"]}
    saved = Transcripts.model_validate(
        {
            "git_sha": "a" * 40,
            "date": "2026-12-24T00:00:00+00:00",
            "dirty": False,
            "mode": "live",
            "agent_model": "agent/model",
            "judge_model": "judge/model",
            "rubric_version": "judge-v1",
            "transcripts": [
                {
                    "id": f"s{i:02d}",
                    "category": "weak_results",
                    "record": {
                        "known_user_facts": [],
                        "turns": [
                            {
                                "user": f"Find me jobs {EVIL}",
                                "tool_records": [
                                    {
                                        "tool": "search_jobs",
                                        "input": {"query": "python"},
                                        "result": f'<job id="7">{json.dumps(job)}</job>',
                                    }
                                ],
                                "reply": "This one fits: [[job:7]]",
                            }
                        ],
                    },
                    "judge": {
                        "faithfulness": judge(i),
                        "helpfulness": judge(i),
                        "concision": 5,
                    },
                }
                for i in range(count)
            ],
        }
    )
    path.write_text(saved.model_dump_json(), encoding="utf-8")
    return path


def _ratings(tmp_path: Path, transcripts: Path, score: Callable[[int], int], count: int = 26):
    path = tmp_path / "my-ratings.json"
    body = {
        "transcripts_sha256": jc.file_hash(transcripts),
        "rated_on": "2026-12-25T10:00:00.000Z",
        "ratings": [
            {"id": f"s{i:02d}", "faithfulness": score(i), "helpfulness": score(i)}
            for i in range(count)
        ],
    }
    path.write_text(json.dumps(body), encoding="utf-8")
    return path


def _form_data(page: str) -> dict:
    found = re.search(r'<script type="application/json" id="data">(.*?)</script>', page, re.S)
    assert found
    return json.loads(found[1])


def test_form_is_offline_and_never_shows_the_judge(tmp_path: Path) -> None:
    page = jc.build_form(_transcripts(tmp_path / "t.json"))
    assert "http://" not in page and "https://" not in page
    assert "default-src 'none'" in page
    data = _form_data(page)
    assert len(data["items"]) == 26 and len(data["questions"]) == 2
    assert {key for item in data["items"] for key in item} == {"id", "known", "turns"}
    assert "concision" not in page and "judge/model" not in page


def test_form_keeps_model_text_as_text(tmp_path: Path) -> None:
    page = jc.build_form(_transcripts(tmp_path / "t.json"))
    assert EVIL not in page and "<img" not in page
    assert _form_data(page)["items"][0]["turns"][0]["user"].endswith(EVIL)
    assert "innerHTML" not in page and "insertAdjacentHTML" not in page


def test_form_shows_jobs_in_words_and_in_a_fixed_random_order(tmp_path: Path) -> None:
    path = _transcripts(tmp_path / "t.json")
    data = _form_data(jc.build_form(path))
    look = data["items"][0]["turns"][0]["looked_up"][0]
    assert look["jobs"] == [
        {"id": 7, "title": "Backend Engineer at Made Up Ltd", "lines": ["skills: python, sql"]}
    ]
    ids = [item["id"] for item in data["items"]]
    assert ids != sorted(ids)
    assert ids == [item["id"] for item in _form_data(jc.build_form(path))["items"]]


def test_agreement_is_what_hand_counting_gives(tmp_path: Path) -> None:
    # Judge: 5 for the first 13, then 2. Person: 5 for the first 13, then 3 for ten and 5 for three.
    transcripts = _transcripts(tmp_path / "t.json", judge=lambda i: 5 if i < 13 else 2)
    ratings = _ratings(tmp_path, transcripts, lambda i: 5 if i < 13 or i >= 23 else 3)
    report = jc.agreement(ratings, "owner", transcripts)
    one = report.per_question["faithfulness"]
    assert (one.n, report.overall.n) == (26, 52)
    assert one.within_1 == round(23 / 26, 4) and one.exact == 0.5
    assert one.mean_difference == round((-10 - 9) / 26, 4)
    # Always answering 5 is right for the 16 fives and within one point of nothing else.
    assert one.baseline_exact == one.baseline_within_1 == round(16 / 26, 4)
    # Squared gaps: seen (10 * 1 + 3 * 9) / 26, by chance (4 * 10/26 + (9 * 16 + 10) / 26) / 2.
    by_chance = (40 / 26 + 154 / 26) / 2
    assert one.kappa_quadratic == pytest.approx(1 - (37 / 26) / by_chance, abs=0.0001)
    assert report.overall.better_than_baseline and report.counts_for_eval_07
    assert report.git_sha == "a" * 40 and not report.dirty
    assert report.transcripts_sha256 == jc.file_hash(transcripts)


def test_high_agreement_that_means_nothing_says_so(tmp_path: Path) -> None:
    transcripts = _transcripts(tmp_path / "t.json")  # the judge always says 4
    report = jc.agreement(
        _ratings(tmp_path, transcripts, lambda i: 4 + i % 2), "owner", transcripts
    )
    assert report.overall.within_1 == 1.0 and report.overall.kappa_quadratic is None
    assert not report.overall.better_than_baseline and "says little" in report.note


def test_ai_ratings_never_count(tmp_path: Path) -> None:
    transcripts = _transcripts(tmp_path / "t.json")
    report = jc.agreement(_ratings(tmp_path, transcripts, lambda i: 3 + i % 3), "ai", transcripts)
    assert not report.counts_for_eval_07 and "does not count" in report.note


def _change(path: Path, edit: Callable[[dict], None]) -> Path:
    body = json.loads(path.read_text())
    edit(body)
    path.write_text(json.dumps(body))
    return path


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda b: b.update(transcripts_sha256="0" * 64), "other conversations"),
        (lambda b: b["ratings"].pop() and b["ratings"].pop(), "50 are needed"),
        (lambda b: b["ratings"][0].update(id="nobody"), "Unknown conversations: nobody"),
        (lambda b: b["ratings"][0].update(id="s01"), "Rated more than once: s01"),
        (lambda b: b["ratings"][0].update(helpfulness=6), "from 1 to 5"),
        (lambda b: [r.update(helpfulness=3) for r in b["ratings"]], "stuck"),
        (lambda b: b.pop("ratings"), "not a file saved by the rating page"),
    ],
)
def test_unusable_ratings_are_refused(
    tmp_path: Path, edit: Callable[[dict], None], message: str
) -> None:
    transcripts = _transcripts(tmp_path / "t.json")
    ratings = _change(_ratings(tmp_path, transcripts, lambda i: 3 + i % 3), edit)
    with pytest.raises(jc.RatingsError, match=message):
        jc.agreement(ratings, "owner", transcripts)


def test_ratings_for_changed_conversations_are_refused(tmp_path: Path) -> None:
    transcripts = _transcripts(tmp_path / "t.json")
    ratings = _ratings(tmp_path, transcripts, lambda i: 3 + i % 3)
    transcripts.write_text(transcripts.read_text().replace("This one fits", "This one is ideal"))
    with pytest.raises(jc.RatingsError, match="other conversations"):
        jc.agreement(ratings, "owner", transcripts)
