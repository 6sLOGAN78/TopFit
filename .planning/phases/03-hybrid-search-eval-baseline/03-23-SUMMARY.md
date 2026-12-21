---
phase: 03-hybrid-search-eval-baseline
plan: "23"
status: complete
completed: 2026-12-21
requirements: [EVAL-08]
requirements-completed: [EVAL-08]
---

# Live ranking regression gate

The owner authorized verification on public main. GitHub accepted the scoped read-only secret for the private snapshot repository. [Run 50796105287](https://github.com/6sLOGAN78/TopFit/actions/runs/50796105287) ran the gate on 9988eb6. This public commit combines the local Phase 3 changes. A Git tree comparison confirmed identical source, labels, workflow and baseline across local and published revisions, excluding planning records.

The [evaluation job](https://github.com/6sLOGAN78/TopFit/actions/runs/50796105287/job/156758264779) verified the checksums and loaded all 1,692 rows. Exact hybrid search scored 0.5780580004105417 against the same reference. The control rejected a 0.03 loss. The threshold remains 0.02. The verification-only push excluded publication and deployment. [Reproduction and results](../../../docs/evals/ci-gate.md).
