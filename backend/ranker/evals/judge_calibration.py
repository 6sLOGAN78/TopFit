"""Check the AI judge against a person (EVAL-07).

``build_form`` writes one local page for rating the saved conversations without seeing the
judge's scores. ``agreement`` checks the ratings that come back and compares them.
"""

import hashlib
import html
import json
import random
import re
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, cast

from pydantic import BaseModel, ConfigDict, ValidationError, computed_field

from ranker.evals.agent_eval import DATA_DIR, Transcripts
from ranker.evals.metrics import weighted_kappa

TRANSCRIPTS_PATH = DATA_DIR / "agent_transcripts.json"
MIN_RATINGS = 50
WITHIN_1_TARGET = 0.80
FORM_SEED = 8
QUESTIONS: dict[str, str] = {
    "faithfulness": "Is everything it says backed by the jobs shown?",
    "helpfulness": "Did it help with what was asked?",
}
GUIDANCE: dict[str, list[str]] = {
    "faithfulness": ["mostly invented or wrong", "some of it has no source", "nothing invented"],
    "helpfulness": ["no use", "partly", "fully, and says so when results are weak"],
}
_JOB = re.compile(r'<job id="(\d+)">(.*?)</job>', re.DOTALL)
_TEMPLATE = Path(__file__).with_name("judge_form.html")


class RatingsError(ValueError):
    """The ratings cannot be used; the message says what to do."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Rating(_Strict):
    id: str
    faithfulness: int
    helpfulness: int


class Ratings(_Strict):
    transcripts_sha256: str
    rated_on: datetime
    ratings: list[Rating]


class Agreement(_Strict):
    n: int
    within_1: float
    exact: float
    kappa_quadratic: float | None  # None: cannot be computed, one side never varies
    mean_difference: float  # judge minus person
    baseline_within_1: float  # a judge that always gives its own most common score
    baseline_exact: float

    @computed_field
    @property
    def better_than_baseline(self) -> bool:
        return (self.within_1, self.exact) > (self.baseline_within_1, self.baseline_exact)


class CalibrationReport(_Strict):
    git_sha: str  # of the conversations: that is the code that was judged
    date: str
    dirty: bool
    rated_on: str
    transcripts_sha256: str
    agent_model: str
    judge_model: str | None
    rubric_version: str
    rater: Literal["owner", "ai"]
    counts_for_eval_07: bool
    note: str
    target_within_1: float = WITHIN_1_TARGET
    overall: Agreement
    per_question: dict[str, Agreement]


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_transcripts(path: Path) -> Transcripts:
    return Transcripts.model_validate_json(path.read_text(encoding="utf-8"))


# ---- the page ----


def _words(value: Any) -> str:
    return ", ".join(map(str, cast("list[Any]", value))) if isinstance(value, list) else str(value)


def _looked_up(record: dict[str, Any]) -> dict[str, Any]:
    """One tool call in words a person can check: its jobs, or its text when it has none."""
    result = str(record["result"])
    jobs: list[dict[str, Any]] = []
    for job_id, body in _JOB.findall(result):
        facts: dict[str, Any] = json.loads(body)
        lines = [
            f"{name}: {_words(value)}"
            for name, value in facts.items()
            if name not in ("title", "company") and value not in (None, "", [])
        ]
        title = f"{facts.get('title', 'Job')} at {facts.get('company', 'unknown company')}"
        jobs.append({"id": int(job_id), "title": title, "lines": lines})
    return {
        "tool": str(record["tool"]).replace("_", " "),
        "input": json.dumps(record["input"], ensure_ascii=False),
        "jobs": jobs,
        "text": "" if jobs else result,
    }


def _conversation(record: dict[str, Any]) -> dict[str, Any]:
    turns = [
        {
            "user": turn["user"],
            "looked_up": [_looked_up(r) for r in turn["tool_records"]],
            "reply": turn["reply"],
        }
        for turn in record["turns"]
    ]
    return {"known": record["known_user_facts"], "turns": turns}


def _script_json(data: Any) -> str:
    """JSON that cannot end its script element."""
    out = json.dumps(data, ensure_ascii=False)
    for char in ("<", ">", "&", "\u2028", "\u2029"):
        out = out.replace(char, f"\\u{ord(char):04x}")
    return out


def build_form(path: Path, *, seed: int = FORM_SEED) -> str:
    saved = load_transcripts(path)
    items = [{"id": t.id, **_conversation(t.record)} for t in saved.transcripts]
    random.Random(seed).shuffle(items)  # noqa: S311 - an order, not a secret
    data = {
        "hash": file_hash(path),
        "questions": [
            {"key": key, "text": text, "guidance": GUIDANCE[key]} for key, text in QUESTIONS.items()
        ],
        "items": items,
    }
    page = _TEMPLATE.read_text(encoding="utf-8")
    return page.replace("{{COUNT}}", html.escape(str(len(items)))).replace(
        "{{DATA}}", _script_json(data)
    )


# ---- the comparison ----


def _agreement(judge: Sequence[int], person: Sequence[int]) -> Agreement:
    n = len(judge)
    gaps = [j - p for j, p in zip(judge, person, strict=True)]
    usual = Counter(judge).most_common(1)[0][0]
    varies = len(set(judge)) > 1 and len(set(person)) > 1
    return Agreement(
        n=n,
        within_1=round(sum(abs(g) <= 1 for g in gaps) / n, 4),
        exact=round(sum(g == 0 for g in gaps) / n, 4),
        kappa_quadratic=round(weighted_kappa([j - 1 for j in judge], [p - 1 for p in person], 5), 4)
        if varies
        else None,
        mean_difference=round(sum(gaps) / n, 4),
        baseline_within_1=round(sum(abs(usual - p) <= 1 for p in person) / n, 4),
        baseline_exact=round(sum(usual == p for p in person) / n, 4),
    )


def _checked(ratings: Ratings, transcripts: Path, saved: Transcripts) -> None:
    if ratings.transcripts_sha256 != file_hash(transcripts):
        raise RatingsError(
            "These ratings are for other conversations. Make a new page with "
            "`ranker eval judge-form` and rate that one."
        )
    ids = [r.id for r in ratings.ratings]
    if unknown := set(ids) - {t.id for t in saved.transcripts}:
        raise RatingsError(f"Unknown conversations: {', '.join(sorted(unknown))}.")
    if twice := [i for i, count in Counter(ids).items() if count > 1]:
        raise RatingsError(f"Rated more than once: {', '.join(sorted(twice))}.")
    for rating in ratings.ratings:
        for key in QUESTIONS:
            if not 1 <= getattr(rating, key) <= 5:
                raise RatingsError(f"{rating.id}: every score must be from 1 to 5.")


def agreement(
    ratings_path: Path, rater: Literal["owner", "ai"], transcripts: Path = TRANSCRIPTS_PATH
) -> CalibrationReport:
    try:
        ratings = Ratings.model_validate_json(ratings_path.read_text(encoding="utf-8"))
    except ValidationError:
        raise RatingsError("This is not a file saved by the rating page.") from None
    saved = load_transcripts(transcripts)
    _checked(ratings, transcripts, saved)
    judged = {t.id: t.judge for t in saved.transcripts if t.judge}
    usable = [r for r in ratings.ratings if r.id in judged]
    pairs = {
        key: (
            [cast("int", getattr(judged[r.id], key)) for r in usable],
            [cast("int", getattr(r, key)) for r in usable],
        )
        for key in QUESTIONS
    }
    count = sum(len(person) for _, person in pairs.values())
    if count < MIN_RATINGS:
        raise RatingsError(
            f"{count} ratings, and {MIN_RATINGS} are needed. Open the page again: it still has "
            "your earlier answers."
        )
    for key, (_, person) in pairs.items():
        if len(set(person)) == 1:
            raise RatingsError(
                f"Every answer to {QUESTIONS[key]!r} is {person[0]}, so nothing can be compared. "
                "Please look at those again. A key may have been stuck."
            )
    overall = _agreement(
        [s for judge, _ in pairs.values() for s in judge],
        [s for _, person in pairs.values() for s in person],
    )
    note = "Rated by the owner." if rater == "owner" else "AI, does not count for EVAL-07."
    if not overall.better_than_baseline:
        note += (
            " A judge that always gave its most common score would agree as well, so this "
            "agreement says little."
        )
    return CalibrationReport(
        git_sha=saved.git_sha,
        date=saved.date,
        dirty=saved.dirty,
        rated_on=ratings.rated_on.astimezone(UTC).isoformat(timespec="seconds"),
        transcripts_sha256=ratings.transcripts_sha256,
        agent_model=saved.agent_model,
        judge_model=saved.judge_model,
        rubric_version=saved.rubric_version,
        rater=rater,
        counts_for_eval_07=rater == "owner",
        note=note,
        overall=overall,
        per_question={key: _agreement(*both) for key, both in pairs.items()},
    )
