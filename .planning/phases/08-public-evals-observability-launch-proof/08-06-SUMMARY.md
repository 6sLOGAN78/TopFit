# 08-06 Summary: checking the AI judge

**Done 2026-12-25, waits for the owner's ratings.** Requirement: EVAL-07 stays open. No paid calls.

- `ranker eval judge-form` writes one offline page with the 26 conversations in random order and without the judge's scores.
- `ranker eval judge-agreement` refuses unusable ratings and compares the rest with a judge that always gives its usual score.
- Checked in a browser by keyboard: 52 scores saved, a reload keeps the progress, a held key answers once, no network request, no sideways scroll at 380 px.
- A pretend file marked `ai` went through both commands. It was never committed and does not count.
