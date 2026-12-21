---
phase: 04-profiles-ranking-personalised-feed
plan: "07"
status: complete
requirements: [RANK-07, RANK-08, RANK-04, FND-08]
requirements-completed: [RANK-07, RANK-08, RANK-04, FND-08]
completed: 2026-12-21
---

# Guest feedback and persisted scoring

Migration 0012 follows profiles and anonymous spend. Each owner has a serialized interaction history and one current state per job. Replayed saves and skips leave history and feedback_version unchanged. The saved list uses owner-validated save IDs as descending cursors and retains closed jobs. The score cache stores owner, job, digest and relevance with a seven-day lifetime.

A skip snapshots the relevant posting attributes. The preference merge derives the effective hash from those observations and current approved choices on every read, avoiding stale derived values after profile edits. The state transition and feedback_version increment commit together. Job closed and not interested have no global effect.

Commit 11509c5 includes the routes and generated contract. 24 targeted backend tests passed across feedback, profile, guest, OpenAPI and reranking. Web typechecking and targeted Ruff and Pyright checks passed. A further feedback test run verified ordering and explicit overrides against the concurrent 04-08 rank implementation. Repository-wide gates are coordinated separately.
