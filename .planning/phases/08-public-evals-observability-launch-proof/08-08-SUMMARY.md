# 08-08 Summary: the owner's page at /admin

**Done 2026-12-24.** Requirement: UI-14. No paid calls.

- `/admin` shows usage, rates with their counts, launch progress, AI cost per day, the last imports and open jobs per source, for 7 or 28 days.
- Everyone but an admin sees the normal not-found page. Nothing links to `/admin`, and its title and `noindex` give nothing away.
- A rate with too little data says "Not enough data yet" with the count.
- Checked: 6 unit tests, 24 new accessibility and layout checks (4 states, 3 widths, 2 themes), 44 px targets, all 572 browser tests and 331 unit tests.

**Found by a browser test:** Next.js's own not-found page cannot be read in the dark theme. This was already so on the live site for every unknown address. The site now has its own page.
