# Ranking quality gate

Use `[verify-only]` in the tip commit message on main to run CI while skipping image builds, release and deployment. This path checks the accepted labels and snapshot hashes. Manual dispatch remains evaluation-only.

## Trusted run

1. Wait for the owner to confirm that reviewed `main` includes the final 03-21 retrieval changes, 03-22 labels and baseline, and this workflow. Check that the selected workflow excludes manual dispatch from builds and deployment. Never dispatch the earlier deployment-capable version.
2. In Settings → Secrets and variables → Actions, set `EVAL_DATA_TOKEN` directly as a secret. Use a fine-grained token limited to the private snapshot repository with Contents read only. Verify the `EVAL_DATA_REPO` variable identifies that repository as `owner/repo`. Keep credentials and postings out of logs, issues and chat.
3. The owner can run **ci** on trusted `main` via Actions → Run workflow. This revision reserves manual dispatch for evaluation only. Only a push to main can release images and deploy, and release requires both evaluation steps to succeed.
4. Supply only the run URL and scope confirmation. The gate also checks same-repository pull requests from owners, members and collaborators. Forks, other untrusted pull requests, non-main dispatches and missing access produce a visible skip. A skip cannot qualify a release or close EVAL-08. A configured download failure, digest mismatch or missing baseline fails the job.

## Evaluation

From `backend` against a fresh disposable pgvector database, after verifying the private snapshot against the tracked checksum, run

```sh
uv sync --frozen
uv run alembic upgrade head
uv run ranker eval snapshot load --gz ../evals/data/job_pool_snapshot.jsonl.gz
uv run ranker eval ranking --mode no-llm --baseline ../evals/baseline.json --max-drop 0.02
```

CI verifies the snapshot hash against the baseline and checks the loaded row count. The real command must exit zero with an exact hybrid_signals report and a passed gate. An absolute nDCG@10 drop of 0.02 passes. A larger loss blocks release. The second invocation uses a temporary baseline equal to measured nDCG@10 plus 0.03 and must exit 1 with a failed gate and the expected drop. Keep the tracked baseline unchanged if a regression occurs.

## Evidence

Local revision `123ef85bb11801c5c2243d93edd1407df6517b1c` loaded 1,692 verified rows. The workflow commands measured 0.6029956401440613 against 0.603 (drop 0.000004359856, passed). The temporary control failed with drop 0.03 and exit 1. Seven targeted tests passed, including CLI checks at 0.02 and 0.020001.

For the pending run, inspect the trusted repository and run ID from the owner URL.

```sh
gh run view "$RUN_ID" --json headSha,event,headBranch,conclusion,jobs \
  --jq '{headSha,event,headBranch,conclusion,jobs:[.jobs[] | {name,conclusion,steps:[.steps[] | {name,conclusion}]}]}'
git merge-base --is-ancestor "$FINAL_COMMIT" "$RUN_SHA"
```

Repeat the ancestry check for each final commit. Verify successful fetch, checksum, load, real gate and control, with no image build or deployment. Record the URL, SHA, date, baseline, score, drop and both outcomes here after verification. Omit raw logs.

The local recheck at `dc4439f` ran the workflow's two Bash evaluation steps with the optimized retrieval code and original labels. The real gate passed at 0.6029956401440613. The synthetic control exited 1 at a 0.03 drop, and the combined check emitted `evaluated=true`. Actionlint 1.7.9 passed with shellcheck disabled. These checks leave the owner review and live-run requirements open.

## Phase 3 verification on public main

On 2026-12-21 the owner requested a live CI check on main. [Run 50796105287](https://github.com/6sLOGAN78/TopFit/actions/runs/50796105287) checked `9988eb63eabd496e6f6295dd9c0b811cf1772b00` with the accepted AI reviews and exact retrieval. The [evaluation job](https://github.com/6sLOGAN78/TopFit/actions/runs/50796105287/job/156758264779) verified both digests, migrated the scratch database, loaded the 1,692-row snapshot and ran both checks.

| Check | Baseline | Measured nDCG@10 | Drop | Result |
|---|---:|---:|---:|---|
| Exact search without LLM | 0.5780580004105417 | 0.5780580004105417 | 0 | Passed |
| Temporary regression control | 0.6080580004105417 | 0.5780580004105417 | 0.03 | Rejected with exit 1 as expected |

The gate retains its absolute 0.02 threshold. The verification-only push excluded image publication and deployment.
