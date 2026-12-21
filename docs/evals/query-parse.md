# Query-parse eval (D-17)

**Purpose:** measure how well each parser turns a free-text query into filters. Three are compared:
- the rules parser (always on)
- the model fallback with Haiku
- the model fallback with Jev

The model fallback only runs when the rules leave unparsed residue.

**Measured:** 2026-12-11 (plan 03-14).

## Run it

```bash
cd backend
uv run ranker eval parse --variants rules,haiku,jev --yes   # paid calls need --yes
```

## Query set

- **53 queries** in `evals/data/parse_queries.jsonl`, written by Claude in plan 03-11.
- **Not owner-reviewed yet,** so treat the gold labels as a draft.
- **Fields scored:** city, minimum salary, work mode, seniority, plus role family (model variants only). "Exact" means all four filter fields are right.

## Results

### Run 1: production timeout (`parse_fallback_timeout_seconds = 1.2`)

| Variant | City | Salary | Work mode | Seniority | Role family | Exact | p50 ms | p95 ms | $/1k queries | Calls cancelled |
|---|---|---|---|---|---|---|---|---|---|---|
| rules | 86.8% | 96.2% | 100% | 96.2% | n/a | 79.2% | 0.4 | 0.7 | 0 | n/a |
| haiku | 86.8% | 96.2% | 100% | 96.2% | 1.9% | 79.2% | 1213 | 1216 | 0.12 | 52 of 53 |
| jev | 86.8% | 96.2% | 100% | 96.2% | 0% | 79.2% | 1208 | 1214 | 1.00 | 53 of 53 |

**Finding:** with the 1.2 s budget, almost every model call is cancelled.
- A Haiku call through OpenRouter takes about 1.2–1.8 s.
- Each cancelled call falls back to the rules result, so both model rows equal the rules row.
- **The model fallback currently adds latency and a small cost in production without improving parses.**

### Run 2: model quality (`PARSE_FALLBACK_TIMEOUT_SECONDS=8`)

| Variant | City | Salary | Work mode | Seniority | Role family | Exact | p50 ms | p95 ms | $/1k queries | Failed |
|---|---|---|---|---|---|---|---|---|---|---|
| rules (from run 1) | 86.8% | 96.2% | 100% | 96.2% | n/a | 79.2% | 0.4 | 0.7 | 0 | n/a |
| **haiku** | 96.2% | 100% | 100% | 98.1% | 90.6% | **94.3%** | 1602 | 2803 | 0.15 | 0 |
| jev | 90.6% | 98.1% | 100% | 100% | 47.2% | 88.7% | 2418 | 4077 | 0.99 | 13 invalid output |

- **Jev routing.** Jev routed to 7 different models. The largest group was 23 calls to z-ai/glm-5.4, and 2 calls went to claude-opus-5.5.
- **Cost of both runs:** about $0.13. The Jev reserve is billed on cancelled calls too.

## Interpretation

- **Haiku is a real improvement over rules.** Exact match rises from 79% to 94%. It fixes the city misses (lowercase or abbreviated names, e.g. pq23 and pq25–28) and the salary misses ("at least 10 LPA" phrasings). It also adds role family, which rules don't produce.
- **Haiku is too slow for the current budget.** Its p95 of 2.8 s is far above the 1.2 s budget.
- **Jev is worse than Haiku on every axis here,** at about 7× the cost per query.

## Decision (owner, 2026-12-12)

Raise `parse_fallback_timeout_seconds` from 1.2 to **3.0 s**. Only queries with residue the rules can't map trigger the fallback. Results are cached per normalised query, so a repeated query doesn't wait again.

## Decision input (as presented)

- **Jev stays off** (`JEV_ENABLED=false`). ADR 0006 has the measurement.
- **The fallback timeout needs an owner decision.** Options:
  - (a) raise `parse_fallback_timeout_seconds` to about 3 s. Only queries with residue pay the extra latency.
  - (b) parse asynchronously and refine the results after the first page renders.
  - (c) turn the model fallback off until Phase 4 adds caching.
  - The current setting gets the cost but not the benefit.

## Fallback share and the latency SLO

The offline rules check found the following model triggers before cache lookup.

| File | Triggers | Queries | Share |
| --- | --- | --- | --- |
| parse_queries.jsonl | 11 | 53 | 20.75% |
| personas.jsonl | 4 | 13 | 30.77% |
| queries.txt | 1 | 260 | 0.38% |
| All | 16 | 326 | 4.91% |

A fully parsed query skips the model, verified with a blocking gateway test.
A cache hit needs one indexed lookup in `llm_enrichment_cache`. The model call
on a miss has a 3 s timeout. The offline share describes original queries.
Cold k6 appends a random token and uses a fake provider, so these runs do
not measure real provider latency. The parser removes recognized posting windows
before evaluating numeric salary hints. Rechecking all 326 inputs after review
produced the same triggers and fragments.

**Confirmed by owner on 2026-12-20 (plan 03-20 checkpoint)**

SRCH-06 measures p95 for searches that require no model call. Report fallback cache misses separately using `search_logs.parse.fallback` and `parse_ms`.

See [ADR 0004](../decisions/0004-vector-search-mode.md) for the benchmark.
