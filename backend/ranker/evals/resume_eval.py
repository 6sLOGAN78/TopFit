"""Resume reading eval (EVAL-04): 16 made-up resumes through the production parser.

Text resumes go to ``profiles.parse_resume`` as they are. PDFs go through the production file
extraction first. The labels were written from the texts before any model had read them.
Everything runs in a throwaway database; ``DATABASE_URL`` is never used.
"""

import json
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, computed_field
from sqlalchemy import text

from ranker.evals.agent_eval import (
    DATA_DIR,
    EvalDatabase,
    LiveConfigError,
    SpendMeter,
    Watched,
    disposable_database,
    isolated_env,
    live_provider,
    live_settings,
)
from ranker.evals.provenance import Provenance, read_provenance
from ranker.llm.client import LLMGateway
from ranker.llm.errors import BudgetExceeded, LLMError
from ranker.llm.providers.fake import FakeProvider
from ranker.llm.schemas import CandidateProfile, ProfileSeniority
from ranker.services import profiles
from ranker.services.resume_files import ResumeError, extract_resume
from ranker.settings import get_settings

RESUMES_DIR = DATA_DIR / "resumes"
GOLD_PATH = DATA_DIR / "resumes_gold.jsonl"
LABELS_AS_OF = "2026-12"  # "Present" in a resume means this month
SKILLS_F1_TARGET, YEARS_TARGET, YEARS_TOLERANCE = 0.85, 0.90, 1.0  # SPEC 12.6

Layout = Literal["text", "pdf", "pdf_two_columns"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ResumeGold(_Strict):
    id: str
    file: str
    layout: Layout
    skills: list[str]
    years_experience: float
    seniority: ProfileSeniority


class ResumeResult(_Strict):
    id: str
    layout: Layout
    error: str | None = None  # a failed parse counts as wrong, not as missing
    skills_missed: list[str]
    skills_extra: list[str]
    skills_correct: int
    years_expected: float
    years: float | None
    seniority_expected: ProfileSeniority
    seniority: ProfileSeniority | None

    @computed_field
    @property
    def years_ok(self) -> bool:
        # Rounded: 4.2 - 3.2 is a little more than 1 in floating point.
        return (
            self.years is not None
            and round(abs(self.years - self.years_expected), 6) <= YEARS_TOLERANCE
        )

    @computed_field
    @property
    def seniority_ok(self) -> bool:
        return self.seniority == self.seniority_expected


class ResumeScores(_Strict):
    resumes: int
    skills_precision: float
    skills_recall: float
    skills_f1: float
    years_within_1: float
    seniority_exact: float


class ResumeReport(_Strict):
    git_sha: str
    date: str
    dirty: bool
    mode: Literal["replay", "live"]
    provider: str
    model: str
    labels_as_of: str = LABELS_AS_OF
    max_usd: float | None
    spent_usd: float | None
    aborted: bool
    failures: int
    overall: ResumeScores
    by_source: dict[str, ResumeScores]  # "text" and "pdf"
    results: list[ResumeResult]


def load_gold(path: Path = GOLD_PATH) -> list[ResumeGold]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [ResumeGold.model_validate_json(line) for line in lines if line.strip()]


def compare(
    gold: ResumeGold, profile: CandidateProfile | None, error: str | None = None
) -> ResumeResult:
    wanted = set(gold.skills)
    found = set(profile.skills) if profile else set[str]()
    return ResumeResult(
        id=gold.id,
        layout=gold.layout,
        error=error,
        skills_missed=sorted(wanted - found),
        skills_extra=sorted(found - wanted),
        skills_correct=len(wanted & found),
        years_expected=gold.years_experience,
        years=profile.years_experience if profile else None,
        seniority_expected=gold.seniority,
        seniority=profile.seniority if profile else None,
    )


def score(results: Sequence[ResumeResult]) -> ResumeScores:
    """Micro-averaged: every skill counts the same, whichever resume it is in."""
    n = len(results)
    correct = sum(r.skills_correct for r in results)
    found = correct + sum(len(r.skills_extra) for r in results)
    wanted = correct + sum(len(r.skills_missed) for r in results)
    return ResumeScores(
        resumes=n,
        skills_precision=round(correct / found, 4) if found else 0.0,
        skills_recall=round(correct / wanted, 4) if wanted else 0.0,
        skills_f1=round(2 * correct / (found + wanted), 4) if found + wanted else 0.0,
        years_within_1=round(sum(r.years_ok for r in results) / n, 4) if n else 0.0,
        seniority_exact=round(sum(r.seniority_ok for r in results) / n, 4) if n else 0.0,
    )


async def _resume_text(path: Path) -> str:
    data = path.read_bytes()  # noqa: ASYNC240 - a small local file, before any call

    async def chunks() -> AsyncIterator[bytes]:
        yield data

    if path.suffix == ".pdf":
        return await extract_resume(path.name, chunks())
    return data.decode("utf-8")


async def _read(
    database: EvalDatabase, gateway: LLMGateway, gold: ResumeGold, folder: Path
) -> CandidateProfile:
    resume = await _resume_text(folder / gold.file)
    async with database.engine.begin() as conn:
        owner: UUID = (
            await conn.execute(text("INSERT INTO users DEFAULT VALUES RETURNING id"))
        ).scalar_one()
    generation = await profiles.begin_resume(database.engine, owner)
    if generation is None:
        raise RuntimeError("the made-up user is gone")
    draft = await profiles.parse_resume(database.engine, gateway, owner, resume, generation)
    if draft is None:
        raise RuntimeError("a newer upload replaced this one")
    return draft.profile


Answers = Mapping[str, Callable[[], CandidateProfile] | Exception]


async def run_resume_eval(
    mode: Literal["replay", "live"],
    *,
    max_usd: float | None = None,
    answers: Answers | None = None,
    gold: Sequence[ResumeGold] | None = None,
    folder: Path = RESUMES_DIR,
    database: EvalDatabase | None = None,
    provenance: Provenance | None = None,
) -> ResumeReport:
    """``answers`` (replay only) maps a resume ID to the canned reply of the model."""
    stamp = provenance or read_provenance()
    if mode == "live":
        if max_usd is None or not max_usd > 0:
            raise LiveConfigError("--max-usd must be above 0")
        live_settings(tier="fast")
    if database is None:
        async with disposable_database() as own:
            return await run_resume_eval(
                mode,
                max_usd=max_usd,
                answers=answers,
                gold=gold,
                folder=folder,
                database=own,
                provenance=stamp,
            )
    chosen = load_gold() if gold is None else list(gold)
    live = mode == "live"
    meter = SpendMeter(Decimal(str(max_usd)) if live else None)
    results: list[ResumeResult] = []
    aborted = False
    with isolated_env(database.url):
        update: dict[str, object] = {"database_url": database.url}
        if not live:
            update |= {"llm_provider": "anthropic", "llm_model_fast": "claude-haiku-5-5"}
        settings = get_settings().model_copy(update=update)
        for item in chosen:
            if live:
                inner = live_provider(settings)
            else:
                reply = (answers or {}).get(item.id, LLMError("no canned answer"))
                inner = FakeProvider(
                    {
                        "CandidateProfile": reply
                        if isinstance(reply, Exception)
                        else (lambda _messages, make=reply: make())
                    }
                )
            gateway = LLMGateway(database.engine, settings, Watched(inner, meter))
            try:
                profile = await _read(database, gateway, item, folder)
                results.append(compare(item, profile))
            except BudgetExceeded:
                aborted = True
                results.append(compare(item, None, "BudgetExceeded"))
            except (LLMError, ResumeError) as exc:
                results.append(compare(item, None, type(exc).__name__))
    groups = {
        "text": [r for r in results if r.layout == "text"],
        "pdf": [r for r in results if r.layout != "text"],
    }
    return ResumeReport(
        **stamp.model_dump(),
        mode=mode,
        provider=settings.llm_provider if live else "scripted",
        model=(
            settings.openrouter_model
            if settings.llm_provider == "openrouter"
            else settings.llm_model_fast
        )
        if live
        else "scripted",
        max_usd=max_usd if live else None,
        spent_usd=float(round(meter.spent, 6)) if live else None,
        aborted=aborted,
        failures=sum(r.error is not None for r in results),
        overall=score(results),
        by_source={name: score(rows) for name, rows in groups.items() if rows},
        results=results,
    )


def resume_summary(report: ResumeReport) -> str:
    lines = [f"mode {report.mode}, model {report.model}, commit {report.git_sha[:7]}"]
    for r in report.results:
        marks = [
            f"missed {r.skills_missed}" if r.skills_missed else "",
            f"extra {r.skills_extra}" if r.skills_extra else "",
            "" if r.years_ok else f"years {r.years}, expected {r.years_expected}",
            "" if r.seniority_ok else f"level {r.seniority}, expected {r.seniority_expected}",
            r.error or "",
        ]
        lines.append(f"{r.id} {r.layout}: " + ("; ".join(m for m in marks if m) or "all correct"))
    groups = {"all": report.overall, **report.by_source}
    lines += [f"{name}: {json.dumps(s.model_dump())}" for name, s in groups.items()]
    spent = report.spent_usd if report.spent_usd is not None else 0
    lines.append(f"failures {report.failures}, spent USD {spent}")
    return "\n".join(lines)
