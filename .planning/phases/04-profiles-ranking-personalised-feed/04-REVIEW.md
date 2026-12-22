---
phase: 04-profiles-ranking-personalised-feed
reviewed: 2026-12-22T10:23:04Z
depth: standard
files_reviewed: 58
files_reviewed_list:
  - backend/migrations/versions/0009_guests.py
  - backend/migrations/versions/0010_profiles.py
  - backend/migrations/versions/0011_anonymous_spend.py
  - backend/migrations/versions/0012_feedback.py
  - backend/ranker/api/__init__.py
  - backend/ranker/api/auth.py
  - backend/ranker/api/errors.py
  - backend/ranker/api/interactions.py
  - backend/ranker/api/profile.py
  - backend/ranker/api/recommendations.py
  - backend/ranker/api/search.py
  - backend/ranker/cli.py
  - backend/ranker/evals/ablation.py
  - backend/ranker/evals/tune.py
  - backend/ranker/llm/client.py
  - backend/ranker/llm/providers/openrouter.py
  - backend/ranker/llm/rerank_schema.py
  - backend/ranker/llm/schemas.py
  - backend/ranker/main.py
  - backend/ranker/search/config.py
  - backend/ranker/search/models.py
  - backend/ranker/search/parse.py
  - backend/ranker/search/rank.py
  - backend/ranker/search/service.py
  - backend/ranker/search/sql.py
  - backend/ranker/services/company_tags.py
  - backend/ranker/services/erasure.py
  - backend/ranker/services/interactions.py
  - backend/ranker/services/preferences.py
  - backend/ranker/services/profile_models.py
  - backend/ranker/services/profiles.py
  - backend/ranker/services/recommendations.py
  - backend/ranker/services/rerank.py
  - backend/ranker/services/rerank_cache.py
  - backend/ranker/services/resume_files.py
  - backend/ranker/services/resume_worker.py
  - backend/ranker/services/sessions.py
  - backend/ranker/settings.py
  - backend/ranker/spike/rerank_bench.py
  - web/src/app/feed/page.tsx
  - web/src/app/layout.tsx
  - web/src/app/onboarding/page.tsx
  - web/src/app/providers.tsx
  - web/src/app/saved/page.tsx
  - web/src/components/feed/job-list.test.tsx
  - web/src/components/feed/job-list.tsx
  - web/src/components/feed/skip-dialog.tsx
  - web/src/components/profile/onboarding.test.tsx
  - web/src/components/profile/preferences.tsx
  - web/src/components/profile/profile-editor.tsx
  - web/src/components/search/degraded-notice.tsx
  - web/src/components/search/job-card.tsx
  - web/src/components/search/settings-sheet.tsx
  - web/src/components/search/site-header.tsx
  - web/src/lib/__fixtures__/search-response.json
  - web/src/lib/api-contract.test.ts
  - web/src/lib/session.ts
  - web/src/proxy.ts
findings:
  critical: 5
  warning: 2
  info: 0
  total: 7
status: issues_found
---

# Phase 4 code review

## Summary

Static review of the Phase 4 changes from 3e229da through 7f9b28b, excluding generated clients. These findings describe that revision before remediation. No external requests were made.

## Narrative Findings (AI reviewer)

### CR-01 BLOCKER — A delayed upload can undo résumé text deletion

`backend/ranker/api/profile.py:65–87` and `backend/ranker/services/profiles.py:72–89`. During parsing the user can delete their résumé text in Settings. The later upload completion unconditionally writes the text again, including when the first deletion affected no existing row. Two concurrent uploads can also finish out of order.

Assign a per-owner generation before the upload starts. Clear or advance it on deletion and condition the final update on this generation. Test with a paused parser and a deletion before the parser resumes.

### CR-02 BLOCKER — The first public search can lose its next page

`web/src/app/providers.tsx:9–12` starts bootstrap without waiting. The first results request in `web/src/components/search/results-list.tsx:44–52` may run with no session on a fresh visit to a query URL. Once the cookie arrives, `backend/ranker/search/service.py:274–281` rejects the anonymous cursor for the signed-in guest. The user sees an error on Load more.

Wait for the initial bootstrap attempt before starting a search and retain public search if that attempt fails. Test with delayed bootstrap, keeping the strict owner check.

### CR-03 BLOCKER — Save and Skip can fail after a gap in the result list

`web/src/components/feed/job-list.tsx:140–148` sends the visible index plus one. Cursor hydration at `backend/ranker/search/service.py:282–305` drops inactive jobs and recent interactions. After one removal all subsequent indexes in that page shift. The position check in `backend/ranker/services/interactions.py:76–85` rejects a valid job with 404.

Return each job’s original one-based rank with the page and submit that value. Test saving a card after a preceding job closes between page requests.

### CR-04 BLOCKER — City aliases can empty a valid feed

`backend/ranker/services/recommendations.py:47–60` forwards free-form city preferences into the case-sensitive retrieval filter in `backend/ranker/search/sql.py:144,186–191`. Entering “bangalore” misses jobs indexed as “Bengaluru”. The same code silently drops entries after the tenth.

Resolve known aliases with the existing location normalizer before retrieval and make the city limit explicit in the request schema and UI. Verify that both spellings yield identical results.

### CR-05 BLOCKER — Industry preferences can be ignored

`web/src/components/profile/preferences.tsx:4–11` accepts preferred and excluded industries. `backend/ranker/services/recommendations.py:139–158` omits preferred industries from ranking. `backend/ranker/search/rank.py:237–242` compares exclusions literally, so “Fintech” misses the “fintech” tag.

Normalize both sides and implement a bounded preference boost for matching tagged companies with exclusions taking priority. Preserve neutral behavior for unknown tags and add ordering tests.

### WR-01 WARNING — Upload notice omits external model processing

`web/src/app/onboarding/page.tsx:131–151` automatically submits on selection. The notice describes file disposal and retained text but omits the model call in `backend/ranker/services/profiles.py:47–64`.

Explain before file selection that extracted text goes to the configured model provider and that the manual path avoids that upload.

### WR-02 WARNING — A changed dataset can retain the frozen snapshot label

`backend/ranker/evals/ablation.py:121–133,404–422` compares two metadata files, row counts and pool membership. A changed salary or seniority can alter feature scores while passing those checks. The report still prints the original snapshot digest.

Verify the actual input snapshot at load time and check a digest of evaluation-relevant fields before reporting frozen results. Add a test that changes one salary while preserving IDs and counts.

## Remediation

All seven findings above were addressed before release. CR-01 and WR-01 are covered by ef2023e, CR-02 by 64061e5, and WR-02 by c5ca684. CR-03 uses the server's original one-based rank even after a preceding item disappears. CR-04 resolves saved city aliases and enforces the ten-city API limit with UI guidance. CR-05 case-folds industries and ranks preferred tags above other known tags. Unknown tags remain neutral. The original findings describe the reviewed revision.
