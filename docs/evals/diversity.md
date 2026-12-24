# Diversity (MMR)

MMR at lambda 0.8 over the top 50, against no MMR. The jobs were graded by AI models, not by people. No LLM was called for this comparison.

Snapshot `b8426bcfdbd79d0cb2b252a61406b37461eb62124b0ada55bd84933e0d6c3ba9`. Intervals are 95% paired bootstrap intervals over personas. One that contains zero means no measured difference.

## Guest search (the production path)

12 personas.

| Measure | Without | With MMR | Change | 95% interval |
|---|---:|---:|---:|---:|
| nDCG@10 | 0.5781 | 0.5692 | -0.0089 | -0.0416 to +0.0130 |
| Mean pairwise similarity, top 10 | 0.7356 | 0.7344 | -0.0012 | -0.0026 to +0.0000 |
| Distinct companies, top 10 | 4.9167 | 5.0000 | +0.0833 | +0.0000 to +0.2500 |
| Share without a grade, top 10 | 0.0000 | 0.0000 | +0.0000 | +0.0000 to +0.0000 |

| Persona | nDCG@10 without | with | Similarity without | with |
|---|---:|---:|---:|---:|
| p01 | 0.6172 | 0.6196 | 0.7307 | 0.7307 |
| p02 | 0.6303 | 0.6590 | 0.6824 | 0.6824 |
| p03 | 0.0000 | 0.0000 | n/a | n/a |
| p04 | 1.0000 | 1.0000 | 0.7457 | 0.7457 |
| p05 | 0.0000 | 0.0000 | 0.8559 | 0.8559 |
| p06 | 0.8513 | 0.8974 | 0.7347 | 0.7280 |
| p07 | 0.7384 | 0.7316 | 0.7330 | 0.7330 |
| p08 | 0.7487 | 0.7316 | 0.7516 | 0.7516 |
| p09 | 0.6247 | 0.6330 | 0.7500 | 0.7456 |
| p10 | 0.3716 | 0.3716 | 0.6967 | 0.6967 |
| p11 | 0.7235 | 0.5558 | 0.7291 | 0.7268 |
| p12 | 0.6309 | 0.6309 | 0.6817 | 0.6817 |

## Personal ranking (graded jobs only)

12 personas.

| Measure | Without | With MMR | Change | 95% interval |
|---|---:|---:|---:|---:|
| nDCG@10 | 0.4814 | 0.4806 | -0.0008 | -0.0083 to +0.0063 |
| Mean pairwise similarity, top 10 | 0.7361 | 0.7355 | -0.0006 | -0.0019 to +0.0000 |
| Distinct companies, top 10 | 5.0833 | 5.1667 | +0.0833 | +0.0000 to +0.2500 |
| Share without a grade, top 10 | 0.0000 | 0.0000 | +0.0000 | +0.0000 to +0.0000 |

| Persona | nDCG@10 without | with | Similarity without | with |
|---|---:|---:|---:|---:|
| p01 | 0.5159 | 0.5382 | 0.7268 | 0.7200 |
| p02 | 0.5445 | 0.5123 | 0.6824 | 0.6824 |
| p03 | 0.0000 | 0.0000 | n/a | n/a |
| p04 | 0.6509 | 0.6509 | 0.7457 | 0.7457 |
| p05 | 0.0000 | 0.0000 | 0.8559 | 0.8559 |
| p06 | 0.8528 | 0.8513 | 0.7411 | 0.7411 |
| p07 | 0.7138 | 0.7138 | 0.7431 | 0.7431 |
| p08 | 0.6309 | 0.6309 | 0.7516 | 0.7516 |
| p09 | 0.7579 | 0.7440 | 0.7418 | 0.7418 |
| p10 | 0.5296 | 0.5296 | 0.6971 | 0.6971 |
| p11 | 0.5801 | 0.5960 | 0.7298 | 0.7298 |
| p12 | 0.0000 | 0.0000 | 0.6817 | 0.6817 |

## Result

The rule, fixed before the run: mean nDCG@10 may drop by at most 0.02 on both surfaces, the guest gate must pass, and similarity must fall on both.

- Guest gate against `evals/baseline_v1.json`: passed (drop 0.0089)
- MMR: **passed**

How to read this:

- The snapshot has no pairs above 0.97 cosine, because they were removed when it was made. It therefore cannot show the case MMR is meant for, one posting repeated by several companies.
- MMR can only change similarity for a persona with more than ten results.
- A job without a grade counts as irrelevant. The last row of each table shows whether MMR lifted any.
- The personal pools hold only graded jobs, so real personal search can move more.
