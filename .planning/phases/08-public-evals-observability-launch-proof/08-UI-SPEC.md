# Phase 8 UI contract

Reuse the existing tokens, `InfoPage`, `Section`, `Terms`, `TextLink`, `Card`, `Alert`, `Skeleton` and `Empty`. No chart library and no new colours. All numbers also exist as text.

## `/evals` (public, static)
Order: one-paragraph summary; latest result per suite; what was missed; how it was measured; history by commit.
- Each result row: name, value, target when there is one, and the word "Met", "Missed" or "Not measured". Never colour alone.
- Each suite shows its sample size, date and commit, linked to GitHub.
- Ranking shows the 95% interval as text. Grades are labelled "graded by AI".
- Judge not calibrated: "Not checked against a person yet".
- History: a real `<table>` with caption and column headers that scrolls inside its own box at 320 px. Newest first.
- Linked from the footer and `/about`. Not in the main navigation.

## `/admin` (admins only)
- Not signed in or not an admin: the not-found page, with no data and no admin wording. No link anywhere in the site.
- Order: launch progress (users of 20, interactions of 100); online metrics with a 7 or 28 day switch; LLM cost per day with this month's total and limit; index size by source and status; last 20 ingest runs.
- Rates: percentage with counts, such as "12% (6 of 50 seen)". Under 20 seen: "Not enough data yet (3 seen)".
- Failed or partial runs use a text badge. Times are in IST.
- States: skeleton while loading; error `Alert` with a Retry button; an empty section says so.

## Both
One `h1`, no skipped heading levels, 44 px targets, works at 320 px and 200% zoom, light and dark, axe clean. Plain words: write "good matches in the top 10 (nDCG@10)", not only the metric name.
