# Phase 7 launch evidence

**Status:** live since 2026-12-24 with the owner's approval.

## Local checks (2026-12-24)

| Check | Result |
|---|---|
| Backend tests, lint, types | Full run at `7a33310`: two tests failed because they still listed the old migration and the old four tools. Both were updated. The full run at `263c15b` passes |
| Web tests, lint, types, build | 325 tests, clean |
| Browser accessibility matrix, with the account page and the comparison table | 520 of 520. The 24 cases for /privacy and /about passed again after their text changed |
| Chat scenarios with the real model | 14 of 14 in two runs, USD 0.199 ([details](agent.md)) |
| Security review of the commits | Three findings, all fixed: a deleted memory could come back, and two ways for old chat messages to change a profile |

## Live checks (2026-12-24)

| Check | UTC time | SHA | Result |
|---|---|---|---|
| Backup before the deploy | 12:59 | `4798581` | `backup-20261224T125923Z`, 43 MB |
| Deploy, migration 0017 | about 13:15 | `7bc270d` | All CI jobs passed, services healthy |
| Guest conversation, first version | about 13:15 | `7bc270d` | Works, but showed the two problems below |
| Deploy of the fixes | 15:46 | `263c15b` | All CI jobs passed, services healthy, no errors in the logs |
| Profile, search, compare, save, saved jobs, recommendations in chat | 15:47 | `263c15b` | Pass, no correct answer taken back |
| "Small startups", then "big established companies, not startups" | 15:47 | `263c15b` | Pass, the old wish was replaced and the travel dislike stayed |
| Pages, and sign-up refuses an empty form | 15:47 | `263c15b` | Pass |
| Test guests deleted | 15:47 | `263c15b` | Pass, 9 users before and after |

### Problems found live and fixed (`263c15b`)

- **Chat took back correct answers.** Later turns saw shortened job records without skills, level or date,
  so the model thought it had made those details up. An instruction alone did not help. The records now
  keep everything but the posting text and match reasons. Three of three repeated chats were clean.
- **A changed wish was replaced only in part.** "Prefer small startups" had also been stored as "avoids
  late-stage and public companies", which the user never said, and that part survived the change. Both
  are fixed in the extraction instructions: 21 of 21 answers to seven messages were right with the
  production model. No automatic test covers the model's choice.

## Open

- **Log-in that merges a second guest session** was not tried live. Sign-up was: the owner did it, and the guest's data was kept.
- **Region labels ignored the job title and location**, so "Python Engineer - Remote (UK)" was shown as "India OK". Fixed after launch, see [ADR 0002](../decisions/0002-remote-eligibility-and-scope.md).
- When a wish fits no search setting, chat can still say "nothing was saved", although it is remembered.
- One sign-in limit counts per email address, so someone with at least five IPv4 addresses could block
  one account's sign-in for 15 minutes. Accepted: the same limit stops password guessing from many addresses.
- The previous version was not tested on the new schema (rollback). The migration only adds columns, a check and an index.
