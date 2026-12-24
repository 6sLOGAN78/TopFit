---
phase: 07-accounts-chat-extras-memory
plan: "01"
requirements-built: [SEC-02]
completed: 2026-12-24
---

# Phase 7 Plan 01: Accounts API

Registering turns the guest's own row into an account. Logging in moves a guest's data into the account in one transaction. Passwords are argon2id hashes, and sign-in attempts are limited.

Evidence: [phase-07-launch.md](../../../docs/evals/phase-07-launch.md). Live since 2026-12-24.
