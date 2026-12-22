# Phase 6: Better Results & Launch Readiness - Context

**Gathered:** 2026-12-22
**Status:** Ready for planning (planned while Phase 5 executes)

<domain>
## Phase Boundary

Richer and deduplicated index (HN), results that learn from saves/skips, pagination, job detail, about/privacy, impression tracking, and launch operations (backups, retention, load test, dependency audits).

Not here: accounts, chat tools, memory (Phase 7); evals page, admin dashboard, Prometheus/Grafana, launch proof (Phase 8).
</domain>

<decisions>
## Implementation Decisions

### Owner decisions (2026-12-22)
- **D-01:** The old Phase 6 is split into three phases (6, 7, 8). Only Phase 6 is planned in detail now.
- **D-02:** The site stays on `topfit.duckdns.org`. No domain purchase. The known risk (some ISPs block DuckDNS) is accepted; do not plan a migration.
- **D-03 (Phase 7):** No password reset. Sign-up says clearly that a forgotten password cannot be recovered. No email service.
- **D-04 (Phase 8):** The owner personally rates at least 50 items for judge calibration. AI ratings must not be presented as human.

### Carried forward
- **D-05:** Pushing to main deploys to production. No push or deploy without the owner's go-ahead.
- **D-06:** LLM spend stays minimal and inside the existing monthly cap. Backfills need an owner checkpoint with an estimated cost. No live network or real LLM calls in the default tests.
- **D-07:** No PII in logs, analytics or impressions. Account deletion must cover any new per-user data.
- **D-08:** Ranking changes ship only if the frozen-snapshot eval does not regress (existing CI gate). Report the measured effect honestly, including no gain.
- **D-09:** Remote-eligibility and scope rules in ADR 0002 apply to HN jobs too.

### Parallel-execution constraints
- **D-10:** Phase 5 is still being built. Plans must not assume the shape of its unmerged chat or memory code. The first plan is a gate: Phase 5 verified, single Alembic head recorded, and migration numbers assigned from that head.
- **D-11:** Files Phase 5 also edits (search/service.py, services/interactions.py, settings.py, .env.example, account deletion, web navigation) are re-read at execution time.

### Claude's Discretion
- Backup destination, provided it is off the VM, encrypted, and needs no card. The Azure for Students credit runs out around late February 2027 (ADR 0000), so backups must also be restorable outside Azure.
- Cursor format, page layouts, retention numbers within the storage budget.
</decisions>

<canonical_refs>
## Canonical References

- `SPEC.md` §4, §7.2–7.5 (ingest, HN, dedupe), §8 (schema), §10.3–10.4 (explanations, Rocchio, MMR), §13 (API), §14 (privacy)
- `.planning/REQUIREMENTS.md`: the 12 Phase 6 requirements
- `CLAUDE.md`: stack pins and verdicts
- `docs/decisions/0000-hosting-and-memory.md`, `0001-sources.md`, `0002-remote-eligibility-and-scope.md`, `0004-vector-search-mode.md`, `0005-guest-ranking-weights.md`
- `docs/evals/ci-gate.md`, `docs/evals/ablation.md`
- `.planning/phases/03-hybrid-search-eval-baseline/03-AUDIT.md`: latency caveats that matter for OPS-09
- `.planning/phases/05-grounded-agent-memory-mvp-launch/05-*-PLAN.md`: files Phase 5 will change
</canonical_refs>

<code_context>
## Existing Code Insights

- `backend/ranker/ingest/dedupe.py` already groups by `dedupe_key` with seniority kept and recomputes canonicals. ING-10 is gap-filling: verify promotion on expiry, and decide on cross-source near-matches.
- `backend/ranker/worker/scheduler.py` already deletes `search_logs` after 90 days. OPS-08 needs a measured budget and a size guard, not a new job.
- `backend/ranker/services/interactions.py` and migration 0012 hold saves/skips and existing feedback behaviour. RANK-09 must not double-count with it.
- `backend/ranker/tasks/` is the async queue (FND-07) for Rocchio recompute.
- `backend/ranker/ingest/sources/` holds source adapters; `backend/ranker/llm/` is the only route to an LLM.
- `backend/ranker/search/retrieval.py` is an in-memory projection that ingest drops for about 17 s (03-AUDIT.md). The load test must include that window.
- `docs/decisions/` already holds 7 ADRs.
</code_context>

<deferred>
## Deferred Ideas

- Custom domain (D-02), password reset (D-03).
</deferred>
