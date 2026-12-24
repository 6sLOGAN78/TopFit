"""Frozen Phase 3 pools, independently judged. Offline replay unless explicitly enabled."""

import asyncio
import hashlib
import json
import math
import re
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from statistics import median
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.db import create_engine_from_settings
from ranker.embeddings.embedder import build_embedder
from ranker.evals.ranking_eval import Persona, exact_config, load_personas
from ranker.evals.snapshot import SNAPSHOT_NAME, verify_hash
from ranker.evals.tune import Grades, Pool, metrics, order, tune
from ranker.ingest.skills import extract_skills
from ranker.llm.client import LLMGateway
from ranker.llm.cost import worst_case_cost
from ranker.llm.providers.openrouter import OpenRouterProvider
from ranker.llm.rerank_schema import SYSTEM, ScoreBatch
from ranker.search.config import RankingConfig, ranking_config
from ranker.search.parse import parse_query
from ranker.search.rank import ProfileCandidate, RankUser
from ranker.search.service import SearchOptions, SearchRequest, search
from ranker.settings import Settings, get_settings

ROOT = Path(__file__).resolve().parents[3] / "evals"
DATA = ROOT / "data"
CACHE = DATA / "ablation_scores.jsonl"
# The pairs and people these reports were made from. The live set has grown since (08-04).
POOL_V1 = DATA / "pool_v1.jsonl"
LAST_PERSONA_V1 = "p13"
MODEL = "anthropic/claude-haiku-5.5"
# Target role and synthetic saved-job exemplar, fixed before tuning, independent of job IDs.
FIXTURES = {
    "p01": ("backend engineer", "Python backend API developer"),
    "p02": ("junior Python developer", "Entry level FastAPI Django developer"),
    "p03": ("senior frontend engineer", "React TypeScript web application engineer"),
    "p04": ("full stack developer", "Node.js API and React developer"),
    "p05": ("data analyst", "SQL Excel business intelligence analyst"),
    "p06": ("data engineer", "Spark and Airflow pipeline engineer"),
    "p07": ("machine learning engineer", "Natural language processing PyTorch engineer"),
    "p08": ("DevOps engineer", "AWS Kubernetes Terraform infrastructure"),
    "p09": ("site reliability engineer", "Linux observability and incident response"),
    "p10": ("junior frontend developer", "Entry level HTML CSS JavaScript developer"),
    "p11": ("lead backend engineer", "Java Spring Boot distributed microservices"),
    "p12": ("junior data scientist", "Python statistical machine learning graduate"),
}


def read(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def people_v1() -> list[Persona]:
    return [p for p in load_personas(DATA / "personas.jsonl") if p.id <= LAST_PERSONA_V1]


def labels(rows: list[dict[str, Any]], expected: set[tuple[str, int]]) -> Grades:
    grades: Grades = defaultdict(dict)
    for row in rows:
        key = (row["persona_id"], row["job_id"])
        g = row.get("human_grade")
        if g is None:
            if row.get("graded_by") != "openai/codex" or row.get("blind_to") != MODEL:
                raise ValueError("Independent human or blind Codex labels required")
            g = row["grade"]
        if (
            row["rubric_version"] != "grade-v1"
            or type(g) is not int
            or g not in range(4)
            or key not in expected
            or key[1] in grades[key[0]]
        ):
            raise ValueError("Invalid or duplicate grade")
        grades[key[0]][key[1]] = g
    missing = expected - {(k, i) for k in grades for i in grades[k]}
    if missing:
        raise ValueError(f"Missing independent labels: {sorted(missing)}")
    return grades


def compare(
    pools: dict[str, Pool], grades: Grades, scores: Grades, cfg: RankingConfig, fit: dict[str, Any]
) -> dict[str, Any]:
    results: dict[str, dict[str, list[int]]] = defaultdict(dict)
    for p, pool in pools.items():
        if set(grades[p]) != set(scores.get(p, {})):
            raise ValueError(f"Missing or unexpected scores for {p}")
        w = fit["folds"][p]["weights"]
        results["lexical"][p] = pool.lexical
        results["vector"][p] = pool.vector
        results["hybrid"][p] = pool.hybrid
        results["features"][p] = order(pool, cfg, cfg.weights.normalized())
        results["tuned"][p] = order(pool, cfg, w)
        results["+ rerank"][p] = order(pool, cfg, w, scores[p])
        results["+ personalisation"][p] = order(pool, cfg, w, scores[p], True)
    return {name: metrics(orders, grades) for name, orders in results.items()}


async def input_rows(engine: AsyncEngine) -> list[dict[str, Any]]:
    """Project all active candidates, including lexical and hard-filter inputs."""
    async with engine.connect() as conn:
        await conn.execute(text("SET LOCAL TIME ZONE 'UTC'"))
        rows = (
            (
                await conn.execute(
                    text("""
            SELECT j.id,j.title,c.normalized_name AS company,j.skills,j.city,j.cities,
              j.remote_type,j.seniority,j.salary_max_inr_annual AS salary,
              coalesce(j.posted_at,j.first_seen_at) AS posted,j.embedding::text AS vec,
              j.tsv::text AS lexical, j.skills_tsv::text AS skill_terms,
              j.salary_min_inr_annual, j.salary_is_estimate, j.country_code,
              j.remote_eligibility, j.employment_type, j.posted_at, j.first_seen_at
            FROM jobs j LEFT JOIN companies c ON j.company_id=c.id
            WHERE j.status='active' AND j.canonical_job_id IS NULL ORDER BY j.id
        """)
                )
            )
            .mappings()
            .all()
        )
    return [dict(row) for row in rows]


def input_digest(rows: list[dict[str, Any]]) -> str:
    digest = hashlib.sha256()
    for row in rows:
        digest.update(json.dumps(row, sort_keys=True, default=str, separators=(",", ":")).encode())
        digest.update(b"\n")
    return digest.hexdigest()


async def verified_inputs(engine: AsyncEngine, expected: str) -> list[dict[str, Any]]:
    rows = await input_rows(engine)
    if input_digest(rows) != expected:
        raise ValueError("Evaluation inputs differ from the verified frozen snapshot")
    return rows


async def prepare(
    engine: AsyncEngine,
    settings: Settings,
    meta: dict[str, Any],
    pairs: set[tuple[str, int]],
    people: list[Persona],
) -> tuple[dict[str, Pool], dict[int, dict[str, Any]]]:
    if settings.embedder != "fastembed" or settings.embed_model != meta["embed_model"]:
        raise ValueError("Frozen BGE model required")
    rows = await verified_inputs(engine, meta["input_sha256"])
    embedder = build_embedder(settings)
    if len(rows) != meta["rows"]:
        raise ValueError("Unexpected active snapshot size")
    wanted = {i for _, i in pairs}
    jobs = {int(r["id"]): dict(r) for r in rows if r["id"] in wanted}
    if jobs.keys() != wanted:
        raise ValueError("Missing snapshot jobs")
    titles = embedder.embed([row["title"] for row in jobs.values()])
    vectors = dict(zip(jobs, titles, strict=True))
    when = datetime.fromisoformat(meta["as_of"])
    pools: dict[str, Pool] = {}
    for persona in people:
        p = persona.id
        allowed = {i for k, i in pairs if k == p}
        if not allowed:
            continue
        req = SearchRequest(q=persona.query, filters=persona.explicit_filters, auto_filters=True)
        parsed = await parse_query(
            persona.query,
            persona.explicit_filters,
            True,
            engine=None,
            gateway=None,
            parse_model="haiku",
            settings=settings,
        )
        f = parsed.filters
        query, role, feedback = embedder.embed([parsed.embed_text, *FIXTURES[p]])
        user = RankUser(
            now=when,
            query_vector=query,
            role_vectors=[role],
            skills=parsed.skills,
            seniority=f.seniority,
            cities=f.cities,
            remote_types=["remote"] if f.remote_ok else f.work_modes,
            min_salary_inr_annual=f.min_salary_lpa * 100000 if f.min_salary_lpa else None,
        )
        lists: list[list[int]] = []
        for leg in ("lex", "vec", "both"):
            resp = await search(
                engine,
                embedder,
                None,
                settings,
                req,
                options=SearchOptions(
                    legs=leg, apply_signals=False, log=False, now=when, page_size=100
                ),
            )
            lists.append([j.id for j in resp.items])
        lex, _, hybrid = lists
        ranks = {i: n for n, i in enumerate(lex, 1)}
        candidates: list[ProfileCandidate] = []
        for i in hybrid:
            if i not in allowed:
                continue
            j = jobs[i]
            candidates.append(
                ProfileCandidate(
                    i,
                    j["company"] or str(i),
                    j["posted"],
                    lex_rank=ranks.get(i),
                    embedding=json.loads(j["vec"]),
                    title_embedding=vectors[i],
                    skills=j["skills"] or (),
                    title_skills=extract_skills(j["title"]),
                    seniority=j["seniority"],
                    cities=j["cities"] or ([j["city"]] if j["city"] else []),
                    remote_type=j["remote_type"],
                    salary_max_inr_annual=j["salary"],
                )
            )
        if not candidates:
            raise ValueError(f"No matching hybrid jobs for {p}")
        pools[p] = Pool(
            candidates, user, tuple(feedback), *[[i for i in ids if i in allowed] for ids in lists]
        )
    return pools, jobs


# Emit only tokens from fixed vocabularies. Do not forward arbitrary database fields.
TITLE_WORDS = frozenset(
    """
senior sr junior staff principal lead ii iii software engineer engineering manager developer
security backend back end front frontend sdk fullstack full stack api cloud systems
site reliability sre devops data scientist analyst analytics architect python java machine
learning ai ml nlp automation platform application applications director operations linux
release infrastructure technical product financial test intern incident response sales
network distributed storage performance support hardware automation embedded container
consultant solutions database databases framework tools manufacturing deployed research
design partner marketing fraud recruiting mobile web architect integration services
""".split()
)
SKILLS = frozenset(
    """
python sql java go ruby javascript react typescript html css nodejs fastapi django
spring spring-boot microservices aws azure kubernetes terraform docker linux sre devops
observability pagerduty spark pyspark airflow pytorch nlp machine-learning statistics
excel power-bi prometheus grafana distributed-systems rest-api postgresql mysql kafka
""".split()
)
CITIES = frozenset(
    ["Bengaluru", "Hyderabad", "Pune", "Gurugram", "Delhi", "Noida", "Mumbai", "Chennai"]
)


def redact(job: dict[str, Any]) -> dict[str, Any]:
    title = " ".join(w for w in re.findall("[a-z]+", job["title"].lower()) if w in TITLE_WORDS)
    return dict(
        job_id=job["id"],
        title=title[:96],
        skills=sorted(SKILLS.intersection(job["skills"] or []))[:12],
        location="remote"
        if job["remote_type"] == "remote"
        else job["city"]
        if job["city"] in CITIES
        else "unknown",
    )


def requests(
    pools: dict[str, Pool], jobs: dict[int, dict[str, Any]]
) -> dict[str, tuple[str, list[int], str]]:
    batches: dict[str, tuple[str, list[int], str]] = {}
    for p, pool in pools.items():
        user = pool.user
        seeker = dict(
            role=FIXTURES[p][0],
            skills=sorted(SKILLS.intersection(user.skills)),
            cities=sorted(CITIES.intersection(user.cities)),
            remote="remote" in user.remote_types,
            levels=list(user.seniority),
            salary=user.min_salary_inr_annual,
        )
        ids = sorted(pool.hybrid)
        for start in range(0, len(ids), 20):
            group = ids[start : start + 20]
            body = json.dumps(
                dict(seeker=seeker, jobs=[redact(jobs[i]) for i in group]), separators=(",", ":")
            )
            key = hashlib.sha256((MODEL + SYSTEM + body).encode()).hexdigest()
            batches[key] = (p, group, body)
    return batches


def check_budget(calls: int, spent: Decimal, body: str) -> int:
    bound = len(body.encode()) + len(SYSTEM) + 2048
    ceiling = worst_case_cost(MODEL, est_input_tokens=bound, max_tokens=768)
    if calls >= 24 or ceiling > Decimal("0.02") or spent + ceiling > Decimal("0.50"):
        raise ValueError("Ablation call or cost cap reached")
    return bound


async def collect(
    engine: AsyncEngine, settings: Settings, batches: dict[str, tuple[str, list[int], str]]
) -> None:
    provider = OpenRouterProvider(
        settings.openrouter_api_key, settings.llm_timeout_seconds, retries=0
    )
    if not provider.available():
        raise ValueError("Live mode requires an OpenRouter key")
    gateway = LLMGateway(
        engine,
        settings.model_copy(update={"llm_provider": "openrouter", "openrouter_model": MODEL}),
        provider,
    )
    async with engine.begin() as conn:
        # Serialize live runs. Gateway commits a durable reservation BEFORE each request.
        await conn.execute(text("SELECT pg_advisory_xact_lock(41020261122)"))
        done: set[str] = {r["key"] for r in read(CACHE)} if CACHE.exists() else set()
        for key, (_, ids, body) in batches.items():
            if key in done:
                continue
            calls, spent = (
                await conn.execute(
                    text(
                        "SELECT count(*),coalesce(sum(cost_usd),0) FROM llm_calls "
                        "WHERE purpose LIKE 'ablation4:%'"
                    )
                )
            ).one()
            bound = check_budget(calls, spent, body)
            purpose = f"ablation4:{calls}"
            batch = await gateway.structured(
                purpose=purpose,
                tier="fast",
                schema=ScoreBatch,
                system=SYSTEM,
                messages=[{"role": "user", "content": body}],
                max_tokens=768,
                est_input_tokens=bound,
                private=False,
            )
            scores = batch.checked(ids)
            latency, cost = (
                await conn.execute(
                    text(
                        "SELECT latency_ms,cost_usd FROM llm_calls "
                        "WHERE purpose=:purpose AND success AND model=:model"
                    ),
                    dict(purpose=purpose, model=MODEL),
                )
            ).one()
            with CACHE.open("a") as f:
                print(
                    json.dumps(
                        dict(key=key, model=MODEL, scores=scores, ms=latency, usd=str(cost))
                    ),
                    file=f,
                )


def replay(batches: dict[str, tuple[str, list[int], str]]) -> tuple[Grades, dict[str, Any]]:
    data = {r["key"]: r for r in read(CACHE)} if CACHE.exists() else {}
    scores: Grades = defaultdict(dict)
    times: list[int] = []
    costs: list[Decimal] = []
    missing = [(p, ids) for k, (p, ids, _) in batches.items() if k not in data]
    if missing:
        raise ValueError(f"Missing cached rerank scores for {missing}")
    for k, (p, ids, _) in batches.items():
        item = data[k]
        values = {int(i): s for i, s in item["scores"].items()}
        if (
            item["model"] != MODEL
            or set(values) != set(ids)
            or any(type(v) is not int or v not in range(4) for v in values.values())
        ):
            raise ValueError("Invalid cached scores")
        scores[p].update(values)
        times.append(item["ms"])
        costs.append(Decimal(item["usd"]))
    return scores, dict(
        model=MODEL,
        calls=len(times),
        median_ms=median(times),
        p95_ms=sorted(times)[math.ceil(len(times) * 0.95) - 1],
        max_ms=max(times),
        over_2800_ms=sum(t > 2800 for t in times),
        usd=str(sum(costs)),
    )


def markdown(report: dict[str, Any]) -> str:
    usage = report["usage"]
    lines = [
        "# Independent pooled ablation",
        "",
        f"Snapshot `{report['snapshot']['sha256']}`",
        f"Loaded ranking inputs `{report['snapshot']['input_sha256']}`",
        f"{report['pairs']} blind Codex grades across {len(report['folds'])} personas. "
        f"Skipped {', '.join(report['skipped'])} without pooled jobs.",
        "",
        "| Stage | nDCG@10 | 95% bootstrap interval | Recall@50 |",
        "|---|---:|---:|---:|",
    ]
    for name, row in report["rows"].items():
        lo, hi = row["ci"]
        recall = "n/a" if row["recall"] is None else f"{row['recall']:.4f}"
        lines.append(f"| {name} | {row['ndcg']:.4f} | {lo:.4f} to {hi:.4f} | {recall} |")
    lines.extend(
        [
            "",
            f"Persona count for recall is {report['held_out']['recall_n']}.",
            f"Haiku used {usage['calls']} calls. Median {usage['median_ms']} ms, "
            f"p95 {usage['p95_ms']} ms, total USD {usage['usd']}.",
            f"{usage['over_2800_ms']} batches exceeded the optional 2.8 s production deadline.",
            f"Exact grade agreement with Codex was {report['exact_agreement']:.3f}.",
            f"Jev comparison skipped. {report['jev']}",
            "",
            "| Test persona | Test pairs | Training personas | Selected trial |",
            "|---|---:|---:|---:|",
        ]
    )
    for p, fold in report["folds"].items():
        lines.append(f"| {p} | {fold['test_pairs']} | {len(fold['train'])} | {fold['choice']} |")
    return "\n".join(lines) + "\n"


async def run(out: Path, *, ablate: bool, live: bool = False) -> None:
    settings = get_settings()
    meta = json.loads((DATA / "snapshot.meta.json").read_text())
    if meta["sha256"] != (DATA / "snapshot.sha256").read_text().split()[0]:
        raise ValueError("Snapshot metadata does not match manifest")
    if (DATA / SNAPSHOT_NAME).exists():
        await asyncio.to_thread(verify_hash, DATA / SNAPSHOT_NAME, DATA / "snapshot.sha256")
    meta["input_sha256"] = (DATA / "ablation_inputs.sha256").read_text().strip()
    pairs = {(r["persona_id"], r["job_id"]) for r in read(POOL_V1)}
    people = people_v1()
    grades = labels(read(DATA / "codex_grader.jsonl") + read(DATA / "ablation_grader.jsonl"), pairs)
    engine = create_engine_from_settings(settings)
    try:
        with exact_config():
            cfg = ranking_config()
            pools, jobs = await prepare(engine, settings, meta, pairs, people)
            if {(p, i) for p, v in pools.items() for i in v.hybrid} != pairs:
                raise ValueError("Frozen pool and exact retrieval disagree")
            # Retrieval reads over separate connections. Catch drift during preparation.
            await verified_inputs(engine, meta["input_sha256"])
            fit = tune(pools, grades, cfg)
            report = dict(
                snapshot=meta,
                pairs=len(pairs),
                skipped=[p.id for p in people if p.id not in pools],
                **fit,
            )
            await asyncio.to_thread(out.mkdir, parents=True, exist_ok=True)
            if not ablate:
                # JSON is a YAML subset. Keep refit weights separate from guest deployment.
                (out / "personalised.yaml").write_text(
                    json.dumps(
                        dict(version=1, seed=fit["seed"], weights=fit["refit_weights"]), indent=2
                    )
                    + "\n"
                )
                (out / "tuning.json").write_text(json.dumps(report, indent=2) + "\n")
                return
            batches = requests(pools, jobs)
            if live:
                await collect(engine, settings, batches)
            scores, usage = replay(batches)
            report.update(
                rows=compare(pools, grades, scores, cfg, fit),
                usage=usage,
                exact_agreement=sum(scores[p][i] == grades[p][i] for p, i in pairs) / len(pairs),
                jev="Classifier entitlement, pinned model and pricing remain unverified.",
            )
            (out / "ablation.json").write_text(json.dumps(report, indent=2) + "\n")
            (out / "ablation.md").write_text(markdown(report))
    finally:
        await engine.dispose()
