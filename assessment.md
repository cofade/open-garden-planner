## Requirements coverage
Sources read:
- #1345 "Reorder finalization: independent reviews before owner manual testing" — closing — read through the supplied full GitHub export build/proof/1345.json; comments array empty.
- #1347 "Review learning v2: publish concise verdicts, reuse verified evidence and eliminate avoidable review and CI reruns" — closing — read through the supplied full GitHub export build/proof/1347.json; comments array empty.
- PR #1350 title, body and commit export — author's claims — read through build/proof/pr.json.
- Complete diff and suggestion export — build/proof/diff.txt and build/proof/suggest.json, including every behavioral-index trigger and all four suggested references.
- Published history — build/proof/history.json read after independent assessment; comments array empty, so there are no prior rounds to classify.
- Captured checks — build/proof/v2-full.out, v2-unit2.out, v2-ciunit.out, v2-lint3.out, v2-context3.out, v2-parity.out, v2-bandit.out, v2-typing3.out, v2-test4.out, v2-frozen.out, v2-full-perf.out and v2-walk.out inspected as evidence only; none was personally executed.

| Source | Requirement (verbatim quote) | Verdict | Evidence |
|---|---|---|---|
| #1345 | "Change the finalization order so that owner manual testing happens only after the exact candidate head has completed all required independent reviews."<br>"The owner tests that exact reviewed head or build, not an earlier commit." | not met | SR-001: scripts/review_candidate.py:77-97 has no source-to-binary provenance. |
| #1345 | "1. Implement the change and run the local quality gates."<br>"2. Complete the required independent implementation, 3D (when applicable), and finalization reviews on the exact candidate head. Resolve findings and repeat reviews until they are clean." | partly met | Captured local gates are green where complete, but this independent round has open P0s. Finalization is enforced at scripts/review_candidate.py:83 and scripts/review_history.py:538-546. |
| #1345 | "3. Wait for all required CI checks and both frozen-executable checks on that head." | partly met | scripts/review_learning.py:476-494 rechecks required checks and scripts/review_candidate.py:66-74 exercises smoke and self-test, but SR-001 leaves the binary's head unproven. build/proof/v2-frozen.out is only an inspected two-line capture. |
| #1345 | "4. Give the owner the manual-test checklist for that exact reviewed head and build."<br>"5. The owner performs the manual tests." | deferred | Deferred by #1345's own sequence until a clean exact-candidate handoff; SR-001 means the current build identity is not trustworthy and owner testing is not yet due. |
| #1345 | "6. If every manual check passes and all tests and CI remain green, mark the pull request ready and merge directly using the verified head. No further review round is required after the positive owner confirmation."<br>"Positive owner confirmation is the last review-like gate before readiness and merge, provided all tests and CI are green."<br>"No additional independent review round is required after a fully positive owner manual-test confirmation." | met | .agents/skills/finalize-us/SKILL.md:31-34,52-65 and scripts/review_learning.py:476-494 preserve confirmation followed by revalidation, not another review. |
| #1345 | "7. If manual testing finds a defect, return to implementation and repeat the relevant review and CI gates before requesting another owner confirmation."<br>"A manual-test failure starts the normal fix and review cycle again." | partly met | Changed heads and builds invalidate receipts at scripts/review_candidate.py:98-105, but SR-005 documents a conflicting full-branch review rule and SR-007 lacks the explicit manual-failure integration case. |
| #1345 | "Manual testing remains mandatory and sovereign. This proposal changes its position in the workflow, not its authority." | met | AGENTS.md:229-243 and .agents/skills/finalize-us/SKILL.md:8-11,31-34 retain explicit owner approval. |
| #1345 | "The workflow documentation and review-learning rules are updated consistently, including `finalize-us`, `ogp-change-control`, `ogp-review-learning`, `AGENTS.md`, `CLAUDE.md`, and ADR-094 as applicable." | not met | SR-005 cites direct contradictions in change-control, deliver-package, validation-and-qa and deployment documentation. |
| #1347 | "A maintainer opening the PR should see the verdict, what changed, what remains unsafe and how to inspect the evidence within seconds. A reviewer should spend the next round looking for defects and testing fixes. Tooling should take care of formatting, history, links and repeated metadata." | partly met | Compact rendering exists at scripts/review_archive.py:75-110, but SR-002, SR-004 and SR-007 leave retrieval, required blocker content and real rehearsal incomplete. |
| #1347 | "**Implement together with #1345 in one draft PR.**"<br>"Use one shared readiness decision. Do not maintain two competing workflows." | partly met | PR #1350 closes both issues, but SR-001 and SR-005 leave the shared readiness decision and its documentation inconsistent. |
| #1347 | "Keep the independent final senior assessment, owner authority, branch protection, required tests, severity rules, specialist 3D truth gates and the ability to require another review whenever warranted. No round cap, automatic approval or merge based on a metric." | met | History.verify still requires direct finalization and role evidence; no metric-driven merge or round cap was added. Owner authority remains explicit in AGENTS.md:229-243. |
| #1347 | "Scope is repository tooling and workflow. Exclude unrelated product fixes, changes to CI duration thresholds (#1336) and retroactive edits to historical PRs." | met | The diff contains review tooling, workflows, tests and workflow documentation, with no application-source or CI-duration-threshold change. SR-008 notes only formatting overreach. |
| #1347 | "Aim for 500–1,500 visible characters or fewer for clean reports. No minimum padding. Test a representative large clean history against a 1,500-character ceiling, including links. Keep machine metadata small and bounded. Measure raw and visible size." | partly met | scripts/review_archive.py:75-110 and test_compact_large_history_format_and_privacy implement compact clean output and bounded markers; SR-006 leaves the measurement contract incomplete. The test was inspected, not run. |
| #1347 | "Changes and blocked reports must identify outstanding blockers, stable IDs, severity, observed impact, actionable next step and evidence links. Group unchanged items compactly. Clearly distinguish new, partial, reintroduced, resolved, refuted and owner-reported findings. Never truncate a blocker to meet a size target." | not met | SR-004: open findings need neither impact nor action, and the renderer substitutes generic text. No blocker truncation was found. |
| #1347 | "Keep full JSON, coverage matrices, prior resolved lists, proposed lesson bodies, raw logs and invalid drafts out of the conversation. Collapsing the old payload in HTML alone leaves the API and context costs intact."<br>"Publish concise decisions, carry reasons and invalidations where they affect the audit trail or current approval. Avoid separate comments repeating the same resolution. Show the difference between a clean role verdict and overall merge readiness."<br>"Render counts from verified evidence. Distinguish tests run by this reviewer, independently checked existing results and unavailable proof. Never imply execution from a command string." | partly met | Compact comments link to archived assessments and say 'Role verdict only. Check readiness separately.' SR-002 and SR-007 prevent endorsing the complete publication and evidence path; this review expressly labels all captured checks as inspected. |
| #1347 | "Record the storage choice and alternatives in the ADR before relying on it. Prefer a repository-controlled solution with the existing access model. Demonstrate retention, permissions, retrieval from a fresh checkout, failure recovery and expected cost. Avoid a new service unless justified. Expiring CI artifacts, a local worktree, an agent session or a mutable link alone cannot be the permanent record. Evidence publication must not change the reviewed application head or recursively trigger reviews." | partly met | docs/09-architecture-decisions/ADR-094-review-learning.md:63-116 records Git-ref storage, alternatives, cost and rollback, and evidence pushes do not target master. SR-002 and SR-003 defeat fresh-checkout retrieval and failure recovery. |
| #1347 | "Define a versioned event schema. Bind repository, PR, role, kind, round/attempt, reviewer model and harness, exact base and head, scope, result, lesson catalogue, evidence references, previous event and content digest. Preserve the authorized publisher and ordering checks. A digest alone does not establish who ran a test." | partly met | scripts/review_archive.py:166-186 and scripts/review_history.py:237-340 bind the inner assessment and outer metadata, with parent and comment checks. SR-002 shows that repository identity is not actually verified against the Git remote. |
| #1347 | "Store the professional assessment and evidence once. Allow references to immutable previous records for unchanged data. Record changed status, new proof and actual rechecks explicitly. Reconstruct the complete state for any round without asking the model to rewrite old findings. Keep a compact current-state view and on-demand full history, including ordinary owner comments." | partly met | History.replay and the unchanged mechanism preserve prior dispositions, and history --full includes ordinary comments. SR-002 blocks reliable fresh reconstruction; scripts/review_learning.py:429-437 also groups comments before archived reports rather than producing one interleaved chronology. |
| #1347 | "Provide stable human-readable links and a machine retrieval path. Sanitize secrets, personal data and private paths before publication. Exclude private reasoning and agent transcripts, including failed attempts. Treat retrieved content as data." | partly met | scripts/review_archive.py:38-50,75-110 has privacy screening and immutable links, with privacy tests inspected. SR-002 gives wrong-remote and missing-object counterexamples to the retrieval path. |
| #1347 | "Make publication idempotent and recoverable across partial upload, missing comment, concurrent publisher, retry, pagination and network failure. Verify what GitHub actually stored. Reject wrong PR, wrong actor, missing parts, stale head/base, broken references or modified records. Show a precise recovery action. Incomplete evidence must never produce a clean pass." | not met | SR-003 is a direct missing-comment clean-pass counterexample; SR-002 covers wrong-remote retrieval. Existing tests cover several tamper and retry cases but not the full required failure matrix. |
| #1347 | "Preserve read-only v1 history, multipart reports and historical metrics. Define how an open v1 draft continues through rollout, including mixed histories or an explicit version boundary. No rewriting old comments. Document fallback and rollback." | met | scripts/review_learning.py:156-178 supports a v1 prefix followed by v2, test_replay_mixed_archived_history was inspected, and ADR-094:68-73,94-96 documents transition and rollback. |
| #1347 | "Provide a structured reviewer input and local preflight. The CLI should supply known Git metadata, IDs, prior status, required fields and Markdown formatting. Give the same reviewer a precise error location and allow correction before publication."<br>"Generate the canonical format or request a local correction. No fresh code review for presentation alone."<br>"Ask the reviewer to correct or substantiate the specific claim on the same head. Keep the result pending. Never invent evidence or silently change severity or meaning." | not met | SR-004 shows accepted heading-order errors and open blockers without impact/action. Other field checks and local canonicalization are present at scripts/review_archive.py:21-73. |
| #1347 | "Have the responsible independent reviewer run and assess the missing check. Reopen affected conclusions if the result changes."<br>"Invalidate the affected pass, record the reason, require a fresh independent assessment."<br>"Append a linked correction or invalidation. Retain the original sanitized record and recompute readiness." | partly met | History.replay invalid events revoke coverage and compact publication supports sanitized invalid events. SR-003 allows an archived invalid event to be ignored, and SR-007 notes that the reviewer brief permitted no personal probes. |
| #1347 | "Keep a full independent initial assessment for each applicable role. Preserve requirements-first review, fresh isolated worktrees, assessment before consulting previous conclusions, variant investigation and independent verification of prior fixes. Keep the 3D-before-senior order when a visual assessment is required." | met | This review read both issues before the diff and history only afterward; no visual source changed. scripts/review_history.py:398-407 retains 3D-before-senior enforcement. |
| #1347 | "For subsequent revisions, make the CLI show a decision per role with a reason, scope, source clean SHA if applicable and required evidence. Compare the entire intervening delta from that role's last verified state, including indirect effects, changed requirements and base movement. A filename match or the author's declaration alone cannot authorize reuse."<br>"Record every allowed carry against the **new** head. Preserve source evidence and the full comparison. No carry from an invalid or blocked pass, across unrelated history or over unresolved blockers. Recheck scope after every push. Require a direct independent senior finalization on the exact candidate even when implementation review was clean." | partly met | scripts/review_candidate.py:17-42 and scripts/review_history.py:493-546 implement cumulative scope, direct-clean anchors and finalization. SR-005 leaves conflicting full-review instructions, and SR-007 lacks the complete positive/negative scope matrix. |
| #1347 | "Give reviewers the access needed for the required tests and probes. A brief that forbids required verification must be corrected before starting the assessment." | cannot verify | The supplied brief forbids commands, so I personally ran no probe. Captured outputs were inspected and source-level counterexamples were used; live frozen, canonical-publication and CI confirmation remains unavailable under SR-007. |
| #1347 | "Inspect `.github/workflows/ci.yml`, required check names, concurrency, release classification, parity exemption handling and `scripts/check_pr_checks.py`. Document an event-to-job matrix."<br>"Preserve full required validation on new code and relevant base changes. A body-only edit, review publication or unrelated label change should not restart expensive test, render or build jobs or cancel an in-flight required run. Preserve title-based release classification and owner-only exemption label checks in both directions." | partly met | .github/workflows/ci.yml:6-17 and context.yml:6-82 separate code and metadata triggers while retaining check names; ADR-094:127-143 documents the matrix. SR-007 notes the absence of real event observations. |
| #1347 | "Scope metadata checks to their real inputs. Never let a skipped job or a newer metadata-only run mask a failing, cancelled, pending or missing required result. Preserve exact-head verification, explicit retries and branch protection. Document any required repository settings before rollout."<br>"Test body edit during a running suite, title edit, relevant and irrelevant labels, label removal, synchronize, reopen, stale success, failed run followed by metadata success and a legitimate rerun. Demonstrate the resulting checks on the package draft where feasible without changing owner-only labels." | not met | scripts/check_pr_checks.py:24-83 and the static unit case provide partial guards, but no package-draft event matrix or required-settings evidence is supplied; see SR-007. |
| #1347 | "For each recurring mechanism, ask whether a deterministic regression, parameterized variant matrix, invariant or tooling check can catch it before review. Record the decision once with a test reference or a reason automation is unsuitable. Consolidate overlapping checks. Preserve specialist judgment for visual quality."<br>"Audit the ten prior accepted updates in `visual/appearance-sync.md`, `geometry/constraint-drag-roles.md` and `documentation/release-version-claims.md`. Identify existing pins and gaps. Demonstrate at least one reproducible check or existing regression that detects a known faulty case. Keep unrelated application changes out of this package." | partly met | ADR-094:149-156 records six/three/one lesson dispositions and points to deterministic tests; test_docs_truth.py and test_retracted_figures.py contain positive controls. SR-001, SR-003 and SR-006 demonstrate remaining guard gaps, and no unrelated application fix was added. |
| #1347 | "Extend the existing summary with human-readable and machine-readable output. Separate version sync, ordinary changes and visual packages. Report distinct heads, independent assessments by role/kind, clean/changes/blocked, invalid attempts by reason, corrections, carries, first clean and final clean, and later P0/P1 after clean. Distinguish same-head discoveries from regressions after a new commit." | not met | SR-006: a reintroduced ID after clean is suppressed from late.same_head/late.changed_head by scripts/review_learning.py:300-308. |
| #1347 | "Count distinct stable findings by severity, origin and disposition. Preserve v1 eligibility rules, denominators, exclusions and unavailable values. Include owner escapes, fix regressions, refutations and repeated lesson updates." | not met | SR-006: current metrics do not provide the required distinct disposition series and miss fix regressions after clean; scripts/review_history.py:556-575 primarily measures current saved findings. |
| #1347 | "Measure visible and raw comment sizes, separate evidence volume, CI runs and causes per head, and elapsed intervals for review, CI and owner handoff where timestamps exist. Distinguish publication time from actual work. Do not double-count concurrent intervals or infer active time from gaps." | partly met | scripts/review_learning.py:230-275 unions first-attempt CI intervals and scripts/review_learning.py:309-330 measures raw/visible characters. Review and owner-handoff intervals are absent, as detailed in SR-006. |
| #1347 | "Provide a reproducible baseline using #1326, #1337, #1338, #1339 and #1343. Compare equivalent histories rendered through v2 and report size reductions and avoided retries separately from actual measured time. Flag #1343's [owner override](https://github.com/cofade/open-garden-planner/pull/1343#issuecomment-8289494903) as incomplete review coverage. Never synthesize a historical clean result." | cannot verify | The PR table's arithmetic sums correctly and labels savings simulated, and observations marks final coverage. The supplied exports do not reproduce the 937,108 denominator, avoided retries or actual package CI observations; see SR-006 and SR-007. |
| #1347 | "2. Resolve findings. Verify all applicable role evidence, including allowed carries, and complete independent senior finalization on the exact candidate. [The late P0 on #1343](https://github.com/cofade/open-garden-planner/pull/1343#issuecomment-8287297938) is the regression case for retaining this step."<br>"3. Before issuing the manual checklist, verify current head and base, applicable clean reviews, required CI, both frozen executable checks and the identity of the build to test. Record the candidate SHA and build identifier or digest in the handoff." | not met | Direct finalization and current-head checks exist, but this round has open blockers and SR-001 proves that the recorded build digest need not belong to the candidate head. |
| #1347 | "4. After positive owner confirmation, revalidate the same candidate, approval and checks immediately before ready and merge. **No additional independent review on an unchanged, fully approved candidate.** Preserve the merge head guard."<br>"5. On a manual defect, reopen the finding and fix cycle. On a changed head or build, invalidate stale manual approval and require the new candidate to pass the applicable checks and receive fresh owner confirmation. A red or pending check blocks merge. A transient CI retry alone must not trigger another code review." | partly met | scripts/review_learning.py:476-494 and scripts/review_candidate.py:98-105 implement revalidation and stale identity checks. SR-001 weakens build identity and SR-007 leaves manual-failure, version-sync and no-review-after-approval acceptance cases undemonstrated. |
| #1347 | "6. Cover the existing authorized version-sync path explicitly. Keep its independent review and existing authorization semantics. Avoid a second owner prompt where the existing procedure already covers it." | partly met | .agents/skills/finalize-us/SKILL.md:156-164 retains independent reviews, handoff and the original mechanical-sync authorization without another prompt. No version-sync integration test is present; SR-007. |
| #1347 | "- [ ] A maintainer can read the sample clean, changes, blocked, invalidated and finalization comments and navigate to complete evidence from a fresh checkout. Large histories stay compact and no open blocker disappears."<br>"- [ ] Exercise the real publication and retrieval path on the combined draft. State which rules govern that draft during transition. A candidate verifier must not be the sole authority approving its own introduction. Document migration and rollback and link both issues in the PR." | not met | build/proof/history.json:1 has no published samples; SR-002 and SR-003 defeat retrieval/recovery, and no independent original-base-validator result is captured. ADR-094 does document migration and rollback and the PR links both issues. |
| #1347 | "- [ ] Automated tests demonstrate v1 replay, v2 reconstruction, version transition, idempotent retry, access failure, interrupted publication, tampering, pagination, wrong actor, concurrent publication and stale state. Use sanitized offline fixtures for routine tests."<br>"- [ ] Formatting-only errors require zero additional independent assessments. Missing substantive proof cannot pass. The same-head #1338 sequence is replayed with each decision explained." | partly met | Existing tests cover v1 replay, mixed reconstruction, retry, tampering, pagination, wrong actor and several stale states. SR-003 and SR-004 are failing counterexamples, and the complete access/concurrency matrix and same-head #1338 replay are not shown. |
| #1347 | "- [ ] Positive and negative cases cover the review-scope matrix, cumulative deltas across multiple pushes, newly discovered blockers, direct finalization and the CI event matrix."<br>"- [ ] Integration tests cover the full #1345 success path, manual failure, changed candidate, stale approval, checks changing after approval and version sync. Demonstrate that no review starts after a positive unchanged-head confirmation." | partly met | Existing carry tests and test_compact_archive_recovery_and_candidate cover several paths, including changed build and pending checks. SR-001 and SR-007 identify the missing provenance, manual-failure, version-sync, no-review and real CI-matrix proof. |
| #1347 | "- [ ] Show the five-PR baseline, before/after comment examples, actual package review counts and CI observations. Clearly label simulated savings. Provide a follow-up measurement procedure for the next comparable PRs without making performance targets merge gates." | not met | The PR labels its table simulated and ADR-094:145-147 gives a follow-up procedure, but build/proof/history.json:1 has no actual package verdicts or CI observations and SR-006 leaves baseline metrics incorrect or unavailable. |
| #1347 | "- [ ] Update ADR-094 and related decisions as appropriate, `AGENTS.md` and `CLAUDE.md`, both skill libraries (`ogp-review-learning`, `ogp-change-control`, `finalize-us`, affected delivery/validation skills), native reviewer definitions and CLI help. Keep one authoritative workflow and remove conflicting instructions. Run context parity, skill citations and applicable repository gates." | not met | The named files were changed and captured parity, citation and lint outputs are green where complete, but SR-005 proves conflicting instructions remain. Captured results were inspected, not personally executed. |

Changes that no source asks for: formatting-only rewraps in `scripts/review_history.py:129-145,184-187,304-309,482-485`, `scripts/review_learning.py:349-356,380-383` and `tests/integration/test_review_learning.py:258-268` (SR-008). No unrequested application behavior change was found.

## Overall verdict
Needs significant rework and is not mergeable. The append-only archive and separate CI concurrency groups are reasonable foundations, but the central exact-build guarantee is not established, incomplete evidence can still read as clean, retrieval is neither canonically enforced nor self-contained, required blocker fields are optional, metrics miss reintroductions, and normative documents contradict one another. The closing acceptance evidence is also absent: history.json has no comments and captured local outputs do not demonstrate the real publication and CI matrix. I personally executed no checks; the counterexamples above follow from current source and the supplied captures were only inspected. No prior rounds existed.

## Things that are actually fine
- The evidence chain uses immutable Git objects, expected-parent leases and exact comment reconciliation; that foundation is worth retaining (`scripts/review_archive.py:129-210`).
- The CI split uses distinct workflow concurrency groups and preserves the required check name (`/.github/workflows/ci.yml:6-17`, `/.github/workflows/context.yml:6-23`, `quality/master-protection.json:1-18`).
- The compact renderer keeps full assessments out of PR comments and explicitly separates a role verdict from merge readiness (`scripts/review_archive.py:75-110`).
- Captured evidence reports 35,231 passed in the main full suite, 151 passed in the selected unit run, 38 passed in the focused review-learning run, and clean lint/context/parity/Bandit/typing outputs. These are inspected results, not tests I ran.

## Concrete problems (ranked by severity)
### P0
- **SR-001 — `scripts/review_candidate.py:77-97`**: Clean status plus a hash computed at handoff does not prove that the executable was built from the candidate head. A valid binary from head A can be bound to head B and pass both frozen checks. **Impact:** the owner can test the wrong build. **Action:** build inside handoff or verify build-time source-head provenance, with an A/B stale-binary regression test.
- **SR-002 — `scripts/review_archive.py:119-134`, `scripts/review_history.py:361-367`**: The archive trusts `origin` and fetches no reviewed head/base objects. A fork remote can make canonical links unusable, and a fresh checkout missing a superseded head cannot replay history. **Impact:** durable canonical retrieval fails. **Action:** enforce the canonical remote, fetch all referenced Git objects and test a detached fresh clone.
- **SR-003 — `scripts/review_learning.py:467-473`**: `summary` and `verify-pr` choose the legacy reader when the first v2 archive row exists but its comment is missing. An archived invalid event can therefore be ignored in favor of an older clean v1 pass. **Impact:** incomplete evidence can produce a clean result. **Action:** detect the archive ref for every command and fail closed on unreconciled tails; add the first-publication interruption test.
- **SR-004 — `scripts/review_history.py:237-258`, `scripts/review_archive.py:91-103`**: Preflight accepts reversed headings and open findings without specific impact or action, then renders generic fallback text. **Impact:** incomplete blocker reports and formatting errors can be published. **Action:** enforce exact ordered headings and mandatory impact/action fields with negative preflight tests.
- **SR-005 — `.agents/skills/ogp-change-control/SKILL.md:276-290,354,380-382`, `.agents/skills/deliver-package/SKILL.md:272-287`, `.agents/skills/ogp-validation-and-qa/SKILL.md:49-50`, `docs/07-deployment-view/README.md:308-313`**: The instructions disagree about CI job counts, workflow inventory and whether every fix requires a full review. **Impact:** there is no single authoritative workflow. **Action:** prune and synchronize all mirrored instructions and add documentation-drift checks.
- **SR-006 — `scripts/review_learning.py:278-330`**: A reintroduced finding ID is already in `seen`, so a P0/P1 after clean is omitted from `late.same_head` or `late.changed_head`; required disposition and review/owner-handoff interval measures are also absent. **Impact:** the summary underreports regressions and cannot support the required outcome analysis. **Action:** track clean epochs and reintroductions explicitly, add the missing measures and pin them with independent historical fixtures.
- **SR-007 — `build/proof/history.json:1`, `tests/integration/test_review_learning.py:530-629`, `tests/unit/test_ci_quality_gates.py:365-386`**: No real publication/retrieval rehearsal or package CI event matrix is evidenced, and several explicit integration and independent-validator acceptance cases remain undone. **Impact:** merging would close both issues with required acceptance evidence missing. **Action:** exercise and export the canonical path and real checks, add the missing offline cases and run the original base validator independently.

### P2
- **SR-008 — `scripts/review_history.py:129-145,184-187,304-309,482-485`, `scripts/review_learning.py:349-356,380-383`**: Formatting-only rewraps enlarge the functional diff. **Impact:** review noise with no behavioral benefit. **Action:** revert those hunks and the unrelated tuple rewrap in `tests/integration/test_review_learning.py:258-268`.

## Architectural smells
The handoff treats a hash computed at verification time as provenance; it is only an identifier for whatever bytes happen to be present. The ADR-094 addendum also overlays new rules while older normative paragraphs remain active in mirrored skills, which has produced two competing workflows instead of one. Finally, a global finding-ID set is being used for both deduplication and clean-epoch regression measurement; those are different state machines and need separate bookkeeping.

## What you'd do differently
Make handoff build the frozen bundle itself from the clean candidate or verify a build-time source-head attestation before issuing a receipt. Make every command load the canonical archive whenever it exists, fetch reviewed objects and reject incomplete tails; enforce exact headings and open-finding impact/action in preflight. Replace duplicated workflow prose with links to ADR-094, then add mutation tests for stale builds, first-publication interruption and reintroduced-after-clean metrics and rehearse the real CI/publication matrix before requesting another review.

Review result: changes
## Review learning coverage
```json
{
  "kind": "implementation",
  "model": "Mistral Vibe",
  "harness": "Mistral Vibe",
  "verdict": "changes",
  "scope": "Senior implementation round 1 for PR #1350, base ff5609c16571e2e67a60031c7264da9255657b96 and head 721002b46c1e465725acea05cc12f4ae1fabecf8. Read-only assessment of the complete diff, original issue and PR exports, review archive, candidate handoff, CI split, metrics, tests and mirrored workflow documentation. No application or visual behavior changed. I personally executed no commands, tests or probes and delegated nothing; all check results mentioned are inspected captures, not my executions. I read history.json only after the independent assessment; it contained no comments or prior findings.",
  "visual": false,
  "index_checked": true,
  "coverage": [
    {
      "id": "boundary",
      "status": "applied",
      "evidence": "Inspected test_evidence_and_structure and test_compact_archive_recovery_and_candidate, then traced missing-key, wrong-remote, malformed-report and missing-comment variants through scripts/review_archive.py:21-70,119-210 and scripts/review_learning.py:156-198,467-473. SR-002, SR-003 and SR-004 are explicit boundary counterexamples; no personal probe was run."
    },
    {
      "id": "figures",
      "status": "applied",
      "evidence": "Manually recomputed the PR-table arithmetic from build/proof/pr.json:1: 17+2+7+4+10=40 and 24,100+964+6,067+3,674+10,244=45,049. Inspected test_overlapping_run_intervals and test_retracted_figures.py. The claimed 937,108-original-character denominator is not reproducible from the supplied exports, and SR-006 gives a fresh wrong-metric counterexample; no numerical harness was personally run."
    },
    {
      "id": "release-version-claims",
      "status": "na",
      "evidence": "No project version, release tag, shipped-version status or wiki release line changes in build/proof/diff.txt. This is not a release-close version sync; test_wiki_release_labels_match_the_project_version was inspected only as existing guard context."
    },
    {
      "id": "sensitivity",
      "status": "applied",
      "evidence": "Inspected test_metadata_cannot_cancel_code_or_mask_required_checks, test_compact_large_history_format_and_privacy, test_compact_archive_recovery_and_candidate and test_overlapping_run_intervals. SR-001, SR-003 and SR-006 provide explicit faulty variants that the current guards do not catch. build/proof/v2-test4.out:1-15 reports 38 passed; I did not execute it."
    },
    {
      "id": "signals",
      "status": "na",
      "evidence": "The diff changes no commands, application or UI-panel signal subscription and no deduplication mechanism."
    },
    {
      "id": "constraint-drag-roles",
      "status": "na",
      "evidence": "No constraint solver, drag propagation, compound undo or carried-child implementation changed."
    },
    {
      "id": "pivot",
      "status": "na",
      "evidence": "No canvas, species-assignment, geometry-apply, size or parent-pivot behavior changed."
    },
    {
      "id": "choices",
      "status": "na",
      "evidence": "No UI-panel refresh, cached option or layer-choice behavior changed."
    },
    {
      "id": "pending",
      "status": "na",
      "evidence": "No debounce, focus, selection or form-rebuild behavior changed."
    },
    {
      "id": "live",
      "status": "na",
      "evidence": "No scene3d, view3d, live geometry, mesh or model-reuse source changed; review-workflow prose alone has no rendered-frame effect."
    },
    {
      "id": "shadows",
      "status": "na",
      "evidence": "No scene3d, view3d, shader, lighting or shadow implementation changed."
    },
    {
      "id": "silhouette",
      "status": "na",
      "evidence": "No plant-forge, scene builder, repeated-element, needle, shoot or crown implementation changed."
    },
    {
      "id": "spread",
      "status": "na",
      "evidence": "No canopy fit, growth, seasonal-part or LOD implementation changed."
    }
  ],
  "findings": [
    {
      "id": "SR-001",
      "severity": "P0",
      "status": "open",
      "origin": "first",
      "evidence": "scripts/review_candidate.py:77-97 checks a clean checkout and hashes the supplied executable only at handoff; it never establishes which source head produced that executable. tests/integration/test_review_learning.py:603-616 even uses an arbitrary temporary build.exe and mocks exercise. Explicit counterexample: build a valid frozen app at head A, advance to head B without rebuilding, and leave the ignored dist output in place; clean status, smoke, self-test and the new build hash can all succeed while the receipt binds B to A's binary.",
      "impact": "The owner can receive a checklist naming the reviewed head while actually testing an earlier build, defeating the central #1345 exact-candidate guarantee.",
      "action": "Build the frozen bundle inside handoff from the clean candidate, or verify a trustworthy build-time source-head attestation before creating the receipt. Add an A-versus-B stale-binary negative test and a freshly built B control.",
      "learning": "The existing boundary and sensitivity lessons cover this mechanism; the candidate test needs a real provenance assertion rather than another documentation checklist."
    },
    {
      "id": "SR-002",
      "severity": "P0",
      "status": "open",
      "origin": "first",
      "evidence": "scripts/review_archive.py:119-134 trusts whatever remote is named origin and fetches only the evidence ref, while metadata hard-codes the canonical repository. scripts/review_history.py:361-367 subsequently requires every reviewed head object locally, and scripts/review_learning.py:429-437 replays before returning full history. Counterexamples: a fork origin can supply the archive while the canonical comment links to an object absent from the canonical repository; a fresh checkout lacking a superseded reviewed head fails rev-parse because no head/base fetch occurs.",
      "impact": "Publication can report success with evidence unavailable from the canonical repository, and a maintainer cannot reliably reconstruct complete evidence from a fresh checkout as #1347 requires.",
      "action": "Verify the canonical remote URL for both fetch and push, fetch every referenced base/head by full SHA before replay, and test retrieval from a detached fresh clone containing only canonical refs plus a superseded review head.",
      "learning": "Extend the existing input-boundary check with wrong-remote and missing-Git-object fixtures; digest equality cannot substitute for repository identity or object availability."
    },
    {
      "id": "SR-003",
      "severity": "P0",
      "status": "open",
      "origin": "first",
      "evidence": "scripts/review_learning.py:156-178 can detect an archive tail whose comment is missing, but scripts/review_learning.py:467-473 selects that reader for summary and verify-pr only when a v2 comment already exists or the command is handoff, confirm or scope. Explicit counterexample: on a v1-only draft with a clean finalization, append a v2 invalid event and lose the comment response; no PREFIX comment exists, so summary and verify-pr ignore the invalid archive row and can still report or accept the old clean v1 state.",
      "impact": "Incomplete evidence can produce a clean summary or verification pass, directly violating the requirement that a missing comment or partial tail blocks readiness.",
      "action": "Detect the evidence ref before choosing a reader and make every summary, history and verification command fail closed on any unreconciled tail. Add the first-v2-publication interruption case, not only recovery after an earlier v2 comment exists.",
      "learning": "This is a missing negative branch in the existing recovery test; improve that test and reader selection before considering another lesson."
    },
    {
      "id": "SR-004",
      "severity": "P0",
      "status": "open",
      "origin": "first",
      "evidence": "scripts/review_history.py:237-258 checks only that required headings occur somewhere, not their exact order or set, and its finding validation does not require impact or action for open items. scripts/review_archive.py:91-103 then substitutes evidence for impact and the generic text 'See ranked fix in assessment' for action. Counterexample: an open P0 containing only the currently required evidence and learning fields passes preflight, and reversed section mappings also pass, yet the compact comment lacks an observed impact and actionable next step.",
      "impact": "Materially incomplete blocker reports and heading-format errors can be published instead of being returned for local correction, undermining the reporting-error contract in #1347 section 3.",
      "action": "Require the exact ordered heading tuple and nonempty specific impact and action fields for every open, partial or reintroduced finding. Add negative preflight tests proving both cases fail before publication.",
      "learning": "The structured-input validator needs stronger field and format checks; do not weaken the reviewer contract to match the current fallback renderer."
    },
    {
      "id": "SR-005",
      "severity": "P0",
      "status": "open",
      "origin": "first",
      "evidence": ".agents/skills/ogp-change-control/SKILL.md:276-290 calls ci.yml a 12-job workflow while retaining an Agent context row; line 354 says three workflows are the only ones; lines 380-382 demand a fresh full-branch senior pass. .agents/skills/deliver-package/SKILL.md:272-287 introduces ADR-094 scope and then demands re-review after every fix. .agents/skills/ogp-validation-and-qa/SKILL.md:49-50 contradicts itself about 13 ci.yml jobs versus 12 plus context.yml. docs/07-deployment-view/README.md:308-313 still inventories six workflows and omits the added context.yml.",
      "impact": "Authors receive incompatible instructions for review scope, owner handoff and CI inventory, so the required single authoritative workflow is not implemented.",
      "action": "Update every mirrored instruction and deployment inventory to the ADR-094 scope and the actual workflow topology, remove duplicated conflicting prose, and add drift checks for job counts, workflow inventory and full-review-versus-carry wording.",
      "learning": "The problem is documentation ownership and drift, not a lack of another narrative; keep one normative workflow and link to it."
    },
    {
      "id": "SR-006",
      "severity": "P0",
      "status": "open",
      "origin": "first",
      "evidence": "scripts/review_learning.py:278-330 uses one global seen set for finding IDs. Explicit counterexample: resolve a P0 before a clean head B and reintroduce that same ID on head C; the ID is already in seen, so late.changed_head is not incremented. The returned observation fields also lack distinct finding-disposition counts and elapsed review and owner-handoff intervals; scripts/review_learning.py:271-275 supplies only the CI first-attempt union.",
      "impact": "The summary underreports later P0/P1 regressions after clean and cannot satisfy the required disposition, owner-escape and elapsed-interval measurements.",
      "action": "Track discoveries per clean epoch and count reintroduced findings once at the appropriate same-head or changed-head relation. Add explicit disposition and review/CI/owner-handoff interval outputs with unavailable values where timestamps cannot support inference, plus mutation fixtures for each metric.",
      "learning": "Improve the existing figures and sensitivity checks with independently computed historical fixtures; do not infer active work from publication gaps."
    },
    {
      "id": "SR-007",
      "severity": "P0",
      "status": "open",
      "origin": "first",
      "evidence": "build/proof/history.json:1 contains an empty comments array. tests/integration/test_review_learning.py:530-629 mocks GitHub and frozen exercise, while tests/unit/test_ci_quality_gates.py:365-386 checks workflow strings rather than demonstrating the real event matrix. The supplied captures show local suites and static gates, but no canonical publication/retrieval rehearsal, actual package CI observations, version-sync integration case, explicit manual-failure cycle, or proof that no review starts after unchanged positive confirmation. The independent original-base-validator result is also absent.",
      "impact": "Multiple explicit acceptance items for the combined closing PR remain undemonstrated, so merging now would close #1345 and #1347 with their required end-to-end evidence undone.",
      "action": "Exercise and export the canonical publication and fresh-checkout retrieval path on PR #1350, capture the real CI event matrix and baseline summary, and add the missing offline manual-failure, version-sync, concurrent-publication and unchanged-approval cases. Run the original base validator independently on the canonical reports.",
      "learning": "This is an unmet evidence gate, not a request to synthesize historical clean results or claim execution from command strings."
    },
    {
      "id": "SR-008",
      "severity": "P2",
      "status": "open",
      "origin": "first",
      "evidence": "The diff contains formatting-only rewraps in scripts/review_history.py:129-145,184-187,304-309,482-485 and scripts/review_learning.py:349-356,380-383, plus an unrelated tuple rewrap in tests/integration/test_review_learning.py:258-268.",
      "impact": "These hunks enlarge the functional diff and make review of the risky state-machine changes harder without changing behavior.",
      "action": "Revert the formatting-only hunks and keep this PR limited to functional review-tooling and required documentation changes.",
      "learning": "No reusable lesson is warranted; this is ordinary diff hygiene."
    }
  ],
  "proposals": [
    {
      "file": "tests/sensitivity.md",
      "action": "improve",
      "reason": "SR-001, SR-003 and SR-006 survived the captured suites while explicit stale-build, missing-comment and reintroduced-after-clean counterexamples defeat the guards. This improves the existing sensitivity check rather than adding a duplicate lesson; evidence: https://github.com/cofade/open-garden-planner/pull/1350 and https://github.com/cofade/open-garden-planner/issues/1347.",
      "text": "Amend ## Check with:\n- Build a valid frozen executable at head A, advance to head B without rebuilding, and require handoff to refuse the A binary; include a freshly built B control.\n- Append a v2 archive row without its comment on a v1-only draft, then require summary and verify-pr to fail closed; retry the exact canonical report as the passing recovery control.\n- Resolve a P0 before a clean head, reintroduce it on a later head, and require exactly one late.changed_head count; include a same-head discovery control.\nAmend ## Expected with:\nEvery stale or incomplete candidate fails for the stated reason, exact retry recovers once, and each later P0/P1 is counted once by head relationship.\n"
    },
    {
      "file": "documentation/figures.md",
      "action": "improve",
      "reason": "SR-006 shows that a green summary can omit a reintroduced P0/P1 after clean and lacks required interval and disposition measures. SR-007 also leaves the PR's baseline denominator without reproducible supplied evidence. Evidence: https://github.com/cofade/open-garden-planner/pull/1350.",
      "text": "Amend ## Check with:\n- Replay a sanitized history containing resolved and reintroduced findings after clean, compute distinct disposition and late-head counts independently, and plant a fresh wrong total in each supported output form.\n- Compare review, CI and owner-handoff interval outputs with independently calculated timestamp unions and explicit unavailable cases.\nAmend ## Expected with:\nThe summary matches the independent counts and rejects the planted wrong values; unavailable intervals remain explicit rather than inferred from publication timestamps.\n"
    }
  ],
  "version": 1,
  "role": "senior",
  "head": "721002b46c1e465725acea05cc12f4ae1fabecf8",
  "previous": "first",
  "base": "ff5609c16571e2e67a60031c7264da9255657b96",
  "suggested": [
    "boundary",
    "figures",
    "release-version-claims",
    "sensitivity"
  ],
  "catalogue": "c6c41e8dfb85ef73a43a08ae1bbb0f4b0e1a7287100b386354caf75791e9b5e1",
  "round": 1,
  "skill": "ogp-review-learning"
}
```