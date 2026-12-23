# Phase 6 research: better results and launch readiness

**Date:** 2026-12-22. **Code read at:** `6917e62` (before Phase 5 lands). Line numbers will drift; 06-00 re-checks the files Phase 5 changes.
**Paths** are under `backend/ranker/` unless stated.

## 1. What exists and what is missing

| Req | Exists | Real gap |
|---|---|---|
| ING-03 | Source plugin contract (`ingest/sources/base.py`), "hn" display name (`search/service.py` SOURCE_DISPLAY_NAMES), gateway, `llm_enrichment_cache` keyed by (content_hash, purpose, prompt_version) in migration 0003 | No HN adapter or extraction |
| ING-10 | Exact-key grouping across all sources (`ingest/dedupe.py`); key keeps seniority (`ingest/hashing.py` `dedupe_key`); promotion tested only when `recompute_dedupe` is called by hand (`tests/test_dedupe.py` `test_canonical_and_promotion`) | **Bugs:** three expiry paths never recompute groups, so a duplicate stays hidden after its canonical expires: the scheduled TTL sweep (`tasks/handlers.py` `make_expire_ttl_handler`), board drops (`ingest/boards.py` `run_board_maintenance`), and `reactivate_run` (`ingest/expiry.py`). Also `apply_enrichment` (`ingest/enrich.py`) changes seniority but leaves the old key. No duplicate report exists |
| SRCH-08 | **Mostly built.** Signed cursor {search log ID, offset} over the stored `ranked_ids` (`search/service.py` `_make_cursor`, `_cursor_page`); 24 h life; owner, surface and profile checks; three tests (`tests/test_search_cursor.py`); "Load more" in both lists | Untested against re-ranking, ingest or dedupe changes; a page whose jobs are all filtered out comes back empty; the UI has no recovery from an expired cursor |
| RANK-09 | `user_profiles.feedback_vector` and `feedback_version` columns (0010), a `feedback` feature at weight 0.05 and `RankUser.feedback_vector` (`search/rank.py`), never filled | No computation, no task, no "unskip", no unsave control in the UI |
| RANK-10 | Company cap (`rank.py` `apply_company_cap`) | No MMR |
| UI-10 | `fit_label`, reasons and contributions stored per result in `search_logs.results[].evidence` | No endpoint or page |
| UI-11 | None | Both pages |
| UI-15 | `interactions.action` allows `impression` (0012) but has no dedupe or batching. No UI code sends `click` or `apply_click` | Batched endpoint, observer, click events (CTR needs a numerator) |
| SEC-08 | None | Both audits, and **they fail today** (section 9) |
| OPS-07 | None | All |
| OPS-08 | Daily prune at 90 days (`worker/scheduler.py` `prune_search_state`) | No measured budget |
| OPS-09 | `bench/` harness; local p95 55.74 ms at 20 rps on 46,000 synthetic jobs (03-21) | Not run on the target VM size, not measured during ingest writes, and predates personal ranking and MMR |

## 2. HN "Who is hiring"

Measured live on 2026-12-22, no LLM used:

- `GET https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring` returns "Who is hiring?" **and** "Who wants to be hired?" stories. Filter on the title.
- `GET https://hn.algolia.com/api/v1/items/{id}` returns the whole comment tree in one response (about 430 KB). `children` are the top-level comments, each with `id`, `text` (HTML), `author`, `created_at`.

| Thread | Top-level comments | Characters | Median / p95 / max | Mention "remote" | Mention India | No link |
|---|---:|---:|---|---:|---:|---:|
| 2026-12-01 (50716606) | 228 | 264,152 | 1,062 / 2,155 / 3,361 | 135 | 12 | 38 |
| 2026-11-02 (50338728) | 231 | 256,586 | 985 / 2,286 / 4,410 | 128 | 6 | 34 |

Half the comments arrive within about 1.5 days, but the last ones 15 days after the thread date.

**Rate limit: unverified.** The API page renders client-side and the repository README gives no limit. We make about 3 calls a day.

Design:

1. **One comment per LLM call**, not the batches of 10 in SPEC 7.3. A hostile comment then cannot change another comment's result, and the cache key is simple. The extra cost is a few cents.
2. **Cache** in `llm_enrichment_cache` with `content_hash = "<comment id>:<sha256 of text>"`, `purpose = "hn_extract"`. No migration.
3. **Several roles per comment** become several jobs. `source_job_id = "<comment id>-<8 hex of sha1(title|location)>"`. Cap of 8 roles.
4. **Untrusted text.** Typed output only. Company and title words must occur in the comment, and salary text must occur verbatim, or the role is dropped. The model never supplies a URL or a description.
5. **No usable apply URL:** index it anyway. `jobs.url` is always the comment permalink `https://news.ycombinator.com/item?id=<id>`, which always works, gives attribution, and holds the poster's own apply instructions. 38 of 228 comments have no link and would otherwise be lost. A model-supplied link would be a phishing route.
6. **Eligibility (D-09):** region and location text go through `normalize_job`, so ADR 0002 applies unchanged. On-site jobs outside India are dropped and US-only remote jobs are stored as `us_only`.
7. **Expiry:** 45 days after the *thread* date needs its own field, since `_expire_ttl` uses `posted_at`. Add an optional `RawJob.expires_at`, stored in the existing `jobs.expires_at` column. Once `expires_at` decides expiry, changing `ttl_days` does not affect rows that already have it. `posted_at` stays the comment time. All threads younger than 45 days are read daily (at most two), and `unseen_days: 7` removes deleted comments.
8. **Switch:** `HN_ENABLED=false` by default, so a deploy cannot start spending.

**Backfill cost estimate** (Haiku 5.5 at $0.10 in / $0.50 out per MTok, `config/llm_prices.yaml`; 3 characters per token; 900 prompt tokens per call; about 250 output tokens):

| | Input | Output | Cost |
|---|---:|---:|---:|
| One thread, 228 calls | ~293k | ~57k | ~$0.06 |
| Every call at the 1,500-token output cap | ~293k | 342k | ~$0.20 |
| Follow-on `enrich_job` calls, ~300 jobs | ~450k | ~30k | ~$0.06 |

Up to two threads can be in the window, so expect $0.15–0.25. Ask for a **$0.50** ceiling. These are estimates; the CLI prints a fresh one from the live thread before any call.

## 3. Dedupe

- ING-10 overrides SPEC 7.5: the seniority *value* stays in the key and only level words leave the title. No change.
- **Canonical choice:** newest, then longest description. A late HN comment would beat the employer's own listing, so HN ranks last within a group.
- **Remaining cross-source gap.** Two listings of one job stay separate when any key part differs: company spelling beyond `normalize_company_name`; title words or their order; seniority known in one and `unknown` in the other; primary city differs, or one says a city and the other only "remote".
- **Decision: no fuzzy merge in this phase.** A false merge hides a real job, while a miss shows it twice. A rule that treats "unknown" as a wildcard would also join a junior and a senior role through a third listing. Only the enrichment key bug is fixed.
- **Measuring false merges:** for every merged pair, compute description similarity (5-word shingle Jaccard) and flag pairs below 0.2 for review; report the flagged share per source pair with its count. Truncated descriptions make this a screening signal, not a precision figure. A hand-written fixture of must-merge and must-not-merge pairs is the hard gate.
- **Measuring misses:** same company, different source, trigram title similarity ≥ 0.6, different key. The frozen snapshot holds only canonical rows, so what it finds there is exactly the residual gap.
- Production on 2026-12-11: 376 grouped duplicates, but only 35 groups spanned more than one source (ADR 0001). Most merges are **within** one source, so false-merge checks must cover those too.

## 4. Rocchio

Existing feedback (`services/interactions.py`, `services/preferences.py`, `search/rank.py`):

- Saved and skipped jobs are removed from personal results.
- Skips for `too_senior`, `wrong_location` and `wrong_stack` build avoid sets, which set the `feedback` feature to 0 for matching jobs.

Decisions:

| Point | Choice |
|---|---|
| Where it acts | **Scoring only**, as the existing `feedback` feature (weight 0.05). The retrieval vector stays the query or profile embedding |
| Formula | `normalize(0.6 · wmean(saved) − 0.3 · wmean(skipped))`, newest 50 of each, weight `0.97^days` |
| Deviation from SPEC 10.4 | The profile vector u₀ is left out. On the feed, `sem` already scores it (`search/service.py:402`), so it would count twice. On a typed search `sem` scores the query instead, so there it is not double counting; u₀ is left out because `feedback` would become a profile-similarity signal, no longer neutral before any save or skip |
| Which skips | Only `not_interested`. The three attribute reasons act through avoid sets, and `job_closed` says nothing about taste. Limit: an attribute skip on a job with an unknown level, no city or no skills records nothing (`services/interactions.py` `observed`), so it only hides that job |
| Undo | Computed from `job_state` (current state), never the event log, so an undo leaves no trace. Needs a new `unskip` action |
| Decay over time | Ageing multiplies every weight equally, so a weighted mean does not change between recomputes. No refresh job is needed |
| Thumbs | Not used: no UI sends them and there is no undo |

**Debounce without lost updates.** `enqueue` ignores a duplicate key while a task is *queued or running*, so a key per user would drop an event that lands while the task runs. Instead use key `feedback:<user>:<feedback_version>`, a 30 s delay, and a handler that exits if the stored vector already covers the version in its own payload. Recomputes are then at least 30 s apart, and the last event always counts.

**Queue delay.** `tasks/consumer.py` runs one task at a time, so an ingest run or thousands of enrichment calls can hold up feedback for a long time. Add a second consumer lane for user-facing kinds.

**Offline evaluation.** Real interaction data is close to nil. The current "+ personalisation" ablation row uses invented exemplar text. Replace it as evidence with leave-one-out: for each persona with at least two jobs graded ≥ 2, treat one as saved, remove it from the pool, and compare nDCG@10 on the rest with and without the vector. Only six personas have any such job. Label it "simulated from AI grades". It can show harm; it cannot prove users benefit.

## 5. MMR

- Order: score → LLM rerank of the top 20 (off by default) → blend → **MMR over the top 50** → company cap → store. The cap runs last so its guarantee holds.
- `mmr = λ · score_scaled − (1 − λ) · max cosine to jobs already chosen`, with scores min-max scaled within the window. λ = 1 means off.
- Guest search needs embeddings at hydration (`PERSONAL_HYDRATE_SQL` already returns them).
- nDCG does not reward diversity, so MMR may lower it. **Ships on only if** the nDCG@10 drop is ≤ 0.02 on both the guest gate and the personal pools, **and** mean pairwise similarity in the top 10 falls. `evals/baseline.json` is not edited, so small drops cannot build up.
- If it fails, λ stays 1.0, and RANK-10 and roadmap criterion 2 stay open for the owner to decide.

## 6. Pagination contract

The first request ranks once and stores the whole order. Every later page is a slice of that stored list. So a new index generation, a config change, MMR, the cap, the rerank or a new feedback vector cannot move a job between pages. No page calls the LLM.

- Between pages a job can only **disappear** (closed, saved, skipped). It is never replaced, and offsets do not shift.
- The list ends at the pool: 100 for guests, 50 with a profile.
- An edited profile, 24 hours, a deleted log or another user makes the cursor invalid (422). The UI offers a refresh.
- The log size guard (OPS-08) must never delete logs younger than 7 days.
- SPEC 13.3's `limit` parameter is not in SRCH-08 and is not planned.

## 7. Job page

- `description_clean` is already tag-stripped (`ingest/normalize/html.py`). Render it as a React text node with preserved line breaks. No HTML, no auto-links; strip control and bidi-override characters.
- A one-job pool makes `sem`, `lex` and `feedback` meaningless, because they are scaled against other candidates. Use the stored evidence from the owner's own search log when the link carries it. Otherwise show only the absolute features and say which were left out.
- Closed job: 200 with a "Closed" banner. Purged (`removed`) or unknown: 404. Duplicate: page shown as is, listing the other sources; no redirect, so attribution holds. All job pages are `noindex`.

## 8. Impressions

Separate table `job_impressions`, primary key (search_log_id, job_id), cascading from both `search_logs` and `users`. Not `interactions`, because there `search_log_id` becomes NULL on prune and rows would pile up forever. The server derives position from `ranked_ids`. `sendBeacon` cannot send the CSRF header, so the client uses `fetch` with `keepalive`.

CTR@10 (Phase 8) = distinct clicked (log, job) pairs at position ≤ 10 divided by impressions at position ≤ 10. Chat cards are out of scope.

## 9. CI audits (run 2026-12-22)

**Python**, `pip-audit` 2.10.1 on the exported lock:

- `filelock` 4.2.12: 30 advisories, fixed in 4.3.0 (latest 4.7.0). Upgrade.
- `pillow` 13.0.0 (latest release) has two separate problems:
  1. **Listed:** GHSA-rr9w-vmjp-9cg9 / CVE-2026-137940, an ImageMath integer-division crash, published 2026-12-22, no fixed release. Our code never uses ImageMath, so a dated ignore is justified.
  2. **Not listed, so invisible to pip-audit:** the cp314 x86_64 wheel bundles `libbrotlidec` 1.2.0 (checked in the wheel; Pillow's own SBOM omits it). CVE-2026-111497 is an out-of-bounds write in the Brotli decoder, 1.0.3 to 1.2.0, fixed in 1.2.1. OSV maps it to the PyPI packages `brotli` and `brotlicffi`, not Pillow. **An earlier draft of this file wrongly said there was no Brotli problem.**
  - Exposure: in the wheel, only FreeType links `libbrotlidec`, and only `PIL._imagingft` (ImageFont) links FreeType. fastembed imports `PIL.Image` alone; pypdf imports PIL for its version and for `.images`, while we call only `extract_text()` (`services/resume_worker.py:157`). No font or untrusted image reaches Pillow. Tracked as a dated bundled-library entry (06-08).
  - The same CVE affected Node; our web image uses 24.22.3 and the fix was in 24.22.1.
- The default PyPI service timed out once here; `--timeout 60` with OSV worked.

**npm:** 10 findings (2 critical, 3 high, 5 moderate). `shadcn` sits in `dependencies` though only a CSS import is used at build time. In a scratch copy, moving it to `devDependencies` gave **0 findings with `--omit=dev`**. The rest are dev tools; some need `overrides` (`cross-spawn` ≥ 7.1.1, `js-yaml` ≥ 4.3.2).

Neither tool has an expiring ignore list, so a small wrapper reads one file of dated entries.

## 10. Backups

- `pg_dump` is consistent under load, custom format is compressed, and it cannot dump a newer major version ([PG18 docs](https://www.postgresql.org/docs/18/app-pgdump.html)). Run it inside the `db` container so versions match. The page also says pg_dump is generally not the right choice for regular production backups except in simple cases; this small single database is one, and the cost is up to 24 h of lost data.
- `pg_restore --exit-on-error --no-owner` stops on the first error ([docs](https://www.postgresql.org/docs/18/app-pgrestore.html)). Run `ANALYZE` afterwards.
- Encryption: [age](https://github.com/FiloSottile/age), packaged in Ubuntu 22.04+. The VM holds only the public key.

| Destination | Card needed | Verdict |
|---|---|---|
| **Private GitHub repository, release assets** | No: the owner already has an account and a private data repository | **Chosen.** Docs state under 2 GiB per file and no cap on total size or bandwidth |
| Cloudflare R2 | Docs require a "checkout flow" | Rejected |
| Backblaze B2 | Not stated in the docs | Unverified; would allow a write-only key and is the better store if no card is needed |
| Azure Blob | n/a | Rejected: dies with the credit |

Known weakness: the token on the VM can also delete backups (GitHub's permission data lists release deletion under Contents: write). A 30-day copy as an Actions artifact would resist that, because deleting artifacts or runs needs Actions: write. **Not done:** the free plan includes 500 MB of artifact storage, so 30 copies fit only if a dump is under about 16 MB, and the dump size is unmeasured. 06-12 records the size. GitHub may throttle "significantly excessive" use; about 30 small files is unlikely to qualify.

- **Retention 30 days, but never the newest complete backup.** Azure credit ends around late February 2027, and 14 days would leave little time to notice. A scheduled workflow in the private repository deletes old backups and fails when the newest is over 36 h old, so both keep working if the VM dies. If backups stop, the most recent one is kept until the service is restored or shut down, and `/privacy` says so.
- Deleted accounts normally leave the backups within 31 days. Restoring can bring back a deletion made since that backup (up to 24 h with the newest).
- `SESSION_SECRET` must be backed up too. Without it every guest cookie is invalid and guests lose their data.

## 11. Search log budget

Budget: **1 GiB** for `search_logs` including TOAST and indexes, on a 30 GB disk. Measure real rows for guest and personal searches. Add a guard only if the 90-day size exceeds 1 GiB at 1,000 searches a day, or 5 GiB for one IP at its hourly limit (300/h). At 1,000 a day the break-even is about 11.9 KB per row.

## 12. Load test

| Option | Effect | Verdict |
|---|---|---|
| Production URL | The limiter allows 300 searches/h per IP; 20 rps needs 6,000 in 5 minutes | Rejected: would mean weakening the limiter |
| Local, pinned to 2 CPUs | Safe | Rehearsal only; not evidence for the VM |
| **Temporary VM of the same size (B2ls_v2), synthetic data** | No effect on users; costs cents | **Recommended** |
| Bench containers on the production VM, off-peak | The API used 144% CPU at 20 rps on a 2-vCPU host | Fallback, with abort rules |

The limiter is off only inside the bench container, which listens on 127.0.0.1. Run steady load and load during writes separately. Migration 0008 drops the projection on every write to `jobs`, and it is rebuilt by a 15 s poll. OPS-09 is judged on the steady run; the ingest window is reported next to it, pass or fail.

## 13. Unverified

- HN Algolia rate limit.
- Whether Backblaze B2 needs a card.
- GitHub: how schedules behave in private repositories. 06-12 tests it. (That Contents: write covers creating and deleting releases is confirmed from GitHub's published permission data.)
- B2ls_v2 CPU credit behaviour, and whether the student quota allows a second VM.
- Actual production LLM provider and model. Earlier evidence points to OpenRouter; `/privacy` must check.
- All Phase 5 behaviour.

## Package Legitimacy Audit

| Package | Registry | Verdict |
|---|---|---|
| pip-audit 2.10.1 | PyPI (pypa) | [OK] run through `uvx`, not a project dependency |
| filelock upgrade, npm overrides | already in the lockfiles | [OK] |

No new runtime dependency in this phase. `age` comes from the Ubuntu archive.
