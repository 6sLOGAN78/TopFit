# Duplicate job grouping (ING-10)

Purpose: say how duplicate jobs are found, how often that is wrong, and what it still misses.

```
cd backend
uv run ranker report-dedupe          # summary
uv run ranker report-dedupe --json   # every flagged pair and near miss (ids and titles only)
```

The command is read-only and never prints descriptions.

## The key

Two active rows are the same job when these four parts match exactly:

1. Company, normalised ("Zeta Pvt Ltd" = "Zeta").
2. Title in lower case, without punctuation, with one spelling per level word ("Sr." = "senior", "II" = "2").
3. Seniority: intern, junior, mid, senior, lead or unknown.
4. City, or the work mode (remote, hybrid, onsite, unknown) when there is no city. A remote job also
   carries who may apply (worldwide, India, APAC, US only, EU only, other region, unknown).

One row per group is shown: the newest, then the longest description. A Hacker News comment is
shown only when no other source lists the job. The shown row lists every source.

**Why seniority stays.** Without it, a junior and a senior opening at one company would become one
result, and one of two real jobs would vanish. This overrides SPEC 7.5.

**Repair.** TTL expiry, board drops and reactivation regroup in the same transaction. Absence expiry
regroups later in the same ingest run, in a second transaction, so a crash between the two leaves the
group wrong until the daily sweep (00:45 UTC). The sweep also fixes out-of-date keys.

## Results on the frozen snapshot

Measured 2026-12-23 on the snapshot of 2026-11-22 (1,692 jobs, checksum verified), in a scratch
database.

| Measure | Count |
|---|---:|
| Rows whose key was out of date under the old rule, all from enrichment changing seniority | 172 (10.2%) |
| Rows whose stored key differs from the current rule | 1,295 |
| Out-of-date keys after one sweep (2.3 s on a laptop) | 0 |
| Merges the sweep produced | 0 |
| Near misses (same company, other source, similar title) | 28 |

**What this snapshot cannot show.** It holds only the shown row of each group, so it says nothing
about merges or false merges. Its export also removed jobs with nearly identical embeddings, which
are the likeliest missed duplicates, so its near-miss count is not the full residual gap either.

**Production, 2026-12-24, after the first sweep.** 2,663 active rows, 2,488 shown, 175 merged pairs.
5 merges are flagged for review: 3 inside Arbeitnow and 2 inside Greenhouse. There are 88 near misses
(same company, other source): 37 differ only in location, 28 in title and location, 10 only in title.
Nobody has reviewed the flagged pairs yet, so this is not an accuracy figure.

## Remaining cross-source gap

A job listed by two sources is still shown twice when any key part differs.

| Kind of gap | Snapshot count |
|---|---:|
| Company spelled differently | 0 of 11 pairs with the same title, level and place had similar company names |
| Title words differ | 28 of 28 near misses |
| Seniority known in one, unknown in the other | 10 of 28 |
| City in one, no city in the other | 8 of 28 |

The last three rows overlap: 26 of the 28 pairs differ in more than one part. All 28 are between
Arbeitnow and Greenhouse. The titles were read once by an AI model, not a person: none looked like
the same job. They were different teams, countries or levels.

## False merges

**Gate.** `backend/tests/test_dedupe_report.py` holds 35 hand-written pairs. All 15 same-job pairs
merge and none of the 20 different-job pairs do.

**Fixed while writing the fixture.** The first version of the key merged these different jobs:

| Pair | Why it merged | Now |
|---|---|---|
| "Remote - US" and "Remote - India", same title | The key held only "remote" | Who may apply is part of the key |
| Staff Engineer and Principal Engineer | Both are level "lead" and both words were dropped | Level words stay in the title |
| Software Engineer and Software Engineer IV | "IV" was dropped but gives no level | Same |
| C++ Developer and C# Developer | Both became "c developer" | Written as "cpp" and "csharp" |

The first was the most harmful: a newer US-only posting could hide the one open to people in India.
The cost is that one job is shown twice when one source says who may apply and the other does not.

**Known limit.** Postings under a placeholder name such as "Confidential" with the same title, level
and place merge with each other, although the employers may differ. The snapshot has none.

**Screening.** For each merged pair the report compares descriptions by shared 5-word sequences and
flags pairs below 0.2 (Jaccard). Pairs with a truncated or under-200-character description are "not
comparable". This is not a precision figure: one job can be described in two different ways, and two
jobs at one company can share most of their text.

## Why there is no fuzzy rule

A false merge hides a real job; a miss only shows it twice. Treating "unknown" seniority as a match
for anything would also join a junior and a senior role through a third listing. The snapshot gives
no reason to take that risk: none of its near misses looked like a real duplicate.
