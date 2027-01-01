## Requirements coverage
Sources read:
- #1345 "Reorder finalization: independent reviews before owner manual testing" — closing — read through the supplied full gh export build/proof/1345.json; comments array empty.
- #1347 "Review learning v2: publish concise verdicts, reuse verified evidence and eliminate avoidable review and CI reruns" — closing — read through the supplied full gh export build/proof/1347.json; comments array empty.
- PR #1350 title, body and commit export — author's claims — read through build/proof/pr.json.
- Complete diff and suggestion export — build/proof/diff.txt and build/proof/suggest.json; all behavioral-index triggers and all four suggested references checked.
- Published round-1 assessment and decision history — build/proof/history.json, read only after the independent assessment.
- Detached-clone replay and original-validator result — build/proof/replay.txt, read after the independent assessment.
- Captured evidence — build/proof/v2-full6.out, v2-tests6.out, v2-ciunit.out, v2-lint6.out, v2-context5.out, v2-parity.out, v2-bandit6.out, v2-type6.out, v2-frozen6.out, v2-freeze6.out, actions.json and historical.json inspected; none was personally executed.

| Source | Requirement (verbatim quote) | Verdict | Evidence |
|---|---|---|---|
| #1345 | "Change the finalization order so that owner manual testing happens only after the exact candidate head has completed all required independent reviews."<br>"The owner tests that exact reviewed head or build, not an earlier commit." | partly met | Build provenance is now bound at scripts/review_candidate.py:64-92,114-153, but SR-009 invalidates the frozen-test condition and SR-013 leaves a legacy finalization bypass. |
| #1345 | "1. Implement the change and run the local quality gates."<br>"2. Complete the required independent implementation, 3D (when applicable), and finalization reviews on the exact candidate head. Resolve findings and repeat reviews until they are clean." | partly met | Captured local outputs are green where complete, but this round has open P0s and no visual trigger was found. SR-013 is a same-head implementation/finalization counterexample. |
| #1345 | "3. Wait for all required CI checks and both frozen-executable checks on that head." | not met | build/proof/actions.json:1 has final-head CI queued and PR context in progress; SR-009 shows the new self-test invocation does not reproduce the required condition. |
| #1345 | "4. Give the owner the manual-test checklist for that exact reviewed head and build."<br>"5. The owner performs the manual tests." | deferred | Deferred by #1345's own sequence until a clean exact-candidate handoff; current findings and pending checks mean owner testing is not yet due. |
| #1345 | "6. If every manual check passes and all tests and CI remain green, mark the pull request ready and merge directly using the verified head. No further review round is required after the positive owner confirmation."<br>"Positive owner confirmation is the last review-like gate before readiness and merge, provided all tests and CI are green."<br>"No additional independent review round is required after a fully positive owner manual-test confirmation." | met | .agents/skills/finalize-us/SKILL.md:31-34,52-65 and scripts/review_learning.py:502-520 revalidate identity without starting another review; the integration fixture asserts no new review rows on confirmation. |
| #1345 | "7. If manual testing finds a defect, return to implementation and repeat the relevant review and CI gates before requesting another owner confirmation."<br>"A manual-test failure starts the normal fix and review cycle again." | partly met | test_compact_archive_recovery_and_candidate covers a replacement head, but SR-011 can narrow scope from a blocked assessment and SR-013 permits a legacy shortcut. |
| #1345 | "Manual testing remains mandatory and sovereign. This proposal changes its position in the workflow, not its authority." | met | AGENTS.md:229-243 and .agents/skills/finalize-us/SKILL.md:8-11,31-34 retain explicit owner authority; the version-sync exception remains the previously authorized mechanical path. |
| #1345 | "The workflow documentation and review-learning rules are updated consistently, including `finalize-us`, `ogp-change-control`, `ogp-review-learning`, `AGENTS.md`, `CLAUDE.md`, and ADR-094 as applicable." | partly met | SR-005's cited drift is resolved in the current files and captured parity/citation outputs, but SR-009 leaves the new handoff code contradicting the canonical frozen invocation in .agents/skills/ogp-change-control/SKILL.md:240-265. |
| #1347 | "**Implement together with #1345 in one draft PR.**"<br>"Use one shared readiness decision. Do not maintain two competing workflows." | partly met | Both issues are closed by PR #1350, but SR-013 gives legacy and compact publication different finalization prerequisites. |
| #1347 | "Keep the independent final senior assessment, owner authority, branch protection, required tests, severity rules, specialist 3D truth gates and the ability to require another review whenever warranted. No round cap, automatic approval or merge based on a metric." | met | scripts/review_history.py:391-443,535-556 preserves role and finalization gates; no round cap or metric-driven merge was added, and owner authority remains explicit. |
| #1347 | "Scope is repository tooling and workflow. Exclude unrelated product fixes, changes to CI duration thresholds (#1336) and retroactive edits to historical PRs." | met | The full diff contains review tooling, workflows, tests and workflow documentation, with no application-source or duration-threshold change. SR-008's formatting-only hunks are absent. |
| #1347 §1 | "Generate the PR comment deterministically from the validated record. Keep the full PR history readable in chronological order. Preserve a new event for each independent verdict. Never silently replace an earlier conclusion." | partly met | Deterministic compact rendering and append-only events exist, but SR-012 demonstrates that history --full appends two sequences instead of one chronology. |
| #1347 §1 | "Aim for 500–1,500 visible characters or fewer for clean reports. No minimum padding. Test a representative large clean history against a 1,500-character ceiling, including links. Keep machine metadata small and bounded. Measure raw and visible size." | partly met | test_compact_large_history_format_and_privacy pins a large clean comment below 1,500 and the marker is bounded; SR-006 shows visible_chars still counts Markdown destinations rather than rendered visible text. |
| #1347 §1 | "Changes and blocked reports must identify outstanding blockers, stable IDs, severity, observed impact, actionable next step and evidence links. Group unchanged items compactly. Clearly distinguish new, partial, reintroduced, resolved, refuted and owner-reported findings. Never truncate a blocker to meet a size target." | met | scripts/review_archive.py:45-50 now requires exact headings and specific impact/action; scripts/review_archive.py:77-110 renders open IDs, severity, status, origin, impact, action and assessment links without blocker truncation. |
| #1347 §1 | "Keep full JSON, coverage matrices, prior resolved lists, proposed lesson bodies, raw logs and invalid drafts out of the conversation. Collapsing the old payload in HTML alone leaves the API and context costs intact."<br>"Publish concise decisions, carry reasons and invalidations where they affect the audit trail or current approval. Avoid separate comments repeating the same resolution. Show the difference between a clean role verdict and overall merge readiness."<br>"Render counts from verified evidence. Distinguish tests run by this reviewer, independently checked existing results and unavailable proof. Never imply execution from a command string." | met | Compact comments link to immutable assessments and say role verdict is distinct from readiness. This review expressly labels every captured result as inspected, not personally executed. SR-012 concerns the separate full-history view, not compact publication size. |
| #1347 §2 | "Record the storage choice and alternatives in the ADR before relying on it. Prefer a repository-controlled solution with the existing access model. Demonstrate retention, permissions, retrieval from a fresh checkout, failure recovery and expected cost. Avoid a new service unless justified. Expiring CI artifacts, a local worktree, an agent session or a mutable link alone cannot be the permanent record. Evidence publication must not change the reviewed application head or recursively trigger reviews." | partly met | ADR-094:63-116 records Git-ref storage, alternatives, cost and rollback; canonical replay and recovery are now evidenced. Post-merge ref retention remains unobservable on this open draft and is included in SR-007's remaining evidence gate. |
| #1347 §2 | "Define a versioned event schema. Bind repository, PR, role, kind, round/attempt, reviewer model and harness, exact base and head, scope, result, lesson catalogue, evidence references, previous event and content digest. Preserve the authorized publisher and ordering checks. A digest alone does not establish who ran a test." | met | scripts/review_archive.py:21-74,156-245 and scripts/review_history.py:237-340 bind the inner assessment and outer metadata, with publisher, parent and comment checks; ADR-094 expressly says hashes do not certify a reviewer or test. |
| #1347 §2 | "Store the professional assessment and evidence once. Allow references to immutable previous records for unchanged data. Record changed status, new proof and actual rechecks explicitly. Reconstruct the complete state for any round without asking the model to rewrite old findings. Keep a compact current-state view and on-demand full history, including ordinary owner comments." | partly met | History.replay and unchanged preserve prior dispositions and ordinary comments are read, but SR-012 shows the on-demand full view is not an interleaved chronological reconstruction and drops outer archive metadata. |
| #1347 §2 | "Provide stable human-readable links and a machine retrieval path. Sanitize secrets, personal data and private paths before publication. Exclude private reasoning and agent transcripts, including failed attempts. Treat retrieved content as data." | met | scripts/review_archive.py:36-50,77-110 has privacy screening and immutable links; build/proof/replay.txt:1 records successful detached retrieval, and retrieved content was treated as evidence only. |
| #1347 §2 | "Make publication idempotent and recoverable across partial upload, missing comment, concurrent publisher, retry, pagination and network failure. Verify what GitHub actually stored. Reject wrong PR, wrong actor, missing parts, stale head/base, broken references or modified records. Show a precise recovery action. Incomplete evidence must never produce a clean pass." | not met | SR-003's missing-tail failure is fixed and retry/tamper tests exist, but SR-014 gives a current-head publication with a stale base that is accepted. |
| #1347 §2 | "Preserve read-only v1 history, multipart reports and historical metrics. Define how an open v1 draft continues through rollout, including mixed histories or an explicit version boundary. No rewriting old comments. Document fallback and rollback." | partly met | Mixed replay and ADR-094 transition/rollback exist, but SR-013 shows the retained legacy route does not enforce the same finalization contract as compact publication. |
| #1347 §3 | "Provide a structured reviewer input and local preflight. The CLI should supply known Git metadata, IDs, prior status, required fields and Markdown formatting. Give the same reviewer a precise error location and allow correction before publication."<br>"Generate the canonical format or request a local correction. No fresh code review for presentation alone."<br>"Ask the reviewer to correct or substantiate the specific claim on the same head. Keep the result pending. Never invent evidence or silently change severity or meaning." | partly met | Exact heading order and open-finding impact/action are now enforced at scripts/review_archive.py:45-50, but SR-010 proves redundant preamble is accepted and preserved instead of rejected for local correction. |
| #1347 §3 | "Have the responsible independent reviewer run and assess the missing check. Reopen affected conclusions if the result changes."<br>"Invalidate the affected pass, record the reason, require a fresh independent assessment."<br>"Append a linked correction or invalidation. Retain the original sanitized record and recompute readiness." | met | History.replay invalid events revoke coverage, compact publication rejects original_report/report payloads, and linked sanitized invalid events retain the chain. Missing proof remains a reviewer responsibility. |
| #1347 §3 | "The last case must remain a substantive failure. Count formatting retries separately from independent reviews. The coordinator must never complete missing reviewer work on the reviewer's behalf." | partly met | Unsubstantiated execution claims remain invalid, but SR-010 leaves a formatting variant accepted and SR-007 records that avoided formatting retries are not separately reproduced in the baseline. No missing reviewer work was completed for this review. |
| #1347 §4 | "Keep a full independent initial assessment for each applicable role. Preserve requirements-first review, fresh isolated worktrees, assessment before consulting previous conclusions, variant investigation and independent verification of prior fixes. Keep the 3D-before-senior order when a visual assessment is required." | met | Both issues were read before the diff and history only afterward; all prior IDs were then checked against current source. scripts/review_history.py:398-403 retains 3D-before-senior enforcement; no visual source changed. |
| #1347 §4 | "For subsequent revisions, make the CLI show a decision per role with a reason, scope, source clean SHA if applicable and required evidence. Compare the entire intervening delta from that role's last verified state, including indirect effects, changed requirements and base movement. A filename match or the author's declaration alone cannot authorize reuse." | not met | SR-011: scripts/review_candidate.py:16-43 takes source from history.last even when that assessment was blocked or changing, rather than from the last clean verified state. |
| #1347 §4 | "Reuse the verified assessment. Revalidate publication and current state."<br>"Verify actual claims, links, instructions and applicable approvals. Retain unaffected evidence only with a documented decision. A change to review rules or visual requirements can affect the assessment."<br>"Senior reviewer checks the fix, sibling paths, regressions and affected requirements. Permit a prior clean 3D pass only with explicit independent evidence of no visual effect."<br>"Fresh independent visual assessment of affected behavior and variants with all applicable board, measurement and truth gates. Senior verifies code and cross-cutting impact."<br>"Escalate to a full independent review for each affected role." | partly met | Exact retry, lesson and visual-carry mechanisms exist, but SR-011 breaks the required source anchor after a blocked pass and the positive/negative scope matrix remains undemonstrated under SR-007. |
| #1347 §4 | "Consider geometry, transforms, shared state, serialization, undo, assets, shaders, rendering configuration, dependencies and generated output. Include negative tests where a seemingly unrelated change affects the rendered scene."<br>"A focused follow-up must verify the fix, adjacent variants, new failure modes and outstanding findings. A previous clean verdict cannot hide new adverse evidence. A reviewer may always broaden the scope." | partly met | needs_visual checks import closure and carry content, and this review investigated adjacent protocol variants. SR-011 shows the CLI can nevertheless present too narrow a delta after blocked history. |
| #1347 §4 | "Record every allowed carry against the **new** head. Preserve source evidence and the full comparison. No carry from an invalid or blocked pass, across unrelated history or over unresolved blockers. Recheck scope after every push. Require a direct independent senior finalization on the exact candidate even when implementation review was clean." | not met | Carry records target the new head, but SR-011 uses a blocked assessment as the next scope source and SR-013 allows legacy finalization without same-head clean implementation evidence. |
| #1347 §4 | "Give reviewers the access needed for the required tests and probes. A brief that forbids required verification must be corrected before starting the assessment." | cannot verify | The supplied brief forbids commands, so I personally ran no probe. Captured outputs were inspected and source-level counterexamples were used; live frozen, canonical-publication and CI confirmation remains unavailable. |
| #1347 §5 | "Inspect `.github/workflows/ci.yml`, required check names, concurrency, release classification, parity exemption handling and `scripts/check_pr_checks.py`. Document an event-to-job matrix."<br>"Preserve full required validation on new code and relevant base changes. A body-only edit, review publication or unrelated label change should not restart expensive test, render or build jobs or cancel an in-flight required run. Preserve title-based release classification and owner-only exemption label checks in both directions." | partly met | .github/workflows/ci.yml:6-17 and context.yml:6-82 separate triggers and concurrency while retaining the required name; ADR-094:127-143 documents the matrix. SR-007 records that the real event sequence is not fully demonstrated. |
| #1347 §5 | "Scope metadata checks to their real inputs. Never let a skipped job or a newer metadata-only run mask a failing, cancelled, pending or missing required result. Preserve exact-head verification, explicit retries and branch protection. Document any required repository settings before rollout."<br>"Test body edit during a running suite, title edit, relevant and irrelevant labels, label removal, synchronize, reopen, stale success, failed run followed by metadata success and a legitimate rerun. Demonstrate the resulting checks on the package draft where feasible without changing owner-only labels." | not met | scripts/check_pr_checks.py:24-83 and the static unit case provide partial guards, but build/proof/actions.json:1 does not demonstrate the requested event matrix and still has pending final-head checks. |
| #1347 §6 | "For each recurring mechanism, ask whether a deterministic regression, parameterized variant matrix, invariant or tooling check can catch it before review. Record the decision once with a test reference or a reason automation is unsuitable. Consolidate overlapping checks. Preserve specialist judgment for visual quality."<br>"Audit the ten prior accepted updates in `visual/appearance-sync.md`, `geometry/constraint-drag-roles.md` and `documentation/release-version-claims.md`. Identify existing pins and gaps. Demonstrate at least one reproducible check or existing regression that detects a known faulty case. Keep unrelated application changes out of this package." | met | ADR-094:149-156 records the six/three/one dispositions and deterministic owners; existing regression evidence and the new sensitivity fixtures demonstrate known faulty cases without unrelated application fixes. |
| #1347 §6 | "Extend the existing summary with human-readable and machine-readable output. Separate version sync, ordinary changes and visual packages. Report distinct heads, independent assessments by role/kind, clean/changes/blocked, invalid attempts by reason, corrections, carries, first clean and final clean, and later P0/P1 after clean. Distinguish same-head discoveries from regressions after a new commit." | partly met | Machine output now contains these categories and reintroduced-after-clean logic, but SR-006 shows human --ci output omits the CI block and the supplied historical capture does not match the current output schema. |
| #1347 §6 | "Count distinct stable findings by severity, origin and disposition. Preserve v1 eligibility rules, denominators, exclusions and unavailable values. Include owner escapes, fix regressions, refutations and repeated lesson updates." | partly met | scripts/review_history.py:558-572 and scripts/review_learning.py:320-359 now preserve v1 metrics and add current dispositions; build/proof/historical.json:1 lacks the new disposition and unavailable-time fields, so the captured baseline does not demonstrate them. |
| #1347 §6 | "Measure visible and raw comment sizes, separate evidence volume, CI runs and causes per head, and elapsed intervals for review, CI and owner handoff where timestamps exist. Distinguish publication time from actual work. Do not double-count concurrent intervals or infer active time from gaps." | not met | SR-006 gives three current counterexamples: frozen and regular CI intervals are unioned, human output omits CI, and visible_chars strips only HTML comments rather than Markdown markup. interval_union itself has an overlapping-interval test. |
| #1347 §6 | "Provide a reproducible baseline using #1326, #1337, #1338, #1339 and #1343. Compare equivalent histories rendered through v2 and report size reductions and avoided retries separately from actual measured time. Flag #1343's [owner override](https://github.com/cofade/open-garden-planner/pull/1343#issuecomment-8289494903) as incomplete review coverage. Never synthesize a historical clean result." | partly met | The 40 verdicts, 45,049 simulated characters and 1,226,327 raw characters recompute correctly, and #1343 final_coverage is false. The 937,108 denominator and avoided-retry count are not reproducible from the supplied summary; no historical clean result was synthesized. |
| #1347 §7 | "1. Complete local checks and open or reuse the draft. Run CI concurrently with independent reviews where possible." | met | Captured local outputs and the existing draft/Actions records show local gates and CI/review concurrency; final-head pending checks are reported separately rather than hidden. |
| #1347 §7 | "2. Resolve findings. Verify all applicable role evidence, including allowed carries, and complete independent senior finalization on the exact candidate. [The late P0 on #1343](https://github.com/cofade/open-garden-planner/pull/1343#issuecomment-8287297938) is the regression case for retaining this step." | not met | This round has open P0s, and SR-013 is a direct counterexample to exact-candidate implementation evidence preceding finalization on the legacy route. |
| #1347 §7 | "3. Before issuing the manual checklist, verify current head and base, applicable clean reviews, required CI, both frozen executable checks and the identity of the build to test. Record the candidate SHA and build identifier or digest in the handoff." | not met | scripts/review_learning.py:502-520 and scripts/review_candidate.py:114-153 implement the identity checks, but final-head checks are pending and SR-009 invalidates one of the two frozen checks. |
| #1347 §7 | "4. After positive owner confirmation, revalidate the same candidate, approval and checks immediately before ready and merge. **No additional independent review on an unchanged, fully approved candidate.** Preserve the merge head guard." | met | Confirm recomputes candidate identity and current checks without creating a review event; finalize-us retains --match-head-commit. |
| #1347 §7 | "5. On a manual defect, reopen the finding and fix cycle. On a changed head or build, invalidate stale manual approval and require the new candidate to pass the applicable checks and receive fresh owner confirmation. A red or pending check blocks merge. A transient CI retry alone must not trigger another code review." | partly met | Changed build/head, stale approval and pending-check cases are implemented and inspected in test_compact_archive_recovery_and_candidate; SR-011 and SR-013 leave review-cycle bypasses, and current pending checks block readiness. |
| #1347 §7 | "6. Cover the existing authorized version-sync path explicitly. Keep its independent review and existing authorization semantics. Avoid a second owner prompt where the existing procedure already covers it." | met | .agents/skills/finalize-us/SKILL.md:156-164 retains independent reviews, handoff and the original mechanical-sync authorization; the parametrized integration case exercises that path without another owner prompt. |
| #1347 acceptance | "- [ ] A maintainer can read the sample clean, changes, blocked, invalidated and finalization comments and navigate to complete evidence from a fresh checkout. Large histories stay compact and no open blocker disappears." | partly met | A real changes comment and detached retrieval exist, and offline fixtures cover other render types; the combined draft does not yet contain real clean, blocked, invalidated and finalization samples, tracked in SR-007. |
| #1347 acceptance | "- [ ] Automated tests demonstrate v1 replay, v2 reconstruction, version transition, idempotent retry, access failure, interrupted publication, tampering, pagination, wrong actor, concurrent publication and stale state. Use sanitized offline fixtures for routine tests." | met | The inspected unit/integration fixtures cover these protocol cases, including first-tail interruption, exact retry, wrong remote/actor, conflicting append, edited comments and stale candidates; build/proof/v2-tests6.out:1-15 reports 45 passed, not personally executed. |
| #1347 acceptance | "- [ ] Formatting-only errors require zero additional independent assessments. Missing substantive proof cannot pass. The same-head #1338 sequence is replayed with each decision explained." | not met | SR-010 is a formatting-only counterexample accepted by preflight, and the supplied evidence does not replay the complete same-head #1338 decision sequence with avoided retries separately counted. |
| #1347 acceptance | "- [ ] Positive and negative cases cover the review-scope matrix, cumulative deltas across multiple pushes, newly discovered blockers, direct finalization and the CI event matrix."<br>"- [ ] Integration tests cover the full #1345 success path, manual failure, changed candidate, stale approval, checks changing after approval and version sync. Demonstrate that no review starts after a positive unchanged-head confirmation." | partly met | test_compact_archive_recovery_and_candidate now covers the listed candidate cases and no-new-review assertion, but there is no direct test of review_candidate.scope and no complete real CI event matrix; see SR-007 and SR-011. |
| #1347 acceptance | "- [ ] Show the five-PR baseline, before/after comment examples, actual package review counts and CI observations. Clearly label simulated savings. Provide a follow-up measurement procedure for the next comparable PRs without making performance targets merge gates." | partly met | The PR labels savings simulated, historical.json and actions.json supply raw observations, and ADR-094:145-147 gives the follow-up procedure. SR-006/SR-007 leave metric comparability, denominator and final-head observation gaps. |
| #1347 acceptance | "- [ ] Update ADR-094 and related decisions as appropriate, `AGENTS.md` and `CLAUDE.md`, both skill libraries (`ogp-review-learning`, `ogp-change-control`, `finalize-us`, affected delivery/validation skills), native reviewer definitions and CLI help. Keep one authoritative workflow and remove conflicting instructions. Run context parity, skill citations and applicable repository gates." | partly met | The named files and CLI commands changed and captured parity, citation, lint and type outputs are green where complete; SR-009 leaves code contradicting the canonical frozen workflow, so the single-workflow requirement is not fully met. |
| #1347 acceptance | "- [ ] Exercise the real publication and retrieval path on the combined draft. State which rules govern that draft during transition. A candidate verifier must not be the sole authority approving its own introduction. Document migration and rollback and link both issues in the PR." | met | build/proof/history.json:1 contains the real round-1 publication; build/proof/replay.txt:1 records identical detached retrieval and independent original validation. ADR-094 documents transition/rollback, the PR links both issues, and this is a fresh independent round. |

Changes that no source asks for: none. The round-1 formatting-only hunks tracked as SR-008 are absent from the current full diff, and no unrequested application behavior change was found.

## Overall verdict
Needs significant rework and is not mergeable. SR-001 through SR-005 and SR-008 are verified resolved on the current head; SR-006 and SR-007 are only partial. The clean-build receipt, canonical remote checks and fail-closed archive tail are substantive improvements, but new P0 counterexamples remain in frozen invocation, preflight, review scope, history ordering, legacy finalization and stale-base publication. The captured final-head CI is queued and PR context is in progress, so readiness is independently blocked. I personally executed no commands, tests or probes under the supplied brief; every check result mentioned is inspected evidence, not my execution.

## Things that are actually fine
- SR-001 is resolved: freeze requires a clean exact head and writes a head-plus-bundle receipt at scripts/review_candidate.py:64-92; candidate refuses a mismatched receipt at lines 114-153, with stale-receipt and fresh-control fixtures plus an inspected freeze capture.
- SR-002 and SR-003 are resolved: both remote URLs are checked, reviewed objects are restored, unreconciled tails fail every reader, and build/proof/replay.txt:1 records detached retrieval plus independent original validation.
- SR-004 and SR-005 are resolved: exact heading order and open-finding impact/action are enforced, and the previously cited CI inventory and full-review wording drift is removed with drift checks.
- The baseline arithmetic is consistent where evidence exists: 17+2+7+4+10=40 valid verdicts, simulated sizes sum to 45,049, and raw sizes sum to 1,226,327; #1343 is explicitly marked final_coverage=false.
- Captured outputs report 35,238 passed/374 skipped/9 xfailed/261 subtests in the full-suite tail, 45 focused review-learning passes and 50 citation/skill-fact passes, plus clean lint/context/parity/Bandit/type captures. These are inspected results only; final-head Actions checks remain pending.

## Concrete problems (ranked by severity)
### P0
- **SR-006 (partial) — scripts/review_learning.py:266-294,338-359,415-445** — Reintroduced-after-clean counting and disposition fields are improved, but the measurement contract still fails: all workflows are unioned into one CI interval, human --ci output omits CI, and visible_chars counts Markdown destinations. #1337 is a concrete frozen-only first-attempt interval because its CI run is attempt 2. **Impact:** baseline timings and visible sizes are not comparable to the requested measures. **Action:** separate intervals by workflow with frozen self-tests excluded from regular CI, include CI in human output, measure rendered visible text, regenerate final-head evidence and add frozen-only/Markdown-link sensitivity fixtures.
- **SR-007 (partial) — build/proof/actions.json:1, historical.json:1, replay.txt:1; tests/integration/test_review_learning.py:530-694** — Real publication/replay and many offline cases now exist, but final-head checks are pending, the real CI event matrix and scope matrix are incomplete, the historical capture does not match current output fields, and the 937,108 denominator/avoided retries and several real sample verdict types remain undemonstrated. **Impact:** merging would close both issues with explicit acceptance evidence missing and required checks unreported. **Action:** complete the real event matrix and current-head checks, add scope tests, regenerate reproducible baseline evidence with valid-verdict denominators and avoided retries, exercise the remaining real sample types, and record post-merge ref retention when it occurs.
- **SR-009 — scripts/review_candidate.py:95-111; src/open_garden_planner/main.py:130-149; .github/workflows/release.yml:150-165** — Handoff uses subprocess.Popen/run with inherited standard handles, while the application expressly requires no inherited stdout to reproduce #291 and the canonical gate uses Start-Process -Wait -PassThru. **Impact:** a log_config regression can pass handoff through an inherited pipe yet fail for the owner using the shipping launch condition, producing a false frozen gate. **Action:** invoke the same canonical PowerShell script and log path as release/frozen-selftest, and add an inherited-handle faulty control plus a no-inherited-handle passing control; the two-line captured frozen output does not prove this invocation.
- **SR-010 — scripts/review_archive.py:23-46; scripts/review_history.py:237-340** — A legacy Markdown report prefixed with redundant prose still has the exact extracted heading tuple and no validator rejects the prefix; it is canonicalized with the preamble intact. **Impact:** the #1338 presentation failure can be published instead of receiving a local correction, violating the reporting-error contract. **Action:** reject any non-whitespace before the first required heading with a precise preflight error, or canonicalize it away, and add a #1338 preamble fixture proving zero new independent assessments.
- **SR-011 — scripts/review_candidate.py:16-43; scripts/review_history.py:391-443** — scope takes source from history.last for every verdict, while only clean verdicts set covered. After clean A, blocked B and fix C, it recommends reviewing only B..C rather than the cumulative delta from clean A. **Impact:** a blocked or changes assessment can incorrectly narrow the next independent review and hide unresolved regression surface. **Action:** anchor scope only to a clean verified head, escalate to the full applicable delta after blocked/invalid/unresolved history, and add blocked, invalid, cumulative multi-push and base-movement matrix tests.
- **SR-012 — scripts/review_learning.py:463-473; build/proof/history.json:1** — history --full returns all PR comments followed by all archived reports; the supplied export places the full round-1 assessment after two later decision comments and discards outer archive SHA/metadata from the full rows. **Impact:** a maintainer cannot reconstruct one chronological history with ordinary comments and immutable event identity from the machine output. **Action:** interleave compact comments, full assessments and ordinary comments by verified event order/timestamp, preserve archive SHA and event.json metadata, and pin an ordinary-comment-between-rounds fixture.
- **SR-013 — scripts/review_learning.py:201-205,480-498; scripts/review_history.py:391-443** — Compact publication requires clean same-head role evidence before finalization, but legacy publication only calls validate_round/publish; History.record merely requires any earlier implementation round. **Impact:** on a v1-transition draft, a clean finalization on head B can follow an implementation only on head A and then satisfy final verification without the required same-head implementation assessment. **Action:** move the same-head clean-implementation/finalization precondition into shared replay/record logic used by both protocols and add legacy and compact negative tests plus a valid same-head control.
- **SR-014 — scripts/review_learning.py:190-242,480-498,502-520** — Compact and legacy publication check the PR head but never compare the supplied base with current canonical master; that check exists only in handoff/confirm. **Impact:** if master advances from M1 to M2 while head H remains unchanged, a report based on M1 can still be archived and published as current evidence, contrary to the explicit stale-base rejection requirement. **Action:** validate baseRefName, current canonical master and merge-base before every archive/comment write in both protocols, with stale-base refusal and current-base control fixtures.

## Architectural smells
Enforcement is split across compact(), legacy publish(), History.record and scope(), so identical contracts differ by entry point; shared replay is the correct place for the finalization and scope invariants. Metrics also mix workflow populations and raw Markdown with rendered visible text, while history presentation appends two chronologies instead of preserving one event stream. These are contract-boundary problems, not opportunities for more fallback prose.

## What you'd do differently
Move finalization, clean-scope anchoring and stale-base preconditions into the shared path used by both publication protocols, and emit one timestamped event stream with outer archive metadata intact. Use the canonical no-inherited-stdout frozen invocation and reject redundant preamble before any write. Separate per-workflow and rendered-visible metrics, add the counterexamples above as mutation tests, and regenerate final-head evidence only after all required checks are green.

Review result: changes
## Review learning coverage
```json
{
  "kind": "implementation",
  "model": "Mistral Vibe",
  "harness": "Mistral Vibe",
  "verdict": "changes",
  "scope": "Senior implementation round 2 for PR #1350, base ff5609c16571e2e67a60031c7264da9255657b96 and head 9cba64719f700cead6a2c7fa7049849a744f324a. Read-only assessment of the complete diff, original issue and PR exports, archive/candidate/history/metrics source, workflows, tests and mirrored documentation. No application or visual behavior changed. I personally executed no commands, tests or probes and delegated nothing; all check results are inspected captures. History and replay were read only after the independent assessment, and all eight prior IDs were verified against current source.",
  "visual": false,
  "index_checked": true,
  "coverage": [
    {
      "id": "boundary",
      "status": "applied",
      "evidence": "Traced malformed Markdown, redundant preamble, stale base, wrong remote, missing Git objects and legacy finalization through scripts/review_archive.py:21-74 and scripts/review_learning.py:190-242,480-498. SR-010, SR-013 and SR-014 are explicit boundary counterexamples; inspections only, no personal probe."
    },
    {
      "id": "figures",
      "status": "applied",
      "evidence": "Recomputed 17+2+7+4+10=40, simulated sizes 24,100+964+6,067+3,674+10,244=45,049, and raw sizes 475,019+18,889+388,070+88,715+255,634=1,226,327 from build/proof/pr.json:1 and historical.json:1. Inspected test_overlapping_run_intervals and test_reintroduced_metrics_and_unavailable_times; SR-006 supplies frozen-only, human-CI and Markdown-visible counterexamples, while the 937,108 denominator is not reproducible from the supplied summary."
    },
    {
      "id": "release-version-claims",
      "status": "na",
      "evidence": "No project version, release tag, shipped-version status or wiki release line changes in build/proof/diff.txt. This PR changes the workflow for a future mechanical sync; it is not itself a release-close version sync."
    },
    {
      "id": "sensitivity",
      "status": "applied",
      "evidence": "Inspected test_metadata_cannot_cancel_code_or_mask_required_checks, test_compact_archive_recovery_and_candidate, test_tail_blocks_first_migration and test_preflight_rejects_reordered_and_unactionable. SR-009, SR-011, SR-013 and SR-014 are faulty variants the current guards do not catch. build/proof/v2-tests6.out:1-15 reports 45 passed; inspected, not executed."
    },
    {
      "id": "signals",
      "status": "na",
      "evidence": "The diff changes no commands, application or UI-panel signal subscription and no signal deduplication mechanism."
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
      "evidence": "No debounce, focus, UI selection or form-rebuild behavior changed; review_history.selection is lesson catalogue selection, not a pending UI edit."
    },
    {
      "id": "live",
      "status": "na",
      "evidence": "No scene3d, view3d, live geometry, mesh or model-reuse source changed; review-workflow prose and scripts have no rendered-frame effect."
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
      "status": "resolved",
      "origin": "first",
      "evidence": "Verified resolved at 9cba6471: scripts/review_candidate.py:64-92 requires a clean exact head, builds and writes {head, build}; lines 114-153 require the same identity at handoff/confirm. tests/integration/test_review_learning.py:530-694 exercises stale head/build receipts and fresh controls, and build/proof/v2-freeze6.out:1-4 binds the captured receipt to the reviewed head. SR-009 is a separate invocation defect, not a recurrence of missing build provenance.",
      "learning": "The accepted tests/sensitivity.md amendment now has a stale-binary guard and control; retain that deterministic check rather than adding another provenance lesson."
    },
    {
      "id": "SR-002",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "Verified resolved: scripts/review_archive.py:119-153 checks canonical fetch and push URLs and restores head/base/from objects; test_detached_clone_restores_superseded_revision at tests/integration/test_review_learning.py:656-694 covers a superseded head. build/proof/replay.txt:1 records a detached single-branch clone with canonical fetch/push remote retrieving an identical 47,985-character round-1 assessment and original validation as changes.",
      "learning": "The existing input/boundary.md wrong-remote and missing-object checks are now implemented and rehearsed; no additional storage lesson is warranted."
    },
    {
      "id": "SR-003",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "Verified resolved: scripts/review_learning.py:163-187 loads and reconciles the archive for every non-publication command, and lines 448-540 route summary, history, verify-pr, handoff and confirm through it. test_tail_blocks_first_migration at tests/unit/test_review_learning.py:583-604 requires summary, verify-pr, history, handoff and confirm to reject the first unreconciled tail.",
      "learning": "The accepted sensitivity fixture now covers the exact first-migration interruption and recovery control; no duplicate lesson is needed."
    },
    {
      "id": "SR-004",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "Verified resolved for the reported heading-order and unactionable-blocker defects: scripts/review_archive.py:45-50 requires the exact ordered heading tuple and specific impact/action for every open, partial or reintroduced finding. test_preflight_rejects_reordered_and_unactionable at tests/unit/test_review_learning.py:607-619 supplies both negative cases. SR-010 is a distinct redundant-preamble variant.",
      "learning": "Structured preflight now enforces the original contract; keep the new preamble case in the same input-boundary check rather than weakening field validation."
    },
    {
      "id": "SR-005",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "Verified resolved in current source: .github/workflows/ci.yml:6-17 and context.yml:6-82 implement the documented split; docs/07-deployment-view/README.md:307-325 lists eight workflows and separate context behavior; .agents/skills/ogp-change-control/SKILL.md:132-136,276-290,350-382 uses ADR-094 scope and the revised inventory. test_documented_ci_inventory_matches_workflow_keys and test_workflow_inventory_and_scope_language pin the documentation, with inspected context/citation captures green.",
      "learning": "The fix is documentation ownership plus drift checks, not another narrative; SR-009 is a new code-versus-canonical-invocation inconsistency tracked separately."
    },
    {
      "id": "SR-006",
      "severity": "P0",
      "status": "partial",
      "origin": "first",
      "evidence": "Improved but not complete: scripts/review_learning.py:320-359 now counts a reintroduced ID once per clean epoch and returns dispositions/review/owner-handoff fields; test_reintroduced_metrics_and_unavailable_times at tests/unit/test_review_learning.py:622-656 pins changed-head, same-head and unavailable values. Remaining counterexamples: ci_intervals at lines 266-294 unions every workflow, and historical.json:1 for #1337 has only Frozen self-test attempt 1 eligible while CI is attempt 2, yet reports 367 seconds; format_human summary at lines 415-445 never prints info['ci']; visible_chars at lines 338-343 removes only HTML comments and retains Markdown link destinations. historical.json also lacks the current disposition and unavailable-time fields.",
      "impact": "The summary still mixes regular CI with frozen self-tests, omits CI from human-readable output and overstates rendered visible size, so the required outcome measurements are not reliably comparable.",
      "action": "Report intervals per workflow with frozen self-tests separate from regular CI, include the CI block in human --ci output, compute visible text after Markdown rendering, regenerate historical evidence with the current schema, and add frozen-only and Markdown-link mutation fixtures.",
      "learning": "The accepted documentation/figures.md proposal improved epoch counting but did not cover workflow population or rendered visibility; improve that existing check as proposed below rather than creating a parallel metrics lesson."
    },
    {
      "id": "SR-007",
      "severity": "P0",
      "status": "partial",
      "origin": "first",
      "evidence": "Substantial evidence landed: build/proof/history.json:1 contains real round-1 publication and decisions; build/proof/replay.txt:1 records identical detached retrieval and original validation; tests/integration/test_review_learning.py:530-694 now covers version sync, manual failure, changed candidate/build, stale approval, checks changing and no new review rows; historical.json supplies the five-PR raw summary. Remaining: build/proof/actions.json:1 has final-head CI queued and PR context in progress; the real body-during-running/title/label/removal/reopen matrix and direct scope matrix are absent; historical.json does not match current output fields; the 937,108 original-verdict denominator and avoided-retry count are not derivable; real clean, blocked, invalidated and finalization samples and post-merge retention are not yet demonstrated.",
      "impact": "Multiple explicit closing acceptance items remain undemonstrated and required final-head checks have not reported, so merging now would close #1345 and #1347 with their evidence gate undone.",
      "action": "Complete and export the real CI event matrix and current-head checks, add positive/negative scope tests, regenerate the baseline with reproducible valid-verdict denominators and avoided formatting retries, exercise the remaining real sample types without synthesizing history, and record evidence-ref retention after merge.",
      "learning": "This remains an unmet evidence gate, not a request to infer execution from command strings or manufacture historical clean results; the completed replay and offline fixtures are verified only for their actual scope."
    },
    {
      "id": "SR-008",
      "severity": "P2",
      "status": "resolved",
      "origin": "first",
      "evidence": "Verified resolved by re-reading the complete current build/proof/diff.txt: the round-1-cited rewrap-only hunks are absent. Remaining changes in those regions implement needs_visual, event recording, carry and finalization behavior at scripts/review_history.py:185-207,352-389,512-546 and scripts/review_learning.py:18-41,162-204 rather than formatting-only churn.",
      "learning": "No reusable lesson is warranted; the diff-hygiene issue was ordinary review noise and is gone."
    },
    {
      "id": "SR-009",
      "severity": "P0",
      "status": "open",
      "origin": "new-evidence",
      "evidence": "scripts/review_candidate.py:95-111 launches smoke and --selftest with subprocess.Popen/run and no stdout/stderr redirection, so child standard handles are inherited. src/open_garden_planner/main.py:130-149 states the exact #291 counterexample: an inherited pipe lets isatty() answer and allows a log_config regression to pass, while only no-inherited-stdout launch reproduces the shipping failure. .github/workflows/release.yml:150-165 and .agents/skills/ogp-change-control/SKILL.md:260-265 require Start-Process -Wait -PassThru. The integration candidate test mocks exercise, and build/proof/v2-frozen6.out:1-2 supplies no invocation evidence.",
      "impact": "Handoff can certify a frozen build without exercising the no-inherited-stdout condition, allowing the #291 class of Agent API failure to reach the owner and release.",
      "action": "Use the canonical PowerShell Start-Process -Wait -PassThru script and self-test log path from release/frozen-selftest, then add an inherited-handle faulty control and no-inherited-handle passing control to the handoff sensitivity tests.",
      "learning": "Existing PF-CI-04/#291 documentation already owns the mechanism; improve tests/sensitivity.md to require the actual launch condition instead of adding a duplicate pitfall story."
    },
    {
      "id": "SR-010",
      "severity": "P0",
      "status": "open",
      "origin": "new-evidence",
      "evidence": "scripts/review_archive.py:23-46 accepts legacy Markdown by partitioning at the coverage marker and comparing only extracted ## headings; non-whitespace prose before the first heading is preserved and never rejected. scripts/review_history.py:237-340 checks required headings and verdict lines but has no first-content rule. Explicit counterexample: prefix an otherwise valid report with 'Progress narration'; the heading tuple remains exact and preflight canonicalizes the preamble into the published assessment instead of requesting local correction.",
      "impact": "The redundant-preamble regression from #1338 can still be published, violating the requirement that presentation errors be corrected locally without a fresh independent assessment.",
      "action": "Reject non-whitespace before the first required heading with a precise preflight error, or remove it during canonicalization, and add the #1338 preamble fixture proving no new review round is created.",
      "learning": "Improve the existing input/boundary.md validation matrix for alternate Markdown entry points; exact heading order alone does not cover preamble sensitivity."
    },
    {
      "id": "SR-011",
      "severity": "P0",
      "status": "open",
      "origin": "new-evidence",
      "evidence": "scripts/review_candidate.py:16-43 sets source=last.head without checking last.verdict or whether that head is clean. scripts/review_history.py:438-443 updates last for every assessment but sets covered only for clean verdicts. Explicit counterexample: clean A, blocked B, then fix C produces source=B and paths=B..C with decision 'review', instead of the cumulative A..C delta from the last clean verified state. No test in tests/unit/test_review_learning.py or tests/integration/test_review_learning.py calls review_candidate.scope.",
      "impact": "Blocked or changes assessments can incorrectly narrow subsequent independent review and allow unresolved regression surface to escape the required cumulative comparison.",
      "action": "Derive source only from a clean verified anchor, escalate to the full applicable delta after blocked/invalid/unresolved history, and add blocked, invalid, cumulative multi-push, changed-base and valid-control scope tests.",
      "learning": "Improve tests/sensitivity.md with a blocked-history scope mutation; the existing carry checks do not exercise this advisory scope state machine."
    },
    {
      "id": "SR-012",
      "severity": "P0",
      "status": "open",
      "origin": "new-evidence",
      "evidence": "scripts/review_learning.py:463-473 returns [all PR comments] + [all archived full reports], not a merged event sequence, and reduces archived rows to login/body while dropping archive SHA and event.json. build/proof/history.json:1 demonstrates the result: compact round 1 and two later decisions appear before the full round-1 assessment, so the full assessment is outside its original chronological position.",
      "impact": "A maintainer cannot reconstruct one chronological history with ordinary owner comments and immutable event identity from the machine-readable full-history output.",
      "action": "Interleave compact comments, full assessments and ordinary comments by verified event order/timestamp, preserve archive SHA and event.json metadata on each full row, and add an ordinary-comment-between-rounds chronology fixture.",
      "learning": "The durable store is append-only, but the retrieval projection breaks chronology; improve the existing evidence-retrieval check rather than changing the storage format."
    },
    {
      "id": "SR-013",
      "severity": "P0",
      "status": "open",
      "origin": "new-evidence",
      "evidence": "Compact publication requires history.verify(head, final=False) before finalization at scripts/review_learning.py:201-205. Legacy publication at lines 480-498 performs only validate_round and publish. History.record at scripts/review_history.py:391-443 requires only that some prior implementation round exists, then marks a clean finalization as covering its own head. Explicit nonvisual counterexample: implementation clean on A, then clean finalization on B through --legacy; replay accepts it and final verification can pass without a clean implementation assessment on B.",
      "impact": "The v1-to-v2 transition has a bypass around the exact-candidate implementation-review requirement, so incomplete role evidence can support readiness.",
      "action": "Enforce same-head clean implementation or an allowed verified carry before finalization inside shared History.record/replay logic for both protocols, and add legacy/compact refusal cases plus a valid same-head control.",
      "learning": "Improve tests/sensitivity.md to require protocol-independent finalization prerequisites; compact-only validation leaves the alternate entry point exposed."
    },
    {
      "id": "SR-014",
      "severity": "P0",
      "status": "open",
      "origin": "new-evidence",
      "evidence": "Compact publication checks data/head and view.headRefOid at scripts/review_learning.py:199-242 but never compares the base with current canonical master before Archive.append. Legacy publication at lines 480-498 likewise checks only head. The current-master and merge-base checks appear only in handoff/confirm at lines 502-520. Explicit counterexample: master advances M1→M2 while H is unchanged; a valid report with base M1 and head H still passes selection, head checks, archive append and comment publication.",
      "impact": "Stale-base evidence can be published as current, violating the explicit publication rejection contract even though later handoff may catch it.",
      "action": "Before every archive or comment write in both protocols, verify baseRefName, current canonical master and the report merge-base; add stale-base refusal and current-base passing controls.",
      "learning": "The existing input/boundary.md lesson already calls for mismatched CLI flags and alternate callers; add this Git-metadata case to that check rather than relying on downstream handoff."
    }
  ],
  "proposals": [
    {
      "file": "tests/sensitivity.md",
      "action": "improve",
      "reason": "SR-009, SR-011 and SR-013 survived the inspected 45-test focused capture because the guards do not exercise canonical frozen launch handles, blocked-history scope anchors or legacy finalization. Improve the existing sensitivity check rather than adding duplicate lessons. Evidence: https://github.com/cofade/open-garden-planner/pull/1350 and https://github.com/cofade/open-garden-planner/issues/1347.",
      "text": "Amend ## Check with:\n- Invoke the frozen self-test through the canonical Start-Process -Wait -PassThru path and assert no inherited stdout handle; include an inherited-handle faulty control.\n- After a blocked or invalid assessment, require scope to start at the last clean head or the full applicable base, never at the blocked head; include a cumulative two-push control.\n- Publish a finalization on a changed head without same-head clean implementation through both legacy and compact routes and require both to refuse it; include a valid same-head control.\nAmend ## Expected with:\nThe canonical frozen condition is exercised, blocked history cannot narrow review scope, and both publication protocols enforce the same finalization prerequisite.\n"
    },
    {
      "file": "input/boundary.md",
      "action": "improve",
      "reason": "SR-010 and SR-014 are alternate-input counterexamples: redundant preamble and stale Git base pass preflight/publication even though exact headings and head checks are present. Evidence: https://github.com/cofade/open-garden-planner/pull/1350 and https://github.com/cofade/open-garden-planner/issues/1347.",
      "text": "Amend ## Check with:\n- Prefix an otherwise valid legacy report with redundant prose and require preflight to return a local formatting correction without creating a review round; advance master after the report base and require publication to reject the stale base before any archive or comment write.\nAmend ## Expected with:\nPresentation errors and stale Git metadata are refused at the correct boundary before any archive or comment write.\n"
    },
    {
      "file": "documentation/figures.md",
      "action": "improve",
      "reason": "SR-006 shows that epoch counting alone does not make measurements comparable: #1337's first-attempt union is frozen-only, human output omits CI, and Markdown destinations are counted as visible characters. Evidence: https://github.com/cofade/open-garden-planner/pull/1350 and https://github.com/cofade/open-garden-planner/issues/1347.",
      "text": "Amend ## Check with:\n- Render compact Markdown to visible text before comparing visible characters, report CI intervals per workflow with frozen self-tests separate from regular CI, and include the CI block in human-readable --ci output; plant a frozen-only first-attempt run and a Markdown-link fixture.\nAmend ## Expected with:\nVisible sizes exclude markup and metadata, regular CI and frozen intervals are not mixed, and human and machine summaries report the same CI evidence.\n"
    }
  ],
  "version": 1,
  "role": "senior",
  "head": "9cba64719f700cead6a2c7fa7049849a744f324a",
  "previous": "f053eefa61c04ae2390f3868a21bf08b46c1bf4132717670631217e701c8e0d3",
  "base": "ff5609c16571e2e67a60031c7264da9255657b96",
  "suggested": [
    "boundary",
    "figures",
    "release-version-claims",
    "sensitivity"
  ],
  "catalogue": "7adf0768e6e2ae551e064b1564a063d200958979e7b0e1de59bbf0474c5baa49",
  "round": 2,
  "skill": "ogp-review-learning"
}
```