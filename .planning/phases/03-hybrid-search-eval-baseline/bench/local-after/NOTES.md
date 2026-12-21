# Local search benchmark, after

13th Gen Intel(R) Core(TM) i5-13500H, DB and API on CPUs 0–1, k6 on 4–7. 46,000 active canonical jobs.
Load averages at S1 start were [1.1552734375, 3.20751953125, 4.525390625]. The environment logs include other running containers.
Each SQL cell reports p50 / p95 in ms across 30 measurements after warmup. Full includes unconditional set-aside.

| Mode | Filters | Lex | Vec | Hybrid | Set-aside | Full |
| --- | --- | --- | --- | --- | --- | --- |
| exact | employment+posted | 85.88 / 219.51 | 56.89 / 63.86 | 155.23 / 255.89 | 363.7 / 628.56 | 468.04 / 887.19 |
| exact | none | 176.63 / 433.27 | 152.46 / 175.58 | 302.27 / 583.32 | 313.4 / 612.89 | 601.14 / 1131.93 |
| exact | city | 85.08 / 222.97 | 47.22 / 47.94 | 113.78 / 268.58 | 325.58 / 664.74 | 442.57 / 786.92 |
| exact | city+salary+seniority | 39.93 / 150.02 | 36.95 / 40.75 | 80.54 / 186.49 | 311.32 / 627.15 | 415.51 / 752.2 |
| hnsw | employment+posted | 83.09 / 197.3 | 2.99 / 5.25 | 94.97 / 208.96 | 247.71 / 470.53 | 338.86 / 660.78 |
| hnsw | none | 163.12 / 427.0 | 1.85 / 3.48 | 190.67 / 433.67 | 246.35 / 482.98 | 409.45 / 870.66 |
| hnsw | city | 51.87 / 136.6 | 4.06 / 9.47 | 77.34 / 233.39 | 246.11 / 452.26 | 318.92 / 618.06 |
| hnsw | city+salary+seniority | 31.36 / 70.07 | 4.91 / 20.08 | 82.01 / 207.41 | 247.48 / 514.97 | 336.12 / 578.8 |
| hnsw+index | employment+posted | 82.87 / 196.84 | 2.93 / 5.01 | 96.07 / 220.4 | 174.08 / 481.04 | 266.58 / 703.79 |
| hnsw+index | none | 165.88 / 428.59 | 1.79 / 3.22 | 168.17 / 424.52 | 172.34 / 482.78 | 341.58 / 911.72 |
| hnsw+index | city | 51.35 / 125.58 | 3.72 / 6.97 | 75.93 / 154.19 | 171.34 / 475.99 | 246.11 / 633.56 |
| hnsw+index | city+salary+seniority | 31.55 / 69.74 | 4.88 / 20.22 | 81.84 / 112.55 | 173.57 / 484.89 | 261.43 / 584.01 |

## Scan nodes

| Mode | Filters | Lex | Vec |
| --- | --- | --- | --- |
| exact | employment+posted | Seq Scan on jobs | Seq Scan on jobs |
| exact | none | Seq Scan on jobs | Seq Scan on jobs |
| exact | city | Seq Scan on jobs | Seq Scan on jobs |
| exact | city+salary+seniority | Seq Scan on jobs | Seq Scan on jobs |
| hnsw | employment+posted | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |
| hnsw | none | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |
| hnsw | city | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |
| hnsw | city+salary+seniority | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |
| hnsw+index | employment+posted | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |
| hnsw+index | none | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |
| hnsw+index | city | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |
| hnsw+index | city+salary+seniority | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |

## Recall@100

| Filters | Mean | Min |
| --- | --- | --- |
| employment+posted | 0.718 | 0.05 |
| none | 0.71 | 0.02 |
| city | 0.76 | 0.05 |
| city+salary+seniority | 0.786 | 0.04 |

## HTTP, five minutes cold

| Run | p95 ms | p99 ms | Failed % | Req/s | Dropped |
| --- | --- | --- | --- | --- | --- |
| k6_exact_1rps | 499.16 | 697.96 | 0 | 1.0 | 0 |
| k6_exact_cold | 22650.32 | 25393.24 | 0.061 | 5.26 | 4361 |
| k6_hnsw_1rps | 440.81 | 562.41 | 0 | 1.0 | 0 |
| k6_hnsw_cold | 20167.95 | 22001.19 | 0 | 5.76 | 4210 |

## Change in SQL time, after minus before (ms)

| Mode | Filters | Lex | Vec | Hybrid | Set-aside | Full |
| --- | --- | --- | --- | --- | --- | --- |
| exact | none | -76.96 / -330.82 | -0.9 / -7.8 | -103.53 / -359.94 | -147.53 / -404.72 | -274.82 / -871.04 |
| exact | city | 9.28 / -4.1 | -2.77 / -6.67 | -20.5 / -1.51 | -142.98 / -356.88 | -141.23 / -588.61 |
| exact | city+salary+seniority | -4.68 / 40.65 | 2.79 / -1.43 | -1.49 / 37.51 | -139.21 / -386.25 | -145.51 / -445.48 |
| hnsw | none | -89.6 / -344.16 | -0.05 / 0.16 | -213.54 / -510.77 | -199.73 / -542.66 | -458.92 / -1084.86 |
| hnsw | city | -19.57 / -67.5 | 0.49 / 3.62 | -56.94 / -36.16 | -196.29 / -592.72 | -293.94 / -677.53 |
| hnsw | city+salary+seniority | -10.18 / -39.68 | 0.09 / 7.19 | -2.21 / 48.94 | -196.88 / -519.21 | -220.81 / -624.74 |
| hnsw+index | none | -87.3 / -366.13 | -0.63 / -0.42 | -234.81 / -520.76 | -275.6 / -542.22 | -542.01 / -1036.48 |
| hnsw+index | city | -19.95 / -82.69 | 0.14 / 0.99 | -58.1 / -128.13 | -285.56 / -556.85 | -366.56 / -658.14 |
| hnsw+index | city+salary+seniority | -9.92 / -39.4 | 0.01 / 7.48 | 2.12 / -40.42 | -273.94 / -545.76 | -284.22 / -623.82 |

| Mode | Filters | Leg | Before | After |
| --- | --- | --- | --- | --- |
| exact | none | lex | Seq Scan on jobs | Seq Scan on jobs |
| exact | none | vec | Seq Scan on jobs | Seq Scan on jobs |
| exact | city | lex | Seq Scan on jobs | Seq Scan on jobs |
| exact | city | vec | Seq Scan on jobs | Seq Scan on jobs |
| exact | city+salary+seniority | lex | Seq Scan on jobs | Seq Scan on jobs |
| exact | city+salary+seniority | vec | Seq Scan on jobs | Seq Scan on jobs |
| hnsw | none | lex | Seq Scan on jobs | Seq Scan on jobs |
| hnsw | none | vec | Index Scan using jobs_embedding_hnsw | Index Scan using jobs_embedding_hnsw |
| hnsw | city | lex | Seq Scan on jobs | Seq Scan on jobs |
| hnsw | city | vec | Index Scan using jobs_embedding_hnsw | Index Scan using jobs_embedding_hnsw |
| hnsw | city+salary+seniority | lex | Seq Scan on jobs | Seq Scan on jobs |
| hnsw | city+salary+seniority | vec | Index Scan using jobs_embedding_hnsw | Index Scan using jobs_embedding_hnsw |
| hnsw+index | none | lex | Seq Scan on jobs | Seq Scan on jobs |
| hnsw+index | none | vec | Index Scan using jobs_embedding_hnsw | Index Scan using jobs_embedding_hnsw |
| hnsw+index | city | lex | Seq Scan on jobs | Seq Scan on jobs |
| hnsw+index | city | vec | Index Scan using jobs_embedding_hnsw | Index Scan using jobs_embedding_hnsw |
| hnsw+index | city+salary+seniority | lex | Seq Scan on jobs | Seq Scan on jobs |
| hnsw+index | city+salary+seniority | vec | Index Scan using jobs_embedding_hnsw | Index Scan using jobs_embedding_hnsw |

## Fallback share and the latency SLO

The offline rules check found the following model triggers before cache lookup.

| File | Triggers | Queries | Share |
| --- | --- | --- | --- |
| parse_queries.jsonl | 11 | 53 | 20.75% |
| personas.jsonl | 4 | 13 | 30.77% |
| queries.txt | 1 | 260 | 0.38% |
| All | 16 | 326 | 4.91% |
