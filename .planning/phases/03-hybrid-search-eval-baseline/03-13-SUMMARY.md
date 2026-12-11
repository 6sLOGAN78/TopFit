---
phase: 03-hybrid-search-eval-baseline
plan: 13
status: complete
completed: 2026-12-11
requirements: [EVAL-01, EVAL-02]
---

# 03-13 Summary: personas, frozen snapshot, pool and LLM grading

## What was done
- **Personas.** 13 personas are in `evals/data/personas.jsonl`:
  - fresher to lead
  - Bengaluru, Pune, Hyderabad, Chennai, Delhi NCR/Gurugram, Mumbai and remote-India
  - backend, frontend, full-stack, data, ML, DevOps/SRE and mobile
  - the demo query
  - 5 personas with explicit filters
- **Frozen snapshot.** 1692 active jobs as of 2026-11-22T19:32Z, embedding model `BAAI/bge-small-en-v1.5`.
  - The snapshot file itself is a release in the private eval-data repo (`snapshot-v1`).
  - The public repo holds only `snapshot.sha256` and `snapshot.meta.json`. The local copy's hash matches.
- **Local load.** The snapshot was loaded into a local eval Postgres (pgvector 0.8.7 PG18, port 55432) at alembic head 0007: 1692 rows.
- **Pool.** `ranker eval pool` takes the union of the top 20 from the lex, vec, hybrid and hybrid_signals variants. Result: 243 persona–job pairs in `evals/data/pool.jsonl` (ids only).
- **Grades.** `ranker eval grade --yes` graded all 243 pairs on a 0–3 scale into `evals/data/judgments.jsonl`. That file holds ids, grade, graded_by and rubric_version, with no job text. 0 errors, 0 pending.

## Grading
- **Model:** `anthropic/claude-haiku-5.5` via OpenRouter, recorded in `graded_by`.
  - This is a deviation: the plan named the agent model (Sonnet 5.5). The owner asked to keep LLM spend minimal and to use Haiku via OpenRouter, so Haiku is the fixed judge model for this baseline.
  - The model ran with reasoning off and its own $1 budget, separate from production.
- **Cost:** 243 calls, 0 failed, **$0.0476** (local `llm_calls`).
- **Grade distribution:**

| Grade | Pairs |
|---|---|
| 0 | 63 |
| 1 | 131 |
| 2 | 42 |
| 3 | 7 |

## Pool coverage (honest note)
- **Pairs per persona:**

| Persona | Pairs | Persona | Pairs |
|---|---|---|---|
| p01 | 35 | p08 | 8 |
| p02 | 12 | p09 | 43 |
| p03 | 1 | p10 | 39 |
| p04 | 6 | p11 | 36 |
| p05 | 3 | p12 | 2 |
| p06 | 41 | p13 | 0 |
| p07 | 17 | | |

- **Thin pools.** The personas in Pune, Chennai and Mumbai (p03, p05, p12, p13) have tiny pools. The 2026-11-22 snapshot had few jobs in those cities matching those roles and filters; the snapshot was mostly Bengaluru, remote and EU postings.
- **p13 has no judgments,** so the ranking eval skips it.
- This is an index-coverage limit, not a pooling bug. A later snapshot taken after the source expansion (02-19, 02-20, 02-21) should widen these pools.

## First ranking numbers (for context only, not the stored baseline)
`ranker eval ranking`: variant hybrid_signals, exact vector mode, 12 personas, pipeline `4a102e473046`.

| Metric | Mean | 95% CI |
|---|---|---|
| nDCG@10 | 0.562 | 0.38–0.73 |
| Recall@50 | 0.956 | |
| MRR | 0.041 | |
| P@5 | 0.167 | |
| unjudged@10 | 0 | |

- No baseline exists yet, so the CI gate was skipped.
- The stored baseline, weight tuning and blind review are plan 03-14, which has owner checkpoints.

## Not done here
- The owner's blind review of the LLM grades (03-14).
- The `EVAL_DATA_TOKEN` Actions secret. The owner still needs to add it so CI can download the private snapshot.
