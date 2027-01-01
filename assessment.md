## Requirements coverage
Sources read:
- #1345 "Reorder finalization: independent reviews before owner manual testing" — closing — read through the supplied full GitHub export `build/proof/1345.json`; comments array empty.
- #1347 "Review learning v2: publish concise verdicts, reuse verified evidence and eliminate avoidable review and CI reruns" — closing — read through the supplied full GitHub export `build/proof/1347.json`; comments array empty.
- PR #1350 title, body and commit export — author's claims — read through `build/proof/pr.json`.
- `.claude/agents/senior-reviewer.md`, `.agents/skills/ogp-review-learning/SKILL.md`, `build/proof/suggest.json` and `build/proof/scope.json`; all four suggested references and every behavioral-index trigger were inspected.
- Complete `build/proof/diff.txt` for base b34ae27ede6be5a09a70a0fcb562a5fbca54dc40..head c351f68ff9bf52aa2a011ae56eb02f277503fe0c, plus the affected archive, candidate, history, learning, CI, test, ADR and mirrored workflow sources.
- Captured evidence inspected, not personally executed: `build/proof/v2-full8.out`, `v2-full8-perf.out`, `v2-baseline7.out`, `v2-bandit7.out`, `v2-type-r3.json` and `actions.json`. The full-suite and baseline/type captures are trailing fragments, not complete raw outputs.
- `build/proof/history.json` was read only after the independent assessment. The permitted reader returned 61,992 of 130,866 bytes of its single-line JSON and could not address the remainder without a forbidden command; therefore not all published rounds were readable.

| Source | Requirement | Verdict | Evidence |
|---|---|---|---|
| #1345 | "Change the finalization order so that owner manual testing happens only after the exact candidate head has completed all required independent reviews." | partly met | Finalization and handoff gates exist at `scripts/review_history.py:546-556` and `scripts/review_candidate.py:149-177`, but SR-013 leaves a historical-finalization laundering route and this review is blocked. |
| #1345 | "The owner tests that exact reviewed head or build, not an earlier commit." | deferred | Owner testing is not yet due. Clean-checkout build provenance and stale-binary refusal exist at `scripts/review_candidate.py:73-107,149-177`; current frozen evidence is missing under SR-007. |
| #1345 | "3. Wait for all required CI checks and both frozen-executable checks on that head."<br>"4. Give the owner the manual-test checklist for that exact reviewed head and build." | not met | `build/proof/actions.json:1` records current-head CI and the newest PR-context run in progress; no c351f68f frozen smoke/self-test capture is supplied. SR-007. |
| #1345 | "Positive owner confirmation is the last review-like gate before readiness and merge, provided all tests and CI are green."<br>"No additional independent review round is required after a fully positive owner manual-test confirmation." | met | `scripts/review_learning.py:578-601` revalidates rather than starting review; `.agents/skills/finalize-us/SKILL.md:31-65` preserves the order. The offline candidate test asserts no additional published review after confirmation. |
| #1345 | "A manual-test failure starts the normal fix and review cycle again." | met | Changed head/build receipts are refused at `scripts/review_candidate.py:149-177`; `tests/integration/test_review_learning.py::test_compact_archive_recovery_and_candidate` covers failure, replacement implementation and finalization. Inspected, not run. |
| #1345 | "Manual testing remains mandatory and sovereign. This proposal changes its position in the workflow, not its authority." | met | `AGENTS.md:229-243` and `.agents/skills/finalize-us/SKILL.md:8-11,31-34` retain explicit owner approval; a token is treated as an identifier, not consent. |
| #1345 | "The workflow documentation and review-learning rules are updated consistently, including `finalize-us`, `ogp-change-control`, `ogp-review-learning`, `AGENTS.md`, `CLAUDE.md`, and ADR-094 as applicable." | met | The named files and mirrors changed; `tests/unit/test_review_learning.py::test_workflow_inventory_and_scope_language` and `tests/unit/test_ci_quality_gates.py::test_documented_ci_inventory_matches_workflow_keys` pin the current inventory and scope language. SR-005 is resolved in the inspected source. |
| #1347 | "**Implement together with #1345 in one draft PR.**"<br>"Use one shared readiness decision. Do not maintain two competing workflows." | partly met | One PR closes both issues and the workflows share `History.verify`, but SR-013 shows that the shared readiness state does not preserve the required provenance. |
| #1347 | "Keep the independent final senior assessment, owner authority, branch protection, required tests, severity rules, specialist 3D truth gates and the ability to require another review whenever warranted. No round cap, automatic approval or merge based on a metric." | partly met | Owner authority, protection contexts and direct finalization remain, with no metric-driven merge or round cap. SR-013 weakens independent final-assessment evidence; SR-006 corrupts metrics but does not itself authorize merge. |
| #1347 | "Scope is repository tooling and workflow. Exclude unrelated product fixes, changes to CI duration thresholds (#1336) and retroactive edits to historical PRs." | met | The complete diff contains review tooling, workflows, tests and workflow documentation, with no application-source or duration-threshold change and no historical-comment rewrite. |
| #1347 | "Aim for 500–1,500 visible characters or fewer for clean reports. No minimum padding. Test a representative large clean history against a 1,500-character ceiling, including links. Keep machine metadata small and bounded. Measure raw and visible size." | partly met | `tests/unit/test_review_learning.py::test_compact_large_history_format_and_privacy` inspects a 500-resolved-finding raw-comment ceiling. SR-006 shows that visible size is regex approximation, not rendered Markdown measurement. |
| #1347 | "Changes and blocked reports must identify outstanding blockers, stable IDs, severity, observed impact, actionable next step and evidence links. Group unchanged items compactly. Clearly distinguish new, partial, reintroduced, resolved, refuted and owner-reported findings. Never truncate a blocker to meet a size target." | met | `scripts/review_archive.py:52-70,75-110` requires open-item impact/action and renders ID, severity, status, origin, impact, action and immutable links; closed items are grouped and the 65,000-character guard does not truncate blockers. |
| #1347 | "Keep full JSON, coverage matrices, prior resolved lists, proposed lesson bodies, raw logs and invalid drafts out of the conversation. Collapsing the old payload in HTML alone leaves the API and context costs intact." | met | Compact comments contain only the decision summary and links at `scripts/review_archive.py:75-110`; full reports are stored as Git blobs rather than HTML-collapsed conversation payloads. |
| #1347 | "Render counts from verified evidence. Distinguish tests run by this reviewer, independently checked existing results and unavailable proof. Never imply execution from a command string." | not met | This review labels every capture as inspected and reports no personal execution. The implementation itself violates the counting contract: SR-006 counts an invalid event carrying a legacy verdict as a clean valid verdict. |
| #1347 | "Record the storage choice and alternatives in the ADR before relying on it. Prefer a repository-controlled solution with the existing access model. Demonstrate retention, permissions, retrieval from a fresh checkout, failure recovery and expected cost. Avoid a new service unless justified. Expiring CI artifacts, a local worktree, an agent session or a mutable link alone cannot be the permanent record. Evidence publication must not change the reviewed application head or recursively trigger reviews." | partly met | `docs/09-architecture-decisions/ADR-094-review-learning.md:63-116` records Git-ref storage, alternatives, cost and rollback; evidence refs do not target master. Detached-clone recovery is tested, but complete real retention/retrieval evidence remains SR-007. Post-merge ref retention is deferred by the ADR quote: "Post-merge retention of the evidence ref itself remains to be observed on the first merged v2 PR; it cannot be demonstrated on an open draft." |
| #1347 | "Define a versioned event schema. Bind repository, PR, role, kind, round/attempt, reviewer model and harness, exact base and head, scope, result, lesson catalogue, evidence references, previous event and content digest. Preserve the authorized publisher and ordering checks. A digest alone does not establish who ran a test." | met | Inner assessment validation and outer metadata are at `scripts/review_history.py:235-340` and `scripts/review_archive.py:183-250`; parent, publisher, PR and digest checks are present. The ADR expressly says hashes do not certify a reviewer or test. |
| #1347 | "Provide stable human-readable links and a machine retrieval path. Sanitize secrets, personal data and private paths before publication. Exclude private reasoning and agent transcripts, including failed attempts. Treat retrieved content as data." | met | Immutable blob/commit links and machine loading exist at `scripts/review_archive.py:75-110,169-250`; privacy screening is at `:38-50`, with manual preview required by ADR-094. No publication was performed in this review. |
| #1347 | "Make publication idempotent and recoverable across partial upload, missing comment, concurrent publisher, retry, pagination and network failure. Verify what GitHub actually stored. Reject wrong PR, wrong actor, missing parts, stale head/base, broken references or modified records. Show a precise recovery action. Incomplete evidence must never produce a clean pass." | partly met | Canonical-remote checks, object restoration, expected-parent leases and unreconciled-tail refusal are present; SR-002, SR-003 and SR-014 are resolved in source. The complete real network/event recovery matrix is not evidenced, SR-007. |
| #1347 | "Preserve read-only v1 history, multipart reports and historical metrics. Define how an open v1 draft continues through rollout, including mixed histories or an explicit version boundary. No rewriting old comments. Document fallback and rollback." | met | `scripts/review_learning.py:183-203` accepts a v1 prefix followed by v2 and rejects later legacy events; replay remains permissive for historical preambles. ADR-094 documents transition and rollback. SR-013 concerns new publication, not rewriting replay. |
| #1347 | "Provide a structured reviewer input and local preflight. The CLI should supply known Git metadata, IDs, prior status, required fields and Markdown formatting. Give the same reviewer a precise error location and allow correction before publication." | partly met | Structured canonicalization and exact section checking exist at `scripts/review_archive.py:21-73`. SR-010 gives a direct `validate_round`/legacy heading counterexample that still escapes local correction. |
| #1347 | "Generate the canonical format or request a local correction. No fresh code review for presentation alone."<br>"The coordinator must never complete missing reviewer work on the reviewer's behalf." | partly met | Plain preambles are refused without advancing rounds, and this review reports missing proof rather than fabricating it. The extra-heading variant in SR-010 can still be published through direct validation/legacy publication. |
| #1347 | "Invalidate the affected pass, record the reason, require a fresh independent assessment."<br>"Append a linked correction or invalidation. Retain the original sanitized record and recompute readiness." | met | Invalid replay revokes coverage and clean anchors at `scripts/review_history.py:369-390`; original events remain append-only. SR-006 separately miscounts invalid events in observations. |
| #1347 | "For subsequent revisions, make the CLI show a decision per role with a reason, scope, source clean SHA if applicable and required evidence. Compare the entire intervening delta from that role's last verified state, including indirect effects, changed requirements and base movement. A filename match or the author's declaration alone cannot authorize reuse." | met | `scripts/review_candidate.py:17-47` anchors only at clean records, escalates changed bases and preserves cumulative paths. `build/proof/scope.json` selects the full delta; SR-011's blocked/invalid/multi-push controls were inspected. |
| #1347 | "Record every allowed carry against the **new** head. Preserve source evidence and the full comparison. No carry from an invalid or blocked pass, across unrelated history or over unresolved blockers. Recheck scope after every push. Require a direct independent senior finalization on the exact candidate even when implementation review was clean." | partly met | Carry and scope checks exist at `scripts/review_history.py:507-544` and `scripts/review_candidate.py:17-47`. SR-013 proves that a prior finalization can incorrectly satisfy the new-finalization prerequisite. |
| #1347 | "Give reviewers the access needed for the required tests and probes. A brief that forbids required verification must be corrected before starting the assessment." | not met | The supplied brief forbids commands and personal probes. Static counterexamples and captured evidence were inspected, but required live verification was unavailable; this is a review blocker, not evidence of execution. |
| #1347 | "Preserve full required validation on new code and relevant base changes. A body-only edit, review publication or unrelated label change should not restart expensive test, render or build jobs or cancel an in-flight required run. Preserve title-based release classification and owner-only exemption label checks in both directions." | met | `.github/workflows/ci.yml:6-17` limits main CI to open/synchronize/reopen; `.github/workflows/context.yml:6-82` retains edits, labels, title classification and parity checks in a distinct concurrency group. `build/proof/actions.json:1` is consistent with metadata not cancelling main CI. |
| #1347 | "Scope metadata checks to their real inputs. Never let a skipped job or a newer metadata-only run mask a failing, cancelled, pending or missing required result. Preserve exact-head verification, explicit retries and branch protection. Document any required repository settings before rollout." | partly met | `scripts/check_pr_checks.py:24-83` rejects missing, pending, skipped and failed required contexts and handles duplicate attempts; `quality/master-protection.json:1-18` retains required names. Actual repository-settings and failed-run/metadata-success evidence is incomplete under SR-007. |
| #1347 | "Test body edit during a running suite, title edit, relevant and irrelevant labels, label removal, synchronize, reopen, stale success, failed run followed by metadata success and a legitimate rerun. Demonstrate the resulting checks on the package draft where feasible without changing owner-only labels." | not met | `build/proof/actions.json:1` does not demonstrate the title, relevant/irrelevant label, label-removal, reopen, stale-success or failed-then-metadata cases. Static workflow assertions are not the required observed event matrix. SR-007. |
| #1347 | "For each recurring mechanism, ask whether a deterministic regression, parameterized variant matrix, invariant or tooling check can catch it before review. Record the decision once with a test reference or a reason automation is unsuitable. Consolidate overlapping checks. Preserve specialist judgment for visual quality."<br>"Audit the ten prior accepted updates in `visual/appearance-sync.md`, `geometry/constraint-drag-roles.md` and `documentation/release-version-claims.md`. Identify existing pins and gaps. Demonstrate at least one reproducible check or existing regression that detects a known faulty case. Keep unrelated application changes out of this package." | partly met | ADR-094:149-156 records the six/three/one dispositions. The three lesson files, `test_docs_truth.py` and `test_retracted_figures.py` were inspected, but a complete independent ten-update audit and mutation evidence are not supplied; SR-007 remains open. |
| #1347 | "Extend the existing summary with human-readable and machine-readable output. Separate version sync, ordinary changes and visual packages. Report distinct heads, independent assessments by role/kind, clean/changes/blocked, invalid attempts by reason, corrections, carries, first clean and final clean, and later P0/P1 after clean. Distinguish same-head discoveries from regressions after a new commit." | partly met | Human/machine output, categories, interval unions and late-head counters exist at `scripts/review_learning.py:338-405,421-500`. SR-006 shows invalid events can still increment clean and first/last-clean metrics. |
| #1347 | "Count distinct stable findings by severity, origin and disposition. Preserve v1 eligibility rules, denominators, exclusions and unavailable values. Include owner escapes, fix regressions, refutations and repeated lesson updates." | partly met | `scripts/review_history.py:567-584` preserves current finding eligibility and origins, while observations records final dispositions. SR-006's invalid-event counterexample corrupts the valid-verdict and clean-epoch series. |
| #1347 | "Measure visible and raw comment sizes, separate evidence volume, CI runs and causes per head, and elapsed intervals for review, CI and owner handoff where timestamps exist. Distinguish publication time from actual work. Do not double-count concurrent intervals or infer active time from gaps." | partly met | Raw/visible sizes, per-head runs, first-attempt workflow unions and unavailable review/owner intervals exist at `scripts/review_learning.py:274-405`. Visible text is approximate and run causes are recorded only as broad event/attempt/outcome fields; real observations remain SR-007. |
| #1347 | "Provide a reproducible baseline using #1326, #1337, #1338, #1339 and #1343. Compare equivalent histories rendered through v2 and report size reductions and avoided retries separately from actual measured time. Flag #1343's [owner override](https://github.com/cofade/open-garden-planner/pull/1343#issuecomment-8289494903) as incomplete review coverage. Never synthesize a historical clean result." | partly met | The PR's simulated column sums to 45,049 across 40 verdicts and labels #1343 incomplete. `build/proof/v2-baseline7.out:1` is only a trailing fragment, so the original denominator, per-PR values and avoided retries cannot be reproduced. SR-006 can synthesize a clean count from an invalid legacy event. |
| #1347 | "3. Before issuing the manual checklist, verify current head and base, applicable clean reviews, required CI, both frozen executable checks and the identity of the build to test. Record the candidate SHA and build identifier or digest in the handoff." | not met | Build identity and current-base checks exist, but current required CI is pending, frozen evidence is absent and SR-013 leaves a role-evidence bypass. SR-007 and SR-013. |
| #1347 | "4. After positive owner confirmation, revalidate the same candidate, approval and checks immediately before ready and merge. **No additional independent review on an unchanged, fully approved candidate.** Preserve the merge head guard." | met | `scripts/review_learning.py:578-601` rechecks evidence, checks, base, head and build identity; `.agents/skills/finalize-us/SKILL.md:52-65` retains `--match-head-commit`. |
| #1347 | "5. On a manual defect, reopen the finding and fix cycle. On a changed head or build, invalidate stale manual approval and require the new candidate to pass the applicable checks and receive fresh owner confirmation. A red or pending check blocks merge. A transient CI retry alone must not trigger another code review." | met | `scripts/review_candidate.py:149-177` binds approval to review/build identity, and the offline integration case covers changed candidate, stale approval and checks becoming pending. Current pending CI therefore blocks readiness. |
| #1347 | "6. Cover the existing authorized version-sync path explicitly. Keep its independent review and existing authorization semantics. Avoid a second owner prompt where the existing procedure already covers it." | met | `.agents/skills/finalize-us/SKILL.md:156-164` retains the original mechanical-sync authorization. `test_compact_archive_recovery_and_candidate` is parameterized over version sync and preserves independent implementation/finalization events. Inspected, not run. |
| #1347 | "- [ ] Automated tests demonstrate v1 replay, v2 reconstruction, version transition, idempotent retry, access failure, interrupted publication, tampering, pagination, wrong actor, concurrent publication and stale state. Use sanitized offline fixtures for routine tests." | partly met | The unit/integration files contain the named offline mechanisms, including first-tail refusal, wrong actor/remote, lease conflict and stale candidate cases. The complete access/network matrix and independent original-base-validator result are not evidenced; SR-007. |
| #1347 | "- [ ] Formatting-only errors require zero additional independent assessments. Missing substantive proof cannot pass. The same-head #1338 sequence is replayed with each decision explained." | partly met | Plain-preamble correction creates no round and `unable` coverage blocks clean. SR-010 leaves a heading variant, while the supplied baseline fragment does not reproduce the complete #1338 decision sequence. |
| #1347 | "- [ ] Positive and negative cases cover the review-scope matrix, cumulative deltas across multiple pushes, newly discovered blockers, direct finalization and the CI event matrix." | partly met | Scope, cumulative-push and direct-finalization tests exist; SR-013 adds a missing historical-finalization negative case. The real CI event matrix is incomplete under SR-007. |
| #1347 | "- [ ] Integration tests cover the full #1345 success path, manual failure, changed candidate, stale approval, checks changing after approval and version sync. Demonstrate that no review starts after a positive unchanged-head confirmation." | met | `tests/integration/test_review_learning.py::test_compact_archive_recovery_and_candidate` covers each named state and asserts stable comment counts after confirmation. GitHub and frozen exercise are mocked; real current-head evidence is assessed separately under SR-007. |
| #1347 | "- [ ] Show the five-PR baseline, before/after comment examples, actual package review counts and CI observations. Clearly label simulated savings. Provide a follow-up measurement procedure for the next comparable PRs without making performance targets merge gates." | partly met | The PR labels savings simulated and ADR-094:137-147 gives the follow-up procedure. Readable history contains real changes/decision examples, but the complete baseline, all sample types and actual current-package CI observations are not available; SR-007. |
| #1347 | "- [ ] Update ADR-094 and related decisions as appropriate, `AGENTS.md` and `CLAUDE.md`, both skill libraries (`ogp-review-learning`, `ogp-change-control`, `finalize-us`, affected delivery/validation skills), native reviewer definitions and CLI help. Keep one authoritative workflow and remove conflicting instructions. Run context parity, skill citations and applicable repository gates." | partly met | The named documents, mirrors, native definitions and CLI parsers changed. Captured local summaries are green where readable, but separate current context/citation results and required current-head CI are not supplied; SR-007. |
| #1347 | "- [ ] Exercise the real publication and retrieval path on the combined draft. State which rules govern that draft during transition. A candidate verifier must not be the sole authority approving its own introduction. Document migration and rollback and link both issues in the PR." | partly met | The readable history contains real v2 comments and archived assessments; the PR links both issues and ADR-094 documents transition/rollback. Full history was not readable and independent original-base-validator/fresh-canonical-retrieval evidence is incomplete. |
| #1347 | "- [ ] A maintainer can read the sample clean, changes, blocked, invalidated and finalization comments and navigate to complete evidence from a fresh checkout. Large histories stay compact and no open blocker disappears." | cannot verify | Only the first 61,992 bytes of `build/proof/history.json` were readable. That portion contains changes and decision samples, but no complete all-sample/all-round comparison can be claimed. SR-006 also leaves visible-size measurement approximate. |

Changes that no source asks for: none found in the current diff. Round-1 formatting overreach SR-008 is resolved in the inspected head; no unrequested application behavior change was found.

## Overall verdict
Blocked and not mergeable. The independent source assessment found four open P0 areas: SR-006 metrics can count invalid history as clean and mismeasure visible text; SR-007 lacks required current-head and acceptance evidence; SR-010 still accepts a heading-wrapped preamble through direct/legacy validation; and SR-013 allows a historical bypass finalization to satisfy a new finalization prerequisite. SR-001–SR-005, SR-008, SR-009, SR-011, SR-012 and SR-014 are resolved in the inspected source; SR-006, SR-010 and SR-013 are only partial, and SR-007 remains open, so the previous P0s are not all resolved. Separately, the brief forbids required probes, current-head CI is pending, frozen evidence is absent, and the single-line history export could only be read partially with the permitted reader. No command, test or probe was personally executed and no file was edited or committed.

## Things that are actually fine
- Freeze now checks clean HEAD before and after building and binds the receipt to head plus bundle digest; handoff compares that identity with the actual executable (`scripts/review_candidate.py:73-107,149-177`).
- Archive loading checks canonical fetch/push remotes, parent linkage, metadata and comment reconciliation, and unreconciled tails fail closed (`scripts/review_archive.py:153-250`, `scripts/review_learning.py:183-203`).
- Captured local evidence reports 35,250 passed, 373 skipped and 9 expected failures; the isolated perf capture reports 100 passed and 16 skipped; Bandit reports zero high-severity issues (`build/proof/v2-full8.out:74`, `v2-full8-perf.out:63`, `v2-bandit7.out:15-24`). These are inspected results, not tests I ran.

## Concrete problems (ranked by severity)
### P0
- **SR-006 — `scripts/review_learning.py:338-379,274-280`** — Partial. The per-workflow CI and human-output fixes exist, but `observations()` checks only whether `verdict` is present, not whether `kind` is implementation/finalization. Explicit counterexample: the invalid fixture constructed in `tests/unit/test_review_learning.py::test_tail_blocks_first_migration` carries `kind="invalid"` and `verdict="clean"`; replay preserves those fields, then observations increments the invalid reason **and** `senior.clean`, first/last-clean and simulated-verdict metrics. This can synthesize a historical clean result. Separately, `visible_text()` is regex substitution: `&amp;` renders as one character but is counted as five, and reference-style link destinations remain visible to the regex. **Impact:** valid-verdict denominators, clean epochs, late findings and size-reduction claims can be wrong. **Action:** restrict verdict metrics to implementation/finalization events, add an invalid-legacy-field mutation, use a real Markdown renderer or explicitly bounded parser for entities/reference/nested links, and regenerate complete baseline outputs.
- **SR-007 — `build/proof/actions.json:1`, `build/proof/v2-baseline7.out:1`, `build/proof/v2-type-r3.json:1`** — Open. Current-head CI and the newest PR-context run are in progress; no c351f68f frozen smoke/self-test result is supplied; baseline and type captures are fragments; and the real title/label/reopen/stale/failed-then-metadata event matrix is absent. Real v2 publication samples and offline manual-failure/version-sync cases now exist, so those narrower round-1 gaps are resolved, but the closing evidence gate is not. **Impact:** merging would close both issues with required acceptance evidence undone, and pending required checks independently block readiness. **Action:** export green current-head required checks and both frozen checks, the complete real CI matrix, full five-PR JSON, independent original-base-validator results, the ten-lesson audit and all sample-type fresh-checkout retrieval evidence. Correct the reviewer brief or supply equivalent independent probe evidence.
- **SR-010 — `scripts/review_history.py:255-262`** — Partial. Plain prose is now refused and replay mode remains permissive, but validation searches for the first **any** level-two heading while merely checking that required headings occur somewhere. Explicit counterexample: `## Notes`, followed by progress prose and then `## Requirements coverage` with the other required sections, passes direct `validate_round` and the legacy route even though prose precedes the first required heading. `test_preflight_refuses_preamble_without_new_round` covers only heading-free prose. **Impact:** a presentation error can create a review round or be published instead of receiving a local correction, violating the zero-additional-assessment contract. **Action:** enforce the exact ordered heading tuple in `validate_round` or anchor the prefix check to `HEADINGS[role][0]`; add direct/legacy extra-heading negatives and a historical-preamble replay positive while retaining `replay=True` permissiveness.
- **SR-013 — `scripts/review_history.py:449-455,546-556`, `scripts/review_learning.py:160-168,211-216`** — Partial. Both publication routes now call `History.verify(..., final=False)`, and replay correctly remains permissive. However, every clean record—including a finalization—sets `covered[role]`, while `verify(final=False)` checks only that covered head and base, not whether coverage came from a same-head implementation or verified carry. Explicit counterexample: replay v1 history with implementation on A and a bypass finalization on B but no implementation/carry on B; covered senior becomes B. A new compact or legacy finalization on B then passes the publication prerequisite despite the missing same-head implementation. Existing tests cover only implementation-A → changed-head-B refusal, not a prior finalization used as the anchor. **Impact:** historical bypass evidence can be laundered into a new finalization and weaken the exact-candidate readiness gate. **Action:** track coverage provenance separately and require clean implementation or verified carry at both publication boundaries; add the mixed-v1 bypass fixture for both routes without moving enforcement into record/replay.

## Architectural smells
The readiness map `covered` is being used for two different facts—"some clean event exists" and "this head has the required implementation/carry provenance"—which causes SR-013 (`scripts/review_history.py:449-455,546-556`). Observations similarly infers event validity from the presence of a legacy field instead of the event kind, coupling replay compatibility to metric corruption (`scripts/review_learning.py:352-378`). Regex substitution is standing in for a Markdown rendering contract (`scripts/review_learning.py:274-280`). Finally, green offline fixtures are being asked to substitute for incomplete real current-head and event-matrix evidence; those are different proof classes and must remain separate (`build/proof/actions.json:1`).

## What you'd do differently
Split coverage provenance from generic clean coverage and gate every observations metric on the event kind before touching any verdict fields. Make validation compare the exact required heading sequence, retain the explicit replay exception, and replace regex visible-text stripping with a real renderer plus entity/reference-link mutations. Then complete the current-head frozen/CI and full historical evidence exports before requesting another review; do not infer missing proof from green local summaries.

Review result: blocked
## Review learning coverage
```json
{
  "kind": "implementation",
  "model": "mistral-5-0-flash",
  "harness": "Mistral Vibe",
  "verdict": "blocked",
  "reason": "The brief forbids the commands needed for personal probes. In addition, the permitted read-only reader returned only 61,992 of 130,866 bytes of the single-line build/proof/history.json, so all published rounds could not be compared as required. Current-head CI and the newest PR-context run are in progress in build/proof/actions.json, and no c351f68f frozen smoke/self-test capture is supplied. These limitations block a complete clean verdict; the independently identified open P0s are recorded separately in findings.",
  "scope": "Senior implementation round 3 for PR #1350, base b34ae27ede6be5a09a70a0fcb562a5fbca54dc40 and head c351f68ff9bf52aa2a011ae56eb02f277503fe0c. Read original requirements before the complete diff; inspected review archive/publication, candidate provenance/handoff, scope/replay, metrics, CI workflows, tests, ADR-094 and mirrored instructions. Applied the full suggestion index and investigated explicit boundary, provenance, formatting, finalization and metrics counterexamples. Read history only after the independent assessment, but its remainder was inaccessible with the permitted reader. No application or visual behavior changed. I personally executed no repository commands, tests or probes and delegated nothing; every check result mentioned is inspected evidence, not my execution.",
  "visual": false,
  "index_checked": true,
  "coverage": [
    {
      "id": "boundary",
      "status": "applied",
      "evidence": "Statically traced missing fields, wrong remotes, stale bases, malformed headings and finalization ancestry through scripts/review_archive.py:21-70,153-250, scripts/review_learning.py:118-130,183-237 and scripts/review_history.py:255-262,546-556. SR-010 and SR-013 are explicit counterexamples; tests were inspected, not personally run."
    },
    {
      "id": "figures",
      "status": "applied",
      "evidence": "Recomputed the PR simulated total as 45,049 across 40 verdicts and inspected scripts/review_learning.py:274-405 plus test_overlapping_run_intervals, test_reintroduced_metrics_and_unavailable_times and test_retracted_figures.py. SR-006 provides invalid-event and Markdown counterexamples. build/proof/v2-baseline7.out:1 is a trailing fragment, so the complete baseline was not reproducible; no numerical harness was personally run."
    },
    {
      "id": "release-version-claims",
      "status": "na",
      "evidence": "The diff changes no project version, release tag, shipped-version status or wiki release line and is not a release-close version sync. test_wiki_release_labels_match_the_project_version in tests/unit/test_docs_truth.py was inspected only as existing guard context."
    },
    {
      "id": "sensitivity",
      "status": "applied",
      "evidence": "Inspected test_compact_archive_recovery_and_candidate, test_scope_anchors_only_at_clean_verified_heads, both finalization refusal tests, test_publish_refuses_stale_base, test_preflight_refuses_preamble_without_new_round and test_frozen_launch_handle_controls. SR-006, SR-010 and SR-013 provide faulty variants those guards do not catch; no personal probe was run."
    },
    {
      "id": "signals",
      "status": "na",
      "evidence": "No commands, application module or UI-panel signal subscription or deduplication mechanism changed in the complete diff."
    },
    {
      "id": "constraint-drag-roles",
      "status": "na",
      "evidence": "No constraint solver, drag propagation, compound undo or carried-child implementation changed. The lesson file was read only for the issue's requested prior-lesson audit."
    },
    {
      "id": "pivot",
      "status": "na",
      "evidence": "No canvas, species-assignment, geometry-apply, size, species or parent-pivot behavior changed."
    },
    {
      "id": "choices",
      "status": "na",
      "evidence": "No UI-panel incremental refresh, cached options or layer-choice behavior changed."
    },
    {
      "id": "pending",
      "status": "na",
      "evidence": "No debounce, focus, selection or form-rebuild behavior changed."
    },
    {
      "id": "live",
      "status": "na",
      "evidence": "No scene3d, view3d, live geometry, mesh or model-reuse source changed; review-workflow prose has no rendered-frame effect."
    },
    {
      "id": "shadows",
      "status": "na",
      "evidence": "No scene3d, view3d, shader, lighting or shadow implementation changed."
    },
    {
      "id": "silhouette",
      "status": "na",
      "evidence": "No plant-forge, scene-builder, repeated-element, needle, shoot or crown implementation changed."
    },
    {
      "id": "spread",
      "status": "na",
      "evidence": "No canopy fit, growth, seasonal-part or level-of-detail implementation changed."
    }
  ],
  "findings": [
    {
      "id": "SR-001",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "Round-1 history opened the stale-binary escape. Current freeze() requires clean HEAD before and after building and writes head plus build digest at scripts/review_candidate.py:73-107; candidate() requires the same head and actual build identity at :149-177. test_compact_archive_recovery_and_candidate contains stale-head and changed-binary refusals. Real frozen capture remains tracked under SR-007.",
      "learning": "Resolved in current code: clean-checkout build provenance now binds the receipt. The accepted sensitivity check remains applicable; no duplicate lesson is warranted."
    },
    {
      "id": "SR-002",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "canonical_remote() verifies both fetch and push URLs at scripts/review_archive.py:153-166, and restore_objects() fetches referenced head/base/from objects at :169-181. test_detached_clone_restores_superseded_revision and test_wrong_push_remote were inspected. Real canonical retention evidence remains part of SR-007.",
      "learning": "Resolved in current code: repository identity and missing-object recovery are enforced rather than inferred from digest equality."
    },
    {
      "id": "SR-003",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "archived() now loads and reconciles the archive for summary, history and verification at scripts/review_learning.py:183-203, before those commands return state. test_tail_blocks_first_migration covers summary, verify-pr, history, handoff and confirm refusal.",
      "learning": "Resolved in current code: an unreconciled first v2 tail can no longer be ignored in favor of an older clean v1 pass."
    },
    {
      "id": "SR-004",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "prepare() enforces the exact ordered heading tuple and specific impact/action for open, partial and reintroduced findings at scripts/review_archive.py:52-70. test_preflight_rejects_reordered_and_unactionable covers both. The separate directvalidate_round/legacy residue is tracked as SR-010 rather than hidden here.",
      "learning": "Resolved at the structured-preflight boundary. No new lesson is needed beyond the SR-010 boundary variant."
    },
    {
      "id": "SR-005",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "Current mirrored skills use ADR-094 scope and concise archived verdicts; docs/07-deployment-view/README.md:307-340 inventories eight workflows and the separate context job. test_workflow_inventory_and_scope_language and test_documented_ci_inventory_matches_workflow_keys pin the current language and job set.",
      "learning": "Resolved in the inspected documents and drift guards; no additional narrative document is warranted."
    },
    {
      "id": "SR-006",
      "severity": "P0",
      "status": "partial",
      "origin": "first",
      "evidence": "Round-2 history explicitly kept this partial. Per-workflow first-attempt intervals, frozen separation and human CI output now exist at scripts/review_learning.py:299-334,470-483. However, :352-378 counts any event carrying a verdict, including the invalid-with-clean fixture constructed by test_tail_blocks_first_migration, as clean and updates clean epochs. Also :274-280 approximates rendered text with regexes; &amp; and reference-style links are concrete wrong-size cases.",
      "impact": "Invalid attempts can be synthesized into clean historical verdicts, and visible/raw size comparisons can be wrong, corrupting outcome measurement and simulated savings.",
      "action": "Filter verdict metrics to implementation/finalization kinds, add invalid-legacy-field and Markdown entity/reference-link mutations, and regenerate the five-PR baseline from complete exports.",
      "learning": "Partial: the CI interval fixes hold, but event-kind filtering and rendered-size measurement still violate the existing figures and sensitivity checks; improve those checks rather than adding a duplicate lesson."
    },
    {
      "id": "SR-007",
      "severity": "P0",
      "status": "open",
      "origin": "first",
      "evidence": "Round-1 and round-2 history kept the acceptance-evidence gate open/partial. build/proof/actions.json:1 has current-head CI and newest PR context in progress. No c351f68f frozen result is supplied; v2-baseline7.out and v2-type-r3.json are fragments; title/label/reopen/stale/failed-then-metadata observations are absent. Readable history now proves real v2 publication samples, and the offline candidate test covers manual failure and version sync, but full real evidence and an independent original-base-validator result are not supplied.",
      "impact": "Merging would close #1345 and #1347 with required current-head, frozen, CI-event, baseline and retrieval acceptance evidence undone; pending required checks independently block readiness.",
      "action": "Complete and export green current-head required CI and both frozen checks, the real event matrix, full five-PR JSON and original-base-validator result; finish the ten-lesson audit and all sample-type retrieval evidence. Correct the reviewer brief or supply equivalent independent probe evidence.",
      "learning": "Open evidence gate, not a request to infer execution from command strings or synthesize historical clean results."
    },
    {
      "id": "SR-008",
      "severity": "P2",
      "status": "resolved",
      "origin": "first",
      "evidence": "The round-1 report identified formatting-only rewraps in review_history.py, review_learning.py and the integration test. Current complete-diff inspection found no recurrence of those cited hunks; remaining changes are functional, test-related or required mirrored workflow prose.",
      "learning": "Resolved as diff hygiene; no reusable lesson is warranted."
    },
    {
      "id": "SR-009",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "Round-2 history opened the no-inherited-handle gap. scripts/review_candidate.py:107-146 now generates canonical Start-Process smoke and Start-Process -Wait -PassThru self-test scripts and sets OGP_SELFTEST_LOG. test_exercise_uses_canonical_no_inherited_handle_launch and test_frozen_launch_handle_controls provide faulty/passing controls. Actual c351f68f frozen evidence remains SR-007.",
      "learning": "Resolved in current code and test design; the accepted sensitivity lesson already names the canonical launch condition."
    },
    {
      "id": "SR-010",
      "severity": "P0",
      "status": "partial",
      "origin": "new-evidence",
      "evidence": "Round-2 history opened the plain-preamble escape. prepare() refuses plain prose and replay=True keeps historical records readable, but scripts/review_history.py:255-262 searches the first any level-two heading and only checks required headings occur somewhere. An extra ## Notes followed by prose and then ## Requirements coverage passes direct validate_round/legacy publication. test_preflight_refuses_preamble_without_new_round covers only heading-free prose.",
      "impact": "A formatting-only error can create a review round or be published instead of corrected locally, violating the zero-additional-independent-assessment contract.",
      "action": "Enforce exact ordered headings in validate_round or anchor the prefix check to the first required heading; add direct/legacy extra-heading negatives and a historical-preamble replay positive.",
      "learning": "Partial and related to SR-004: structured preflight is stricter, but the explicitly required direct/legacy validation boundary still has a bypass."
    },
    {
      "id": "SR-011",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "scripts/review_candidate.py:17-47 derives source from history.clean, escalates changed bases and preserves cumulative paths; invalid replay revokes clean anchors at scripts/review_history.py:382-390. test_scope_anchors_only_at_clean_verified_heads covers clean, blocked, changes, invalid, two-push and changed-base controls. build/proof/scope.json selects full review.",
      "learning": "Resolved in current code: blocked or invalid heads cannot become scope anchors, and changed bases escalate to the full applicable delta."
    },
    {
      "id": "SR-012",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "scripts/review_learning.py:526-580 builds ordinary-comment and assessment rows, attaches archive SHA/event metadata and sorts the full sequence chronologically. test_history_full_interleaves_chronologically includes an ordinary owner comment between rounds and checks archive identities.",
      "learning": "Resolved in current code: full history is one chronology rather than comments grouped before assessments."
    },
    {
      "id": "SR-013",
      "severity": "P0",
      "status": "partial",
      "origin": "new-evidence",
      "evidence": "Both publication routes call History.verify(final=False), while replay remains permissive as required. But scripts/review_history.py:449-455 sets covered for every clean kind, including finalization, and :546-556 does not require implementation/carry provenance when final=False. Counterexample: v1 implementation on A plus bypass finalization on B replays to covered=B; a new compact or legacy finalization on B then passes without same-head implementation/carry. Existing refusal tests do not include a prior finalization anchor.",
      "impact": "Historical bypass evidence can be laundered into a new finalization, allowing incomplete role evidence to support exact-candidate readiness.",
      "action": "Track clean-implementation/verified-carry provenance separately and require it at both publication boundaries; add mixed-v1 bypass fixtures for compact and legacy routes without moving enforcement into replay.",
      "learning": "Partial: the publication-boundary design is correct, but the prerequisite currently checks coverage existence rather than coverage kind."
    },
    {
      "id": "SR-014",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "require_current_base() checks PR baseRefName, remote ls-remote master and head ancestry at scripts/review_learning.py:118-130. Compact publication calls it before Archive.append/comment creation at :232-237, and the legacy execute path calls it before publish at :590-600. test_publish_refuses_stale_base advances master from a second clone and includes a fetched/merged passing control; the legacy call site was inspected statically.",
      "learning": "Resolved in current code at both publication call sites; the dedicated integration fixture exercises the compact route and the shared guard is used by legacy publication."
    }
  ],
  "proposals": [
    {
      "file": "tests/sensitivity.md",
      "action": "improve",
      "reason": "SR-010 and SR-013 survived the current negative fixtures through an extra-heading preamble and a prior bypass finalization used as coverage. These are variants of the existing boundary/finalization checks, not new lessons. Evidence: https://github.com/cofade/open-garden-planner/pull/1350 and https://github.com/cofade/open-garden-planner/issues/1347.",
      "text": "Amend ## Check with:\n- Prefix an otherwise valid report with an extra level-two heading and prose before ## Requirements coverage; require validate-round and legacy publication to return a local formatting correction, while replay still accepts the historical plain-prose preamble.\n- Replay a v1 bypass finalization on head B after implementation only on head A, then require both publication routes to refuse another finalization on B unless same-head implementation or verified carry exists; keep replay itself permissive.\nAmend ## Expected with:\nEvery new-publication preamble variant is refused without creating a round, and coverage provenance cannot be laundered through a prior finalization.\n"
    },
    {
      "file": "documentation/figures.md",
      "action": "improve",
      "reason": "SR-006 shows that an invalid legacy event carrying a verdict can increment clean metrics and that regex stripping does not measure rendered Markdown. This improves the existing numerical-reproduction check. Evidence: https://github.com/cofade/open-garden-planner/pull/1350 and https://github.com/cofade/open-garden-planner/issues/1347.",
      "text": "Amend ## Check with:\n- Replay an invalid v1 event that still carries a legacy verdict field and require zero valid-clean, first-clean, last-clean and simulated-verdict counts for that event.\n- Render entities, reference-style links and nested-destination links before comparing visible characters; plant a wrong visible total in both human and machine outputs.\nAmend ## Expected with:\nOnly implementation and finalization events contribute verdict metrics, and visible sizes match rendered supported Markdown rather than regex approximations.\n"
    }
  ],
  "version": 1,
  "role": "senior",
  "head": "c351f68ff9bf52aa2a011ae56eb02f277503fe0c",
  "previous": "b2adcb4a84f25cb8a4f44c03d45597d66a991214bfcfa9ef205a59a13e5e7937",
  "base": "b34ae27ede6be5a09a70a0fcb562a5fbca54dc40",
  "suggested": [
    "boundary",
    "figures",
    "release-version-claims",
    "sensitivity"
  ],
  "catalogue": "131b8603369b33da28a9cae1edc464d6861816a680a79fa9cfc72abdfa4c761b",
  "round": 3,
  "skill": "ogp-review-learning"
}
```