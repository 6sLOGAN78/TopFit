# Local search benchmark, before

13th Gen Intel(R) Core(TM) i5-13500H, DB and API on CPUs 0–1, k6 on 4–7. 46,000 active canonical jobs.
Load averages at S1 start were [1.58837890625, 2.455078125, 1.7607421875]. The environment logs include other running containers.
Each SQL cell reports p50 / p95 in ms across 30 measurements after warmup. Full includes unconditional set-aside.

API image 7385adb. SQL harness 3b1a967 includes the filter changes but uses the original retrieval statements.

| Mode | Filters | Lex | Vec | Hybrid | Set-aside | Full |
| --- | --- | --- | --- | --- | --- | --- |
| exact | none | 253.59 / 764.09 | 153.36 / 183.38 | 405.8 / 943.26 | 460.93 / 1017.61 | 875.96 / 2002.97 |
| exact | city | 75.8 / 227.07 | 49.99 / 54.61 | 134.28 / 270.09 | 468.56 / 1021.62 | 583.8 / 1375.53 |
| exact | city+salary+seniority | 44.61 / 109.37 | 34.16 / 42.18 | 82.03 / 148.98 | 450.53 / 1013.4 | 561.02 / 1197.68 |
| hnsw | none | 252.72 / 771.16 | 1.9 / 3.32 | 404.21 / 944.44 | 446.08 / 1025.64 | 868.37 / 1955.52 |
| hnsw | city | 71.44 / 204.1 | 3.57 / 5.85 | 134.28 / 269.55 | 442.4 / 1044.98 | 612.86 / 1295.59 |
| hnsw | city+salary+seniority | 41.54 / 109.75 | 4.82 / 12.89 | 84.22 / 158.47 | 444.36 / 1034.18 | 556.93 / 1203.54 |
| hnsw+index | none | 253.18 / 794.72 | 2.42 / 3.64 | 402.98 / 945.28 | 447.94 / 1025.0 | 883.59 / 1948.2 |
| hnsw+index | city | 71.3 / 208.27 | 3.58 / 5.98 | 134.03 / 282.32 | 456.9 / 1032.84 | 612.67 / 1291.7 |
| hnsw+index | city+salary+seniority | 41.47 / 109.14 | 4.87 / 12.74 | 79.72 / 152.97 | 447.51 / 1030.65 | 545.65 / 1207.83 |

## Scan nodes

| Mode | Filters | Lex | Vec |
| --- | --- | --- | --- |
| exact | none | Seq Scan on jobs | Seq Scan on jobs |
| exact | city | Seq Scan on jobs | Seq Scan on jobs |
| exact | city+salary+seniority | Seq Scan on jobs | Seq Scan on jobs |
| hnsw | none | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |
| hnsw | city | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |
| hnsw | city+salary+seniority | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |
| hnsw+index | none | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |
| hnsw+index | city | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |
| hnsw+index | city+salary+seniority | Seq Scan on jobs | Index Scan using jobs_embedding_hnsw |

## Recall@100

| Filters | Mean | Min |
| --- | --- | --- |
| none | 0.71 | 0.02 |
| city | 0.792 | 0.06 |
| city+salary+seniority | 0.882 | 0.46 |

## HTTP, five minutes cold

| Run | p95 ms | p99 ms | Failed % | Req/s | Dropped |
| --- | --- | --- | --- | --- | --- |
| k6_exact_cold | 22847.17 | 28553.26 | 0.122 | 5.24 | 4357 |

## Calibration against ADR 0004 (VM)

Local / VM ratios, p50 / p95

| Mode | Filters | Lex | Vec | Hybrid | Set-aside | Full |
| --- | --- | --- | --- | --- | --- | --- |
| exact | none | 0.610× / 0.767× | 0.717× / 0.509× | 0.470× / 0.476× | 0.576× / 0.495× | 0.628× / 0.716× |
| exact | city | 0.574× / 0.867× | 0.806× / 0.451× | 0.622× / 0.781× | 0.588× / 0.646× | 0.549× / 0.668× |
| exact | city+salary+seniority | 0.720× / 0.904× | 0.813× / 0.981× | 0.678× / 0.764× | 0.503× / 0.660× | 0.568× / 0.683× |

Sequential scan parity with the VM

| Mode | Filter | Lex | Vec |
| --- | --- | --- | --- |
| exact | none | yes | yes |
| exact | city | yes | yes |
| exact | city+salary+seniority | yes | yes |
| hnsw | none | yes | no |
| hnsw | city | yes | no |
| hnsw | city+salary+seniority | yes | no |
| hnsw+index | none | yes | no |
| hnsw+index | city | yes | no |
| hnsw+index | city+salary+seniority | yes | no |

| Unfiltered query | Lex matches | Share |
| --- | --- | --- |
| backend python bengaluru 10 LPA remote ok | 25208 | 54.80% |
| senior data engineer spark airflow hyderabad | 46000 | 100.00% |
| frontend react typescript remote | 13800 | 30.00% |
| devops kubernetes terraform pune | 5934 | 12.90% |
| machine learning engineer pytorch mumbai 25 LPA | 46000 | 100.00% |

Local SQL also exceeded the 300 ms budget for at least one exact full-search cell.
