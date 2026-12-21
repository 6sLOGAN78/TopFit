"""Seed a standalone *_bench source database for the local retrieval experiment."""

import argparse
import json
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
import psycopg
import yaml
from psycopg import sql

from ranker.embeddings.embedder import Embedder, FakeEmbedder, FastEmbedEmbedder
from ranker.embeddings.service import job_embedding_text, vector_literal
from ranker.ingest.skills import skills_text
from ranker.settings import get_settings
from ranker.spike import bench_clone as db

ROLES = {
    "Backend": "python java go redis postgresql fastapi django kafka docker aws spring",
    "Frontend": "javascript typescript react angular vue html css redux webpack nextjs jest",
    "Fullstack": "python java javascript typescript react angular redis postgresql docker aws",
    "Data": "python sql spark airflow kafka scala pandas numpy aws postgresql snowflake",
    "Machine Learning": (
        "python pytorch tensorflow numpy pandas sql spark docker aws keras scikit-learn"
    ),
    "DevOps": "linux docker kubernetes terraform aws azure gcp python ansible bash prometheus",
    "Mobile": "java kotlin swift android ios flutter dart react-native firebase javascript git",
    "QA": "python java selenium jest playwright cypress javascript pytest git linux sql",
}
SENTENCES = [
    "Work with product managers and designers to deliver reliable features for our customers.",
    "Review pull requests and help engineers improve code quality across the platform.",
    "Investigate performance issues and document tradeoffs in architecture and design reviews.",
    "Build automated tests and monitor deployments for errors in customer facing services.",
    "Partner with distributed teams to model business requirements and plan releases.",
    "Own the development lifecycle from the first prototype through production support.",
    "We value clear communication and experience with continuous integration and agile delivery.",
    "Maintain secure applications and improve observability across our cloud infrastructure.",
]


def generate_bases(n: int, seed: int) -> list[dict[str, Any]]:
    rng = np.random.default_rng(seed)
    config = db.ROOT / "config"
    cities = [
        x["canonical"]
        for x in yaml.safe_load((config / "cities.yaml").read_text())["cities"]
        if x["country"] == "IN"
    ]
    taxonomy = {
        x["canonical"] for x in yaml.safe_load((config / "skills.yaml").read_text())["skills"]
    }
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    rows: list[dict[str, Any]] = []
    for i in range(n):
        role = str(rng.choice(list(ROLES)))
        pool = [s for s in ROLES[role].split() if s in taxonomy]
        skills = rng.choice(
            pool, size=int(rng.integers(4, min(10, len(pool)) + 1)), replace=False
        ).tolist()
        level = str(
            rng.choice(
                ["junior", "mid", "senior", "lead", "intern", "unknown"],
                p=[0.2, 0.15, 0.2, 0.05, 0.1, 0.3],
            )
        )
        title = f"{'' if level == 'unknown' else level.title() + ' '}{role} Engineer"
        city = str(
            rng.choice(
                ["Bengaluru", "Hyderabad", "Pune", "Chennai", "Mumbai", "Gurugram"]
                if rng.random() < 0.8
                else cities
            )
        )
        if rng.random() < 0.1:
            city = "Boston"
        salary = int(rng.integers(4, 45)) * 100000 if rng.random() < 0.4 else None
        seen = today - timedelta(days=int(rng.integers(60)))
        desc = f"Join us as a {title} working with {', '.join(skills)}. " + " ".join(
            rng.choice(SENTENCES, size=int(rng.integers(24, 40)))
        )
        rows.append(
            dict(
                source="synth",
                source_job_id=str(i),
                url=f"https://example.test/{i}",
                title=title,
                company=f"Company {rng.integers(400)}",
                description_raw=desc,
                description_clean=desc,
                city=city,
                cities=[city],
                country_code="US" if city == "Boston" else "IN",
                remote_type=str(
                    rng.choice(["remote", "hybrid", "onsite", "unknown"], p=[0.2, 0.3, 0.4, 0.1])
                ),
                remote_eligibility=str(
                    rng.choice(["worldwide", "india", "apac", "us_only", "eu_only", "unknown"])
                ),
                seniority=level,
                employment_type=str(
                    rng.choice(
                        ["full_time", "contract", "internship", "part_time", "unknown"],
                        p=[0.7, 0.08, 0.07, 0.03, 0.12],
                    )
                ),
                salary_min_inr_annual=salary,
                salary_max_inr_annual=salary + 300000 if salary else None,
                salary_is_estimate=salary is not None and rng.random() < 0.25,
                skills=skills,
                skills_text=skills_text(skills),
                posted_at=None if rng.random() < 0.15 else seen,
                first_seen_at=seen,
                last_seen_at=today,
                content_hash=str(i),
                dedupe_key=str(i),
                normalizer_version="synth",
            )
        )
    return rows


def load(target: str, n: int, seed: int, embedder: Embedder) -> int:
    db.assert_bench_database(target)
    db.create_database(target)
    db.migrate(target)
    rows = generate_bases(n, seed)
    texts = [
        job_embedding_text(r["title"], r["company"], r["skills"], r["description_clean"][:500])
        for r in rows
    ]
    vectors = embedder.embed(texts)
    with psycopg.connect(db.pg_dsn(target)) as conn:
        companies = dict(
            conn.execute(
                "INSERT INTO companies(name,normalized_name) SELECT name,lower(name) "
                "FROM unnest(%s::text[]) AS t(name) RETURNING name,id",
                (sorted({r["company"] for r in rows}),),
            ).fetchall()
        )
        for r, v in zip(rows, vectors, strict=True):
            r["company_id"] = companies[r.pop("company")]
            r["embedding"] = vector_literal(v)
            r["embedding_model"] = (
                "fake" if isinstance(embedder, FakeEmbedder) else get_settings().embed_model
            )
        cols = sql.SQL(",").join(map(sql.Identifier, rows[0]))
        with conn.cursor().copy(sql.SQL("COPY jobs ({}) FROM STDIN").format(cols)) as copy:
            for row in rows:
                copy.write_row(list(row.values()))
    return len(rows)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--target-dsn", required=True)
    p.add_argument("--bases", type=int, default=2000)
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--embedder", choices=["fake", "fastembed"], default="fastembed")
    args = p.parse_args()
    db.assert_bench_database(args.target_dsn)
    start = time.monotonic()
    cfg = get_settings()
    emb = (
        FakeEmbedder()
        if args.embedder == "fake"
        else FastEmbedEmbedder(cfg.embed_model, cfg.embed_threads)
    )
    count = load(args.target_dsn, args.bases, args.seed, emb)
    print(json.dumps({"rows": count, "seconds": time.monotonic() - start}))


if __name__ == "__main__":
    main()
