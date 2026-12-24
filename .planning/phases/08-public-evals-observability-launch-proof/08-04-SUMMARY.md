# 08-04 Summary: a larger ranking test set

**Done 2026-12-24.** Requirement: EVAL-09 (data part). **Paid: USD 0.1356** of the phase's 0.60 (0.1349 for 690 grades, 0.0007 reserved for six timed-out calls).

- 40 personas, 35 with grades (was 13 and 12). 933 graded pairs. The first 243 are unchanged.
- New baseline: nDCG@10 0.6013 for the live ranking. Old one kept in `evals/baseline_v1.json`.
- Second blind grader on 138 pairs: exact 63.8%, within 1 point 100%, quadratic kappa 0.694.
- `ablation`, `tuning` and `diversity` read frozen v1 files and did not change.

**Finding for the owner:** the live ranking's extra signals cost 0.0731 nDCG@10 against plain hybrid (95% interval 0.0224 to 0.1296). Out of scope here (no ranking change in this phase).

**Deviations:** five personas have no candidate jobs. The second grader read a 260-character description excerpt.
