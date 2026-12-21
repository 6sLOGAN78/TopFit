# Cost of showing excluded-job counts

Exact search on the same 46,000 synthetic jobs. SQL and HTTP p95 in ms.
HTTP used 20 requests/s for five minutes and cold query embeddings.
The conditional SQL columns show hybrid alone as a proxy for a full page.
Below 20 results it pays the same cost as always-on 200. S1 always executes
the count query in its full measurement. HTTP uses the actual policy.

| Counts | No filters | City | City + salary + level | HTTP | Failed % | Req/s | Dropped |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Conditional, 200 | 583.32 | 268.58 | 186.49 | 22650.32 | 0.061 | 5.26 | 4361 |
| Always, 200 | 1131.93 | 786.92 | 752.2 | 45553.57 | 54.241 | 2.72 | 5090 |
| Always, 100 | 1203.5 | 833.62 | 746.41 | 45457.68 | 55.184 | 2.72 | 5088 |

An always-on policy qualifies only with city SQL p95 and HTTP p95 both below
300 ms and HTTP failures below 1%.

- Conditional, 200 misses the 300 ms gate.
- Always, 200 misses the 300 ms gate.
- Always, 100 misses the 300 ms gate.

## SQL p50 / p95 in ms

| Universe | Filters | Counts | Full |
| --- | --- | --- | --- |
| 200 | employment+posted | 363.7 / 628.56 | 468.04 / 887.19 |
| 200 | none | 313.4 / 612.89 | 601.14 / 1131.93 |
| 200 | city | 325.58 / 664.74 | 442.57 / 786.92 |
| 200 | city+salary+seniority | 311.32 / 627.15 | 415.51 / 752.2 |
| 100 | employment+posted | 478.42 / 685.86 | 611.91 / 1069.64 |
| 100 | none | 423.81 / 640.29 | 676.52 / 1203.5 |
| 100 | city | 399.12 / 677.63 | 536.76 / 833.62 |
| 100 | city+salary+seniority | 416.68 / 631.05 | 480.96 / 746.41 |

## Decision

The owner accepted conditional counts and separate reporting of model cache misses.

Decision — override, slo-scope-confirmed, 2026-12-20
