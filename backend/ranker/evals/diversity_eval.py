"""Does MMR or the feedback vector hurt ranking? Frozen data, no LLM (RANK-10, RANK-09).

The rule, fixed before the first run on real data (06-04-PLAN.md, ADR 0007):

- MMR is switched on only if, at lambda 0.8 against lambda 1.0, mean nDCG@10 drops by at most
  0.02 for guests and on the personal pools, the guest gate passes against evals/baseline_v1.json,
  and mean pairwise similarity in the top 10 falls on both.
- The feedback vector stays on only if mean leave-one-out nDCG@10 drops by at most 0.02 in both
  variants: one save, and one save plus one skip.

Only point estimates decide. The intervals say how little they can be trusted. No other lambda is
measured, because picking the one that passes would make the rule meaningless.
"""

import asyncio
import json
import math
import random
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from statistics import mean
from typing import Any

import numpy as np
import yaml
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.config_loader import config_dir
from ranker.db import create_engine_from_settings
from ranker.embeddings.embedder import Embedder, build_embedder
from ranker.evals.ablation import (
    POOL_V1,
    input_rows,
    labels,
    people_v1,
    prepare,
    read,
    verified_inputs,
)
from ranker.evals.metrics import bootstrap_ci, ndcg_at_k, unjudged_rate_at_k
from ranker.evals.ranking_eval import (
    Judgment,
    Persona,
    RankingReport,
    check_gate,
    exact_config,
    load_judgments,
    run_ranking_eval,
)
from ranker.evals.snapshot import SNAPSHOT_NAME, verify_hash
from ranker.evals.tune import SEED, Grades, Pool, order
from ranker.search.config import RankingConfig, ranking_config
from ranker.services.feedback_vector import rocchio
from ranker.settings import Settings, get_settings

ROOT = Path(__file__).resolve().parents[3] / "evals"
DATA = ROOT / "data"
BASELINE = ROOT / "baseline_v1.json"  # made from the same people as POOL_V1
MMR_OFF, MMR_ON = 1.0, 0.8
MAX_DROP = 0.02
TOP = 10
METRICS = ("ndcg_at_10", "similarity_at_10", "companies_at_10", "unjudged_at_10")
type Row = dict[str, float]


@dataclass(frozen=True)
class JobFacts:
    vector: Sequence[float]
    company: str


def _num(value: float) -> float | None:
    return None if math.isnan(value) else value


def _similarity(vectors: list[Sequence[float]]) -> float:
    """Mean cosine over all pairs, or nan below two jobs."""
    if len(vectors) < 2:
        return math.nan
    unit = np.asarray(vectors, dtype=float)
    unit /= np.linalg.norm(unit, axis=1, keepdims=True)
    return float((unit @ unit.T)[np.triu_indices(len(vectors), 1)].mean())


def _row(ranked: Sequence[int], grades: Mapping[int, int], jobs: Mapping[int, JobFacts]) -> Row:
    top = ranked[:TOP]
    return {
        "ndcg_at_10": ndcg_at_k(ranked, grades, TOP),
        "similarity_at_10": _similarity([jobs[i].vector for i in top]),
        "companies_at_10": float(len({jobs[i].company for i in top})),
        "unjudged_at_10": unjudged_rate_at_k(ranked, grades, TOP),
    }


def _change(differences: list[float]) -> dict[str, float | None]:
    """Mean paired difference with a bootstrap interval over personas."""
    avg, lo, hi = bootstrap_ci(differences, seed=SEED)
    return {"mean": _num(avg), "lo": _num(lo), "hi": _num(hi)}


def _compare(off: dict[str, Row], on: dict[str, Row]) -> dict[str, Any]:
    out: dict[str, Any] = {"personas": len(off)}
    for name in METRICS:
        pairs = [(off[p][name], on[p][name]) for p in off if not math.isnan(off[p][name])]
        out[name] = {
            "off": mean(a for a, _ in pairs) if pairs else None,
            "on": mean(b for _, b in pairs) if pairs else None,
            "change": _change([b - a for a, b in pairs]),
        }
    out["per_persona"] = {
        p: {
            label: {name: _num(v) for name, v in rows[p].items()}
            for label, rows in (("off", off), ("on", on))
        }
        for p in off
    }
    return out


def _with_lambda(cfg: RankingConfig, lam: float) -> RankingConfig:
    return cfg.model_copy(
        update={"diversity": cfg.diversity.model_copy(update={"mmr_lambda": lam})}
    )


async def evaluate_mmr(
    engine: AsyncEngine,
    embedder: Embedder | None,
    settings: Settings,
    personas: list[Persona],
    judgments: list[Judgment],
    pools: dict[str, Pool],
    grades: Grades,
    *,
    as_of: datetime,
    baseline_path: Path,
) -> dict[str, Any]:
    """Lambda 1.0 against 0.8, on the production guest path and on the personal pools."""
    jobs = {
        int(r["id"]): JobFacts(json.loads(r["vec"]), r["company"] or str(r["id"]))
        for r in await input_rows(engine)
        if r["vec"]
    }
    judged: Grades = {}
    for j in judgments:
        judged.setdefault(j.persona_id, {})[j.job_id] = j.effective_grade
    raw = yaml.safe_load((config_dir() / "ranking.yaml").read_text(encoding="utf-8"))
    guest: dict[float, dict[str, Row]] = {}
    reports: dict[float, RankingReport] = {}
    with tempfile.TemporaryDirectory(prefix="ranker-diversity-") as tmp:
        for lam in (MMR_OFF, MMR_ON):
            path = Path(tmp) / f"ranking-{lam}.yaml"
            changed = {**raw, "diversity": {**raw["diversity"], "mmr_lambda": lam}}
            path.write_text(yaml.safe_dump(changed), encoding="utf-8")
            reports[lam] = await run_ranking_eval(
                engine,
                embedder,
                settings,
                personas,
                judgments,
                as_of=as_of,
                ranking_config_path=path,
            )
            guest[lam] = {
                r.id: _row(r.top_ids, judged[r.id], jobs) for r in reports[lam].per_persona
            }
    cfg = ranking_config()
    weights = cfg.weights.normalized()
    personal: dict[float, dict[str, Row]] = {}
    for lam in (MMR_OFF, MMR_ON):
        personal[lam] = {
            p: _row(
                order(pool, _with_lambda(cfg, lam), weights),
                grades[p],
                {c.id: JobFacts(c.embedding, c.company_key) for c in pool.candidates},
            )
            for p, pool in pools.items()
        }
    return {
        "lambda_off": MMR_OFF,
        "lambda_on": MMR_ON,
        "window": cfg.diversity.mmr_window,
        "guest": _compare(guest[MMR_OFF], guest[MMR_ON]),
        "personal": _compare(personal[MMR_OFF], personal[MMR_ON]),
        "gate": check_gate(reports[MMR_ON], baseline_path, MAX_DROP).as_json(),
    }


def _residual(pool: Pool, removed: set[int], vector: Sequence[float]) -> Pool:
    return replace(
        pool,
        candidates=[c for c in pool.candidates if c.id not in removed],
        feedback=tuple(vector),
    )


def evaluate_feedback(pools: dict[str, Pool], grades: Grades, cfg: RankingConfig) -> dict[str, Any]:
    """Save one relevant job, hide it, and rank the rest with and without the learned vector.

    Run without MMR, so that only one thing changes. The saves are simulated from AI grades.
    """
    cfg = _with_lambda(cfg, MMR_OFF)
    weights = cfg.weights.normalized()
    rng = random.Random(SEED)  # noqa: S311 - reproducible choice of the skipped job
    liked = {p: sorted(i for i, g in grades[p].items() if g >= 2) for p in sorted(pools)}
    eligible = [p for p, ids in liked.items() if len(ids) >= 2]
    variants: dict[str, Any] = {}
    for name, with_skip in (("save", False), ("save_and_skip", True)):
        rows: dict[str, dict[str, Any]] = {}
        without_example: list[str] = []
        for p in eligible:
            pool = pools[p]
            vectors = {c.id: c.embedding for c in pool.candidates}
            disliked = sorted(i for i, g in grades[p].items() if g == 0)
            if with_skip and not disliked:
                without_example.append(p)
                continue
            off: list[float] = []
            on: list[float] = []
            for saved in liked[p]:
                skipped = [rng.choice(disliked)] if with_skip else []
                now = pool.user.now
                vector = rocchio([(vectors[saved], now)], [(vectors[i], now) for i in skipped], now)
                removed = {saved, *skipped}
                rest = _residual(pool, removed, vector or ())
                remaining = {i: g for i, g in grades[p].items() if i not in removed}
                for scores, personal in ((off, False), (on, True)):
                    ranked = order(rest, cfg, weights, personal=personal)
                    if removed.intersection(ranked):
                        raise RuntimeError("a held-out job was ranked")
                    scores.append(ndcg_at_k(ranked, remaining, TOP))
            rows[p] = {
                "held_out": liked[p],
                "off": mean(off),
                "on": mean(on),
                "change": mean(on) - mean(off),
            }
        variants[name] = {
            "personas": len(rows),
            "trials": sum(len(r["held_out"]) for r in rows.values()),
            "skipped": without_example,
            "off": mean(r["off"] for r in rows.values()) if rows else None,
            "on": mean(r["on"] for r in rows.values()) if rows else None,
            "change": _change([r["change"] for r in rows.values()]),
            "per_persona": rows,
        }
    return {
        "evidence": "simulated",
        "weight": cfg.weights.feedback,
        "skipped": [p for p in liked if p not in eligible],
        "variants": variants,
    }


def verdict(mmr: dict[str, Any], feedback: dict[str, Any]) -> dict[str, Any]:
    """Apply the rule in the module docstring. Anything not measured fails."""

    def small_drop(change: float | None) -> bool:
        return change is not None and round(change, 12) >= -MAX_DROP

    def falls(change: float | None) -> bool:
        return change is not None and round(change, 12) < 0

    surfaces = (mmr["guest"], mmr["personal"])
    mmr_pass = (
        mmr["gate"]["gate"] == "passed"
        and all(small_drop(s["ndcg_at_10"]["change"]["mean"]) for s in surfaces)
        and all(falls(s["similarity_at_10"]["change"]["mean"]) for s in surfaces)
    )
    feedback_pass = all(small_drop(v["change"]["mean"]) for v in feedback["variants"].values())
    failed = (("RANK-10", mmr_pass), ("RANK-09", feedback_pass))
    return {
        "mmr_pass": mmr_pass,
        "feedback_pass": feedback_pass,
        "open_requirements": [name for name, passed in failed if not passed],
    }


def _f(value: float | None, signed: bool = False) -> str:
    return "n/a" if value is None else f"{value:{'+' if signed else ''}.4f}"


def _change_cells(change: dict[str, float | None]) -> str:
    interval = f"{_f(change['lo'], True)} to {_f(change['hi'], True)}"
    return f"{_f(change['mean'], True)} | {interval}"


def _blocked(title: str, report: dict[str, Any]) -> str:
    return f"# {title}\n\nblocked: {report['reason']}\n\nNothing was measured.\n"


def mmr_markdown(report: dict[str, Any]) -> str:
    title = "Diversity (MMR)"
    if report["status"] != "measured":
        return _blocked(title, report)
    mmr = report["mmr"]
    gate = mmr["gate"]
    names = {
        "ndcg_at_10": "nDCG@10",
        "similarity_at_10": "Mean pairwise similarity, top 10",
        "companies_at_10": "Distinct companies, top 10",
        "unjudged_at_10": "Share without a grade, top 10",
    }
    lines = [
        f"# {title}",
        "",
        f"MMR at lambda {mmr['lambda_on']} over the top {mmr['window']}, against no MMR. The jobs "
        "were graded by AI models, not by people. No LLM was called for this comparison.",
        "",
        f"Snapshot `{report['snapshot_sha256']}`. Intervals are 95% paired bootstrap intervals "
        "over personas. One that contains zero means no measured difference.",
    ]
    for key, heading in (
        ("guest", "Guest search (the production path)"),
        ("personal", "Personal ranking (graded jobs only)"),
    ):
        surface = mmr[key]
        lines += [
            "",
            f"## {heading}",
            "",
            f"{surface['personas']} personas.",
            "",
            "| Measure | Without | With MMR | Change | 95% interval |",
            "|---|---:|---:|---:|---:|",
        ]
        lines += [
            f"| {label} | {_f(surface[name]['off'])} | {_f(surface[name]['on'])} | "
            f"{_change_cells(surface[name]['change'])} |"
            for name, label in names.items()
        ]
        lines += [
            "",
            "| Persona | nDCG@10 without | with | Similarity without | with |",
            "|---|---:|---:|---:|---:|",
        ]
        lines += [
            f"| {p} | "
            + " | ".join(
                _f(rows[side][name])
                for name in ("ndcg_at_10", "similarity_at_10")
                for side in ("off", "on")
            )
            + " |"
            for p, rows in surface["per_persona"].items()
        ]
    drop = "n/a" if gate["drop"] is None else f"{gate['drop']:.4f}"
    lines += [
        "",
        "## Result",
        "",
        f"The rule, fixed before the run: mean nDCG@10 may drop by at most {MAX_DROP} on both "
        "surfaces, the guest gate must pass, and similarity must fall on both.",
        "",
        f"- Guest gate against `evals/baseline_v1.json`: {gate['gate']} (drop {drop})",
        f"- MMR: **{'passed' if report['mmr_pass'] else 'failed'}**",
        "",
        "How to read this:",
        "",
        "- The snapshot has no pairs above 0.97 cosine, because they were removed when it was "
        "made. It therefore cannot show the case MMR is meant for, one posting repeated by "
        "several companies.",
        "- MMR can only change similarity for a persona with more than ten results.",
        "- A job without a grade counts as irrelevant. The last row of each table shows whether "
        "MMR lifted any.",
        "- The personal pools hold only graded jobs, so real personal search can move more.",
    ]
    return "\n".join(lines) + "\n"


def feedback_markdown(report: dict[str, Any]) -> str:
    title = "Learning from saves and skips"
    if report["status"] != "measured":
        return _blocked(title, report)
    feedback = report["feedback"]
    variants = feedback["variants"]
    lines = [
        f"# {title}",
        "",
        "**The saves here are simulated from AI grades** on "
        f"{variants['save']['personas']} personas (at most six qualify). No person saved, skipped "
        "or graded anything. This can show that the feedback vector does harm, but not that users "
        "benefit. Real evidence needs click data from Phase 8.",
        "",
        "For each job graded 2 or 3, treat it as saved, build the vector from it alone, remove it, "
        "and rank the remaining graded jobs with and without the vector. The second variant also "
        "skips one job graded 0, chosen with a fixed seed. Changes are averaged per persona, then "
        f"across personas. The feature weight is {feedback['weight']}.",
        "",
        f"Snapshot `{report['snapshot_sha256']}`. Left out for having fewer than two such jobs: "
        f"{', '.join(feedback['skipped']) or 'none'}.",
        "",
        "| Variant | Personas | Trials | nDCG@10 without | with | Change | 95% interval |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    labels_ = {"save": "One save", "save_and_skip": "One save and one skip"}
    lines += [
        f"| {labels_[name]} | {v['personas']} | {v['trials']} | {_f(v['off'])} | {_f(v['on'])} | "
        f"{_change_cells(v['change'])} |"
        for name, v in variants.items()
    ]
    lines += [
        "",
        "| Persona | Trials | Change, one save | Change, save and skip |",
        "|---|---:|---:|---:|",
    ]
    lines += [
        f"| {p} | {len(row['held_out'])} | {_f(row['change'], True)} | "
        f"{_f(variants['save_and_skip']['per_persona'].get(p, {}).get('change'), True)} |"
        for p, row in variants["save"]["per_persona"].items()
    ]
    lines += [
        "",
        f"The rule, fixed before the run: the mean change may not be worse than -{MAX_DROP} in "
        "either variant.",
        "",
        f"Result: **{'passed' if report['feedback_pass'] else 'failed'}**. An interval that "
        "contains zero means no measured gain.",
    ]
    return "\n".join(lines) + "\n"


async def _measure(engine: AsyncEngine, settings: Settings) -> dict[str, Any]:
    pairs = {(r["persona_id"], r["job_id"]) for r in read(POOL_V1)}
    people = people_v1()
    grades = labels(read(DATA / "codex_grader.jsonl") + read(DATA / "ablation_grader.jsonl"), pairs)
    expected = (DATA / "ablation_inputs.sha256").read_text().strip()
    meta = json.loads((DATA / "snapshot.meta.json").read_text()) | {"input_sha256": expected}
    with exact_config():
        pools, _ = await prepare(engine, settings, meta, pairs, people)
        if {(p, c.id) for p, pool in pools.items() for c in pool.candidates} != pairs:
            raise ValueError("Frozen pool and exact retrieval disagree")
        mmr = await evaluate_mmr(
            engine,
            await asyncio.to_thread(build_embedder, settings),
            settings,
            people,
            load_judgments(DATA / "judgments.jsonl"),
            pools,
            grades,
            as_of=datetime.fromisoformat(meta["as_of"]),
            baseline_path=BASELINE,
        )
        feedback = evaluate_feedback(pools, grades, ranking_config())
    await verified_inputs(engine, expected)  # nothing changed while measuring
    return {"mmr": mmr, "feedback": feedback, **verdict(mmr, feedback)}


async def run(out: Path) -> bool:
    """Write the reports. Returns False for a blocked run, which still writes them."""
    settings = get_settings()
    engine = create_engine_from_settings(settings)
    try:
        try:
            sha = await asyncio.to_thread(
                verify_hash, DATA / SNAPSHOT_NAME, DATA / "snapshot.sha256"
            )
            await verified_inputs(engine, (DATA / "ablation_inputs.sha256").read_text().strip())
        except ValueError as exc:
            report: dict[str, Any] = {
                "status": "blocked",
                "reason": str(exc),
                "open_requirements": ["RANK-10", "RANK-09"],
            }
        else:
            measured = await _measure(engine, settings)
            report = {"status": "measured", "snapshot_sha256": sha, **measured}
    finally:
        await engine.dispose()
    pages = {
        "diversity.json": json.dumps(report, indent=2, allow_nan=False) + "\n",
        "diversity.md": mmr_markdown(report),
        "feedback.md": feedback_markdown(report),
    }
    await asyncio.to_thread(out.mkdir, parents=True, exist_ok=True)
    for name, content in pages.items():
        await asyncio.to_thread((out / name).write_text, content, encoding="utf-8")
    return report["status"] == "measured"
