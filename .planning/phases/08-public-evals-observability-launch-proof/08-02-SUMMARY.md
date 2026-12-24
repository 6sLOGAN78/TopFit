# 08-02 Summary: roles and the numbers behind the dashboard

**Done 2026-12-24.** Requirements: EVAL-10, UI-14 (data part). No paid calls.

- Migration `0018` adds `users.role` (`user`, `admin`, `tester`). Only `ranker users set-role` changes it. A guest cannot be an admin.
- `GET /api/admin/stats?days=7|28` returns totals only. Everyone but an admin gets the 404 of an unknown path.
- CTR@10, save rate and skip rate come from seen (search, job) pairs. No rate under 20 seen pairs. Admin and tester activity is left out when the numbers are read.
- Launch progress counts the 14 IST days from `LAUNCH_DATE`.
- When a tester guest logs in to an account, profile and memories move. Searches, views, opens and saves are deleted with the guest.

**Found by a test:** `Literal[7, 28]` refuses the text `28` from a URL, so only the default worked. Fixed with a validator.

**Deviation:** `CTR_AT_10_SQL` moved from `impressions.py` to `admin_stats.py`, so all rates share one query.
