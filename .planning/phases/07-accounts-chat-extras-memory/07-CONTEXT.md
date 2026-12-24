# Phase 7: Accounts, Chat Extras & Memory - Context

**Gathered:** 2026-12-24
**Status:** Ready for planning

<domain>
Accounts (SEC-02), a profile built in chat (PROF-05), compare / saved / recommended jobs in chat
(AGENT-07), and memories that replace older ones (MEM-04).

Not here: password reset, email, Google sign-in, evals page, admin dashboard, Grafana (Phase 8 or v2).
</domain>

<decisions>
### Owner decisions
- **D-01:** No password reset and no email service. Sign-up says that a forgotten password cannot be recovered.
- **D-02:** Pushing to main deploys. No deploy of this phase without the owner's go-ahead.
- **D-03:** LLM spend stays minimal ($2 a month cap). No real LLM calls in the default tests.

### Accounts
- **D-04:** Registering upgrades the guest's own `users` row. No data moves.
- **D-05:** Logging in from a guest session merges the guest into the account in one transaction, then deletes the guest (SPEC 13.1). The page says so before the user logs in.
- **D-06:** Merge rules: the account's saved profile and preferences win when it has them, else the guest's are taken. For the same job, the newer save or skip wins. Chats, memories, searches and spend move over.
- **D-07:** Email is trimmed, lower-cased and unique. It is not verified, and the page says what it is used for.
- **D-08:** argon2id with library defaults, 10 to 128 characters, hashed off the event loop, at most 2 at a time (64 MiB each on a 4 GB server).
- **D-09:** Every register and login gets a new session and CSRF token. Register and logout revoke the old one.
- **D-10:** A wrong email and a wrong password give the same answer in about the same time. Register does reveal that an email is taken; without email there is no way around it, so it is rate-limited.
- **D-11:** Limits per 15 minutes: 10 logins per address and email, 30 per address, 50 per email. Sign-ups: 10 an hour per address. Counters hold HMACs, never an email or address.
- **D-12:** Accounts get the documented higher limits: 100 chats a day and 300 searches an hour.

### Memory
- **D-13:** A new salary replaces the old one, and wanting an industry replaces avoiding it (and the reverse). Code does this, not the model.
- **D-14:** Other contradictions come from the extraction model. It sees the user's active memories and may `update` or `delete` one by id. Code accepts only ids it was given, at most 3 per message.
- **D-15:** A replaced memory keeps its row with `superseded_by`. A `delete` is stored as a new memory without effects ("No longer needs remote work"), so the audit trail stays whole.
- **D-16:** Preferences the user typed on the profile page are never removed by chat. Chat says so and points to the page.

### Chat
- **D-17:** Three read-only tools: `compare_jobs`, `get_saved_jobs`, `get_recommendations`. Jobs they return may be cited and saved like search results.
- **D-18:** The comparison table is drawn by the page from job records, not written by the model.
- **D-19:** `get_recommendations` uses the feed without the LLM rerank.
- **D-20:** `update_profile` stores only skills, years, level, roles and location that the user stated in this chat, checked in code like preferences. For a new profile the whole chat counts, except what came before a "don't save that"; an existing profile takes facts from the latest message only, so old messages cannot undo an edit. A resume profile is extended, never cleared. A new profile needs the years of experience, because the profile format has no "unknown". It also needs a level: if the user states none, code derives it from the years and chat says so.
- **D-21:** The one-question limit has one exception: when the user asks to build a profile, chat asks one short question per reply, at most four.
</decisions>

<canonical_refs>
`SPEC.md` 4.7, 4.8, 4.11, 9.4, 11.1-11.3, 13.1, 14 · `backend/ranker/services/{sessions,erasure,memory,memory_extraction,profiles}.py` · `backend/ranker/agent/` · `docs/privacy-evidence.md` · `web/src/content/site-facts.json`
</canonical_refs>
