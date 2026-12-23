"""Synthetic reranking probe. No database or network access without --live."""

import argparse
import asyncio
import json
import math
import statistics
import time
import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from ranker.db import create_engine_from_settings
from ranker.llm.client import LLMGateway
from ranker.llm.cost import worst_case_cost
from ranker.llm.errors import LLMError
from ranker.llm.providers.openrouter import OpenRouterProvider
from ranker.llm.rerank_schema import SYSTEM, ScoreBatch
from ranker.settings import get_settings

MODEL = "anthropic/claude-haiku-5.5"
MAX_OUT = 768
SIZES = (5, 10, 20)
ROLES = (
    "Python backend engineer, FastAPI and Postgres",
    "Sales lead, field operations",
    "Java platform engineer, distributed systems",
    "Data analyst, SQL and Python",
    "React web engineer, TypeScript",
)


def prompt(size: int, trial: int) -> str:
    jobs = [
        {
            "job_id": i + 1,
            "description": ROLES[(i + trial) % len(ROLES)],
            "city": ("Pune", "Bengaluru")[i % 2],
            "years": i % 7,
        }
        for i in range(size)
    ]
    return json.dumps(
        {"seeker": "Python backend engineer, 4 years, Bengaluru, FastAPI SQL", "jobs": jobs},
        separators=(",", ":"),
    )


def bound(size: int) -> int:
    # ASCII byte bound plus ample schema and formatting allowance.
    return len(prompt(size, 0)) + len(SYSTEM) + 2048


def plan(
    samples: int, *, live: bool = False, max_calls: int = 0, max_usd: Decimal = Decimal(0)
) -> dict[str, Any]:
    if not 1 <= samples <= 20:
        raise ValueError("Use 1 to 20 samples per size")
    sizes = [20, *SIZES * samples]
    ceiling = sum(
        worst_case_cost(MODEL, est_input_tokens=bound(n), max_tokens=MAX_OUT) for n in sizes
    )
    if live and (max_calls < len(sizes) or not max_usd.is_finite() or ceiling > max_usd):
        raise ValueError("Explicit call and USD limits must cover the entire benchmark")
    return {
        "model": MODEL,
        "calls": len(sizes),
        "estimated_ceiling_usd": str(ceiling),
        "live": live,
    }


async def run(engine: AsyncEngine, gateway: LLMGateway, samples: int) -> list[dict[str, Any]]:
    plan(samples)
    rows: list[dict[str, Any]] = []
    tag = "bench_" + uuid.uuid4().hex[:12]
    for i, n in enumerate([20, *SIZES * samples]):
        purpose = f"{tag}_{i}"
        content = prompt(n, i // 3)
        start = time.perf_counter()
        error = None
        try:
            batch = await gateway.structured(
                purpose=purpose,
                tier="fast",
                schema=ScoreBatch,
                system=SYSTEM,
                messages=[{"role": "user", "content": content}],
                max_tokens=MAX_OUT,
                est_input_tokens=bound(n),
                private=False,
            )
            batch.checked(list(range(1, n + 1)))
        except (LLMError, ValueError) as exc:
            error = type(exc).__name__
        elapsed = (time.perf_counter() - start) * 1000
        async with engine.connect() as conn:
            usage = (
                (
                    await conn.execute(
                        text(
                            "SELECT model,input_tokens,output_tokens,cost_usd "
                            "FROM llm_calls WHERE purpose=:p"
                        ),
                        {"p": purpose},
                    )
                )
                .mappings()
                .one_or_none()
            )
        rows.append(
            {
                "size": n,
                "warmup": i == 0,
                "ms": round(elapsed, 2),
                "error": error,
                **dict(usage or {}),
            }
        )
        if usage is None or error in {"LLMAuthError", "BudgetExceeded"}:
            break
    return rows


def summarize(rows: list[dict[str, Any]], overhead: float) -> dict[str, Any]:
    result: dict[str, Any] = {"warmup": rows[0], "available_ms": 3000 - overhead}
    for n in SIZES:
        group = [r for r in rows if r["size"] == n and not r["warmup"]]
        ms = sorted(r["ms"] for r in group if not r["error"])
        result[str(n)] = {
            "successes": len(ms),
            "failures": len(group) - len(ms),
            "p50_ms": statistics.median(ms) if ms else None,
            "p95_ms": ms[math.ceil(len(ms) * 0.95) - 1] if ms else None,
            "jobs_per_second": round(n * len(ms) * 1000 / sum(r["ms"] for r in group), 2)
            if ms
            else None,
        }
    return result


async def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--live", action="store_true")
    p.add_argument("--samples", type=int, default=5)
    p.add_argument("--max-calls", type=int, default=0)
    p.add_argument("--max-usd", type=Decimal, default=Decimal(0))
    p.add_argument(
        "--non-model-ms", type=float, default=55.74, help="Phase 3 loaded HTTP p95 by default"
    )
    args = p.parse_args()
    spec = plan(args.samples, live=args.live, max_calls=args.max_calls, max_usd=args.max_usd)
    if not args.live:
        print(json.dumps(spec))
        return
    settings = get_settings().model_copy(
        update={"llm_provider": "openrouter", "openrouter_model": MODEL}
    )
    provider = OpenRouterProvider(
        settings.openrouter_api_key, settings.llm_timeout_seconds, retries=0
    )
    if not provider.available():
        p.error("OPENROUTER_API_KEY required")
    engine = create_engine_from_settings(settings)
    try:
        rows = await run(engine, LLMGateway(engine, settings, provider), args.samples)
        print(
            json.dumps(
                {**spec, "results": rows, "summary": summarize(rows, args.non_model_ms)},
                default=str,
            )
        )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
