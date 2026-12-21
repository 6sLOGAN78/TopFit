---
phase: 04-profiles-ranking-personalised-feed
plan: "02"
subsystem: api
tags: [resume, pypdf, docx, multipart]
requires: []
provides: [Bounded resume text extraction and typed upload failures]
affects: [profiles, onboarding]
tech-stack:
  added: [pypdf, defusedxml, python-multipart]
  patterns: [In-memory streaming, isolated subprocess]
key-files:
  created: [backend/ranker/services/resume_files.py, backend/ranker/services/resume_worker.py, backend/tests/test_resume_files.py]
  modified: [backend/pyproject.toml, backend/uv.lock]
key-decisions:
  - Pass multipart requests directly to the worker to avoid disk spooling.
  - Allow 4000 characters per page as a conservative fallback.
requirements-completed: [PROF-01, PROF-06]
duration: 554min
completed: 2026-12-22
---

# Phase 4 Plan 02 Summary

**PDF, DOCX and UTF-8 TXT uploads now yield bounded text or a typed ResumeError without saving the original file.**

## Changes

- ec1d4d3 added parser dependencies and synthetic regression fixtures.
- e1b9fa5 implemented stream validation and process isolation. Worker limits include 256 MiB of address space, five seconds, ten pages and 40,000 characters. DOCX expansion is limited to 20 MB.

## Verification

All 27 tests in backend/tests/test_resume_files.py passed, including PID disappearance after timeout, successful retry, malformed worker output and log privacy. Ruff checks, formatting and Pyright passed on both services and the test module. The phase coordinator will run make test and make typecheck across the integrated work.

## Handoff

Call extract_multipart with the Content-Type header and request.stream() for the single file field. Only extracted text should reach profile persistence. The profile API owns deletion. The parser depends on POSIX resource limits. Elapsed time includes the interruption between commits.

## Deviations

Added rejection of malformed UTF-8 worker output after reproducing a raw UnicodeDecodeError in a regression test.

## Self-Check: PASSED
