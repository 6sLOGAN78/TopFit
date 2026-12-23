# Learning from saves and skips

**The saves here are simulated from AI grades** on 5 personas (at most six qualify). No person saved, skipped or graded anything. This can show that the feedback vector does harm, but not that users benefit. Real evidence needs click data from Phase 8.

For each job graded 2 or 3, treat it as saved, build the vector from it alone, remove it, and rank the remaining graded jobs with and without the vector. The second variant also skips one job graded 0, chosen with a fixed seed. Changes are averaged per persona, then across personas. The feature weight is 0.05.

Snapshot `b8426bcfdbd79d0cb2b252a61406b37461eb62124b0ada55bd84933e0d6c3ba9`. Left out for having fewer than two such jobs: p03, p04, p05, p07, p08, p10, p12.

| Variant | Personas | Trials | nDCG@10 without | with | Change | 95% interval |
|---|---:|---:|---:|---:|---:|---:|
| One save | 5 | 33 | 0.6263 | 0.6499 | +0.0236 | +0.0021 to +0.0525 |
| One save and one skip | 5 | 33 | 0.6434 | 0.6551 | +0.0117 | -0.0331 to +0.0590 |

| Persona | Trials | Change, one save | Change, save and skip |
|---|---:|---:|---:|
| p01 | 11 | +0.0251 | +0.0198 |
| p02 | 2 | -0.0070 | -0.0640 |
| p06 | 4 | +0.0062 | +0.0022 |
| p09 | 7 | +0.0168 | +0.0069 |
| p11 | 9 | +0.0770 | +0.0938 |

The rule, fixed before the run: the mean change may not be worse than -0.02 in either variant.

Result: **passed**. An interval that contains zero means no measured gain.
