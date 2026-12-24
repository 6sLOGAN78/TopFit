# Can the AI judge be trusted? (EVAL-07)

**Not checked against a person yet.** The chat eval publishes a faithfulness score that a model gives. Until a person has scored the same conversations, that number is one model's opinion of another's replies, and here both are Claude Sonnet 5.5.

## How a person checks it

1. Make the page: `cd backend && uv run ranker eval judge-form`. It writes `evals/results/rate-conversations.html`.
2. Open the file in a browser. It works offline and sends nothing.
3. Read each of the 26 conversations and answer two questions with the keys 1 to 5. Enter goes on. This takes less than 30 minutes, and the browser keeps the answers if you stop.
4. Press "Save my ratings", and put `my-ratings.json` into the project folder.
5. Compare: `uv run ranker eval judge-agreement --ratings ../my-ratings.json --rater owner --out ../docs/evals/judge.json`

The page mixes the order and never contains the judge's scores, so they cannot influence the person.

## What is compared

| | |
|---|---|
| Questions | Is everything it says backed by the jobs shown? Did it help with what was asked? |
| Ratings | 52, two for each of 26 conversations. At least 50 are needed |
| Target | Judge and person within one point in at least 80% of ratings (SPEC 12.6) |
| Also shown | Exact agreement, quadratic weighted kappa, mean difference |

**Agreement can look good and mean nothing.** Nearly all of the judge's scores are 4 or 5. The report therefore also shows how often a judge that always gives its most common score would agree. If the real judge is not better than that, the report says so.

## What is refused

Ratings for other or changed conversations, fewer than 50 ratings, unknown or repeated conversations, scores outside 1 to 5, and one question answered with the same score every time. That last case looks like a stuck key, which happened in an earlier review of the ranking grades.

Ratings by an AI are marked as such, do not count for EVAL-07 and cannot be published as a check of the judge.
