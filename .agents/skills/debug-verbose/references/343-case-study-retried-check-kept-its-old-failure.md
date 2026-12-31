## Case study: a retried check kept its old failure in the current-head verifier

**Symptom.** `gh pr checks` showed the newest parity run green, while both pre-merge review verifiers still blocked the same commit.
**Wrong theory.** Rerunning the original failed job would replace its failure in the PR check rollup.
**Evidence.** `[VERIFIER] Agent context parity entry: status='COMPLETED' conclusion='FAILURE' startedAt='2026-12-31T10:47:13Z' good=False`, followed by the same context at `12:15:08Z` with `conclusion='SUCCESS'`; the production `differences()` result still contained `Check is not successful: Agent context parity`.
**Cause.** GitHub's PR status rollup retained both same-head attempts, and the verifier treated every historical attempt as current.
**Fix.** Evaluate only the newest timestamped attempt per check name. Keep the gate closed when duplicate attempts cannot be ordered or disagree at the newest timestamp.
**Lesson.** A retried check is one current context with attempt history. Pin old-failure/new-success, newer-pending and ambiguous duplicate cases.
