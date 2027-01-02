## Requirements coverage
Sources read:
- #1345 "Reorder finalization: independent reviews before owner manual testing" — closing — read through the complete export `build/proof/1345.json`; comments array empty.
- #1347 "Review learning v2: publish concise verdicts, reuse verified evidence and eliminate avoidable review and CI reruns" — closing — read through the complete export `build/proof/1347.json`; comments array empty.
- PR #1350 title, body, commits and closing references — author's claims — read through `build/proof/pr.json`; the closing references are exactly #1345 and #1347, matching the declared scope.
- Owner decision D1 (2027-01-02, issue #1352) — context only — supplied in the review brief for parallel CI/frozen work; no independent issue export was supplied.
- Complete `build/proof/diff.txt`, current source and tests, `suggest.json`, `scope.json`, all 13 behavioral-index entries and all four suggested references.
- `build/proof/history.json` — all 29 rows read only after the independent assessment; `historical.json` and `v2-baseline9.out` read in full.
- CI, replay, retrieval, ADR and captured gate evidence inspected, not personally executed. The proof directory was re-checked three times for the exact-head freeze artifacts.

Read-only work consisted of direct file reads. One read-only Git/grep inspection command was denied by approval policy and returned no evidence; it was not retried. No tests, builds, publication, delegation, edits or commits were performed. SHA and check facts were cross-checked against `pr.json`, `checks.json`, `actions.json`, `scope.json` and `suggest.json`.

| Source | Requirement | Verdict | Evidence |
|---|---|---|---|
| #1345 | "Change the finalization order so that owner manual testing happens only after the exact candidate head has completed all required independent reviews."<br>"Independent reviews are complete and clean on the exact head before the owner manual-test checklist is issued." | partly met | Handoff requires finalization at `scripts/review_learning.py:675-690`, but this head has open P0s and SR-011/SR-013 provenance escapes. |
| #1345 | "The owner tests that exact reviewed head or build, not an earlier commit." | partly met | Clean-head freeze and build identity are bound at `scripts/review_candidate.py:82-109,148-187`; the exact-head exercise artifacts were absent at the final proof-directory re-check, tracked in SR-007. |
| #1345 | "Wait for all required CI checks and both frozen-executable checks on that head." | partly met | `build/proof/checks.txt:1-27` honestly records pending main CI and passing context/other completed checks. D1 permits this review in parallel; finalization/merge remains gated and the freeze artifacts are absent under SR-007. |
| #1345 | "Give the owner the manual-test checklist for that exact reviewed head and build."<br>"The owner performs the manual tests." | deferred | Deferred by #1345's own sequence until clean exact-candidate finalization, green checks and verified handoff; owner testing is not yet due. |
| #1345 | "Positive owner confirmation is the last review-like gate before readiness and merge, provided all tests and CI are green."<br>"No additional independent review round is required after a fully positive owner manual-test confirmation." | partly met | `confirm` revalidates without publishing another review at `scripts/review_learning.py:675-690`, and the integration control checks stable review counts. SR-011 leaves changed requirements outside that revalidation. |
| #1345 | "If every manual check passes and all tests and CI remain green, mark the pull request ready and merge directly using the verified head. No further review round is required after the positive owner confirmation." | partly met | The unchanged-candidate path and merge-head guard exist, but current findings and pending evidence prevent readiness; changed requirements are not revalidated under SR-011. |
| #1345 | "A manual-test failure starts the normal fix and review cycle again." | partly met | `test_compact_archive_recovery_and_candidate` covers replacement implementation/finalization and stale receipts; SR-011 and SR-013 leave review-cycle bypasses. |
| #1345 | "Manual testing remains mandatory and sovereign. This proposal changes its position in the workflow, not its authority." | met | `AGENTS.md:229-243` and `.agents/skills/finalize-us/SKILL.md:8-11,31-65` retain explicit owner approval; a token is treated as an identifier, not consent. |
| #1345 | "The workflow documentation and review-learning rules are updated consistently, including `finalize-us`, `ogp-change-control`, `ogp-review-learning`, `AGENTS.md`, `CLAUDE.md`, and ADR-094 as applicable." | not met | The named files changed, but `docs/09-architecture-decisions/ADR-094-review-learning.md:218-222,260-266` contradicts itself on entity order and falsely claims complete envelope overwriting; see SR-006/SR-015. |
| #1347 | "**Implement together with #1345 in one draft PR.**"<br>"Use one shared readiness decision. Do not maintain two competing workflows." | partly met | One PR closes both issues, but SR-011/SR-013/SR-014 leave different evidence accepted by scope, publication and readiness paths. |
| #1347 | "Keep the independent final senior assessment, owner authority, branch protection, required tests, severity rules, specialist 3D truth gates and the ability to require another review whenever warranted. No round cap, automatic approval or merge based on a metric." | partly met | Owner authority, protection contexts, severity rules and direct finalization remain, with no cap or metric-driven merge. SR-013 weakens the independent final-assessment evidence. |
| #1347 | "Scope is repository tooling and workflow. Exclude unrelated product fixes, changes to CI duration thresholds (#1336) and retroactive edits to historical PRs." | met | The complete diff contains review tooling, workflows, tests and documentation only; no application-source, duration-threshold or historical-comment rewrite was found. |
| #1347 §1 | "Generate the PR comment deterministically from the validated record. Keep the full PR history readable in chronological order. Preserve a new event for each independent verdict. Never silently replace an earlier conclusion." | met | `scripts/review_archive.py` renders deterministically from archived records; `scripts/review_learning.py:606-645` reconstructs chronology, and all 29 published rows were read. |
| #1347 §1 | "Aim for 500–1,500 visible characters or fewer for clean reports. No minimum padding. Test a representative large clean history against a 1,500-character ceiling, including links. Keep machine metadata small and bounded. Measure raw and visible size." | partly met | `test_compact_large_history_format_and_privacy` inspects a large clean comment below 1,500 raw characters and bounded markers. SR-006 proves visible measurement is still wrong. |
| #1347 §1 | "Changes and blocked reports must identify outstanding blockers, stable IDs, severity, observed impact, actionable next step and evidence links. Group unchanged items compactly. Clearly distinguish new, partial, reintroduced, resolved, refuted and owner-reported findings. Never truncate a blocker to meet a size target." | not met | IDs, severity, status, links and non-truncation exist, but SR-004 accepts generic text that is neither an observed impact nor an actionable next step. |
| #1347 §1 | "Keep full JSON, coverage matrices, prior resolved lists, proposed lesson bodies, raw logs and invalid drafts out of the conversation. Collapsing the old payload in HTML alone leaves the API and context costs intact." | met | Compact comments contain summaries and immutable links; full assessments remain Git blobs rather than HTML-collapsed conversation payloads. |
| #1347 §1 | "Publish concise decisions, carry reasons and invalidations where they affect the audit trail or current approval. Avoid separate comments repeating the same resolution. Show the difference between a clean role verdict and overall merge readiness." | partly met | Compact assessments say role verdict and readiness are separate. SR-015 leaves decision/carry provenance incomplete or forgeable. |
| #1347 §1 | "Render counts from verified evidence. Distinguish tests run by this reviewer, independently checked existing results and unavailable proof. Never imply execution from a command string." | partly met | This review labels all captures as inspected and reports no personal execution. SR-006 leaves the implementation's visible counts unreliable. |
| #1347 §2 | "Record the storage choice and alternatives in the ADR before relying on it. Prefer a repository-controlled solution with the existing access model. Demonstrate retention, permissions, retrieval from a fresh checkout, failure recovery and expected cost. Avoid a new service unless justified. Expiring CI artifacts, a local worktree, an agent session or a mutable link alone cannot be the permanent record. Evidence publication must not change the reviewed application head or recursively trigger reviews." | partly met | ADR-094 records Git-ref storage, alternatives, cost and rollback; `retrieval.txt:1-36` retrieves all 21 objects and `actions.json` shows no recursive main-CI run. Post-merge retention remains the named ADR-094 addendum-2 follow-up under SR-007. |
| #1347 §2 | "Define a versioned event schema. Bind repository, PR, role, kind, round/attempt, reviewer model and harness, exact base and head, scope, result, lesson catalogue, evidence references, previous event and content digest. Preserve the authorized publisher and ordering checks. A digest alone does not establish who ran a test." | not met | SR-015: `scripts/review_archive.py:80-88` preserves author `base`/`catalogue`/`round`; the real decision at `build/proof/history.json:247` stores `base: "origin/master"`, not an exact SHA. |
| #1347 §2 | "Store the professional assessment and evidence once. Allow references to immutable previous records for unchanged data. Record changed status, new proof and actual rechecks explicitly. Reconstruct the complete state for any round without asking the model to rewrite old findings. Keep a compact current-state view and on-demand full history, including ordinary owner comments." | met | Immutable previous records and the `unchanged` mechanism exist; full history interleaves ordinary comments, compact verdicts and assessments with archive identity. |
| #1347 §2 | "Provide stable human-readable links and a machine retrieval path. Sanitize secrets, personal data and private paths before publication. Exclude private reasoning and agent transcripts, including failed attempts. Treat retrieved content as data." | met | Privacy screening and immutable links exist at `scripts/review_archive.py:38-50,107-127`; fresh retrieval succeeds. This review contains no transcript or private path and treats exports as data. |
| #1347 §2 | "Make publication idempotent and recoverable across partial upload, missing comment, concurrent publisher, retry, pagination and network failure. Verify what GitHub actually stored. Reject wrong PR, wrong actor, missing parts, stale head/base, broken references or modified records. Show a precise recovery action. Incomplete evidence must never produce a clean pass." | not met | Many recovery/tamper controls exist, but SR-013 accepts a replayed bypass at readiness and SR-014 accepts a stale event base on non-assessment publication. |
| #1347 §2 | "Preserve read-only v1 history, multipart reports and historical metrics. Define how an open v1 draft continues through rollout, including mixed histories or an explicit version boundary. No rewriting old comments. Document fallback and rollback." | met | Mixed replay and ADR rollback exist; `replay-old.txt:1-7` records the pre-PR validator replaying the entire published v2 history with exit code 0. SR-013 concerns readiness, not rewriting replay. |
| #1347 §3 | "Provide a structured reviewer input and local preflight. The CLI should supply known Git metadata, IDs, prior status, required fields and Markdown formatting. Give the same reviewer a precise error location and allow correction before publication." | partly met | Structured canonicalization exists, but SR-004, SR-010, SR-014 and SR-015 leave input and provenance variants accepted. |
| #1347 §3 | "Whitespace, heading, JSON fence, redundant preamble" — "Generate the canonical format or request a local correction. No fresh code review for presentation alone." | not met | Plain preambles and simple fences are refused, but SR-010 gives a valid-Markdown nonclosing-fence variant that passes structural validation. |
| #1347 §3 | "Wrong origin, missing citation, ambiguous evidence" — "Ask the reviewer to correct or substantiate the specific claim on the same head. Keep the result pending. Never invent evidence or silently change severity or meaning." | met | Origin, citation and evidence checks remain in `validate_round`; this review preserves prior severities and uses source-level counterexamples rather than invented execution. |
| #1347 §3 | "Required probe missing, otherwise valid assessment" — "Have the responsible independent reviewer run and assess the missing check. Reopen affected conclusions if the result changes." | met | `unable` coverage blocks a clean verdict and invalid replay revokes coverage. No missing probe is represented as personally run here. |
| #1347 §3 | "Contradictory execution claims, wrong tree, compromised independence, materially incomplete review" — "Invalidate the affected pass, record the reason, require a fresh independent assessment." | met | Invalid events require a sanitized reason and revoke anchors; compact publication rejects unsanitized original reports. |
| #1347 §3 | "Already published verdict is wrong" — "Append a linked correction or invalidation. Retain the original sanitized record and recompute readiness." | partly met | Append-only invalidation exists, but SR-013 allows historical bypass evidence to recompute readiness as clean. |
| #1347 §3 | "The last case must remain a substantive failure. Count formatting retries separately from independent reviews. The coordinator must never complete missing reviewer work on the reviewer's behalf." | met | Verdict metrics are restricted to implementation/finalization; retry history is recorded or explicitly unavailable in the regenerated baseline. This review did not repair missing reviewer work. |
| #1347 §4 | "Keep a full independent initial assessment for each applicable role. Preserve requirements-first review, fresh isolated worktrees, assessment before consulting previous conclusions, variant investigation and independent verification of prior fixes. Keep the 3D-before-senior order when a visual assessment is required." | met | Both issues were read before the diff and all history afterward; the complete delta and prior IDs were assessed in a separate review checkout. No visual source changed. |
| #1347 §4 | "For subsequent revisions, make the CLI show a decision per role with a reason, scope, source clean SHA if applicable and required evidence. Compare the entire intervening delta from that role's last verified state, including indirect effects, changed requirements and base movement. A filename match or the author's declaration alone cannot authorize reuse." | not met | `scope()` now compares the digest at `scripts/review_candidate.py:39-52`, but SR-011 proves finalization/handoff/confirm do not enforce it. |
| #1347 §4 | "Reuse the verified assessment. Revalidate publication and current state."<br>"Verify actual claims, links, instructions and applicable approvals. Retain unaffected evidence only with a documented decision. A change to review rules or visual requirements can affect the assessment."<br>"Senior reviewer checks the fix, sibling paths, regressions and affected requirements. Permit a prior clean 3D pass only with explicit independent evidence of no visual effect."<br>"Fresh independent visual assessment of affected behavior and variants with all applicable board, measurement and truth gates. Senior verifies code and cross-cutting impact."<br>"Escalate to a full independent review for each affected role." | partly met | Exact retry, lesson and visual-carry mechanisms exist. Changed requirements do not reliably escalate at finalization/readiness under SR-011; no visual delta was found in this review. |
| #1347 §4 | "Consider geometry, transforms, shared state, serialization, undo, assets, shaders, rendering configuration, dependencies and generated output. Include negative tests where a seemingly unrelated change affects the rendered scene." | met | The full behavioral index and import-closure/carry logic were inspected; no geometry, asset, shader, dependency or generated-output path changed. |
| #1347 §4 | "A focused follow-up must verify the fix, adjacent variants, new failure modes and outstanding findings. A previous clean verdict cannot hide new adverse evidence. A reviewer may always broaden the scope." | met | This round traced adjacent protocol, fence, entity and readiness variants and broadened the review to all prior IDs and the complete diff. |
| #1347 §4 | "Record every allowed carry against the **new** head. Preserve source evidence and the full comparison. No carry from an invalid or blocked pass, across unrelated history or over unresolved blockers. Recheck scope after every push. Require a direct independent senior finalization on the exact candidate even when implementation review was clean." | partly met | Carry records target the new head and direct finalization is required, but SR-011/SR-013 leave changed-requirements and historical-bypass routes. |
| #1347 §4 | "Give reviewers the access needed for the required tests and probes. A brief that forbids required verification must be corrected before starting the assessment." | met | The brief permitted read-only inspection and complete exports; independent static counterexamples support a changes verdict. No clean verdict or personal execution is claimed, and the denied command is reported. |
| #1347 §5 | "Inspect `.github/workflows/ci.yml`, required check names, concurrency, release classification, parity exemption handling and `scripts/check_pr_checks.py`. Document an event-to-job matrix." | met | Both workflows, `scripts/check_pr_checks.py:20-86`, `quality/master-protection.json:1-31`, ADR-094 and `ci-matrix.json` were inspected. |
| #1347 §5 | "Preserve full required validation on new code and relevant base changes. A body-only edit, review publication or unrelated label change should not restart expensive test, render or build jobs or cancel an in-flight required run. Preserve title-based release classification and owner-only exemption label checks in both directions." | met | Main CI triggers only open/synchronize/reopen; context handles edits/labels with title and parity inputs in a distinct concurrency group. The live matrix records metadata leaving main CI untouched. |
| #1347 §5 | "Scope metadata checks to their real inputs. Never let a skipped job or a newer metadata-only run mask a failing, cancelled, pending or missing required result. Preserve exact-head verification, explicit retries and branch protection. Document any required repository settings before rollout." | met | `test_metadata_cannot_cancel_code_or_mask_required_checks`, latest-attempt tests and `quality/master-protection.json` pin refusal; current-head pending state is reported honestly rather than masked. |
| #1347 §5 | "Test body edit during a running suite, title edit, relevant and irrelevant labels, label removal, synchronize, reopen, stale success, failed run followed by metadata success and a legitimate rerun. Demonstrate the resulting checks on the package draft where feasible without changing owner-only labels." | met | `ci-matrix.json`, `ci-matrix-notes.md:1-28` and `actions.json` record the live matrix, stale heads, failed-Lint/metadata sequence and legitimate rerun; automated pins cover the remaining cases. |
| #1347 §6 | "For each recurring mechanism, ask whether a deterministic regression, parameterized variant matrix, invariant or tooling check can catch it before review. Record the decision once with a test reference or a reason automation is unsuitable. Consolidate overlapping checks. Preserve specialist judgment for visual quality." | partly met | Many deterministic pins exist, but the current SR-004/SR-006/SR-010/SR-011/SR-013/SR-014/SR-015 variants escaped them. The proposals improve existing checks rather than adding parallel lessons. |
| #1347 §6 | "Audit the ten prior accepted updates in `visual/appearance-sync.md`, `geometry/constraint-drag-roles.md` and `documentation/release-version-claims.md`. Identify existing pins and gaps. Demonstrate at least one reproducible check or existing regression that detects a known faulty case. Keep unrelated application changes out of this package." | met | `build/proof/adr094.md` records the 6/3/1 audit and gaps; `test_wiki_release_labels_match_the_project_version`, constraint-rotation and appearance-sync regressions were inspected. No unrelated application change appears. |
| #1347 §6 | "Extend the existing summary with human-readable and machine-readable output. Separate version sync, ordinary changes and visual packages. Report distinct heads, independent assessments by role/kind, clean/changes/blocked, invalid attempts by reason, corrections, carries, first clean and final clean, and later P0/P1 after clean. Distinguish same-head discoveries from regressions after a new commit." | partly met | Categories, heads, role/kind counts, invalid reasons and late-head distinctions exist in the baseline. SR-015 leaves non-assessment round/base provenance unreliable. |
| #1347 §6 | "Count distinct stable findings by severity, origin and disposition. Preserve v1 eligibility rules, denominators, exclusions and unavailable values. Include owner escapes, fix regressions, refutations and repeated lesson updates." | partly met | The baseline preserves v1 rates, dispositions and explicit unavailable values. SR-006 leaves visible totals wrong and SR-015 leaves event attempt provenance unreliable. |
| #1347 §6 | "Measure visible and raw comment sizes, separate evidence volume, CI runs and causes per head, and elapsed intervals for review, CI and owner handoff where timestamps exist. Distinguish publication time from actual work. Do not double-count concurrent intervals or infer active time from gaps." | not met | Raw sizes, per-head runs and interval unions exist, but SR-006 gives a concrete numeric-entity visible-size error; unavailable review/owner times remain null rather than inferred. |
| #1347 §6 | "Provide a reproducible baseline using #1326, #1337, #1338, #1339 and #1343. Compare equivalent histories rendered through v2 and report size reductions and avoided retries separately from actual measured time. Flag #1343's [owner override](https://github.com/cofade/open-garden-planner/pull/1343#issuecomment-8289494903) as incomplete review coverage. Never synthesize a historical clean result." | partly met | All five records were read; 40 verdicts and 45,049 simulated characters recompute, raw characters total 1,226,327, retry data is explicitly unavailable and #1343 has `final_coverage: false`. SR-006 prevents endorsing every visible-size comparison. |
| #1347 §7 | "1. Complete local checks and open or reuse the draft. Run CI concurrently with independent reviews where possible." | met | The draft, independent rounds and Actions records coexist; `v2-full8b.out` ends with 35,268 passed and RC=0, inspected rather than rerun. |
| #1347 §7 | "2. Resolve findings. Verify all applicable role evidence, including allowed carries, and complete independent senior finalization on the exact candidate. [The late P0 on #1343](https://github.com/cofade/open-garden-planner/pull/1343#issuecomment-8287297938) is the regression case for retaining this step." | not met | This head has open P0 findings and no valid finalization may proceed until they are resolved and re-reviewed. |
| #1347 §7 | "3. Before issuing the manual checklist, verify current head and base, applicable clean reviews, required CI, both frozen executable checks and the identity of the build to test. Record the candidate SHA and build identifier or digest in the handoff." | partly met | The guard and identity receipt exist, but current findings, pending CI and absent exact-head freeze artifacts block handoff under SR-007. |
| #1347 §7 | "4. After positive owner confirmation, revalidate the same candidate, approval and checks immediately before ready and merge. **No additional independent review on an unchanged, fully approved candidate.** Preserve the merge head guard." | partly met | `confirm` rechecks identity, evidence, base, head and CI without another review; SR-011 omits current requirements from that revalidation. |
| #1347 §7 | "5. On a manual defect, reopen the finding and fix cycle. On a changed head or build, invalidate stale manual approval and require the new candidate to pass the applicable checks and receive fresh owner confirmation. A red or pending check blocks merge. A transient CI retry alone must not trigger another code review." | partly met | Changed build/head, stale approval and pending checks are pinned, and no review is started for a transient retry. SR-011/SR-013 leave alternate invalidation bypasses; current pending CI blocks merge. |
| #1347 §7 | "6. Cover the existing authorized version-sync path explicitly. Keep its independent review and existing authorization semantics. Avoid a second owner prompt where the existing procedure already covers it." | met | The version-sync branch of `test_compact_archive_recovery_and_candidate` and `.agents/skills/finalize-us/SKILL.md:156-164` preserve independent reviews and the existing mechanical authorization. |
| #1347 acceptance | "- [ ] A maintainer can read the sample clean, changes, blocked, invalidated and finalization comments and navigate to complete evidence from a fresh checkout. Large histories stay compact and no open blocker disappears." | partly met | Changes, blocked and decision samples plus fresh retrieval exist. Genuine clean/invalidated/finalization samples are not yet present; this is SR-007's evidence gate, not a request to synthesize history or a newly proven code defect. |
| #1347 acceptance | "- [ ] Automated tests demonstrate v1 replay, v2 reconstruction, version transition, idempotent retry, access failure, interrupted publication, tampering, pagination, wrong actor, concurrent publication and stale state. Use sanitized offline fixtures for routine tests." | partly met | The unit/integration files cover the named mechanisms, but SR-013/SR-014/SR-015 provide untested stale-readiness and non-assessment counterexamples. |
| #1347 acceptance | "- [ ] Formatting-only errors require zero additional independent assessments. Missing substantive proof cannot pass. The same-head #1338 sequence is replayed with each decision explained." | partly met | Plain formatting corrections create no round and the baseline preserves #1338 invalid reasons, but SR-010 admits another presentation variant and SR-006 corrupts visible measurement. |
| #1347 acceptance | "- [ ] Positive and negative cases cover the review-scope matrix, cumulative deltas across multiple pushes, newly discovered blockers, direct finalization and the CI event matrix." | partly met | Cumulative-push, blocked/invalid, metrics and live CI cases exist; SR-011 and SR-013 identify missing changed-requirements and historical-readiness negatives. |
| #1347 acceptance | "- [ ] Integration tests cover the full #1345 success path, manual failure, changed candidate, stale approval, checks changing after approval and version sync. Demonstrate that no review starts after a positive unchanged-head confirmation." | met | `test_compact_archive_recovery_and_candidate` covers the named paths and stable comment counts after confirmation; the captured full suite is green. |
| #1347 acceptance | "- [ ] Show the five-PR baseline, before/after comment examples, actual package review counts and CI observations. Clearly label simulated savings. Provide a follow-up measurement procedure for the next comparable PRs without making performance targets merge gates." | partly met | The baseline, real package history, CI observations, simulated labels and ADR follow-up procedure exist. SR-006 leaves visible-size and simulated-saving measurements unreliable. |
| #1347 acceptance | "- [ ] Update ADR-094 and related decisions as appropriate, `AGENTS.md` and `CLAUDE.md`, both skill libraries (`ogp-review-learning`, `ogp-change-control`, `finalize-us`, affected delivery/validation skills), native reviewer definitions and CLI help. Keep one authoritative workflow and remove conflicting instructions. Run context parity, skill citations and applicable repository gates." | not met | The named documents and CLI changed and captured gates are green where complete, but the ADR's entity-order contradiction and false envelope-overwrite claim leave conflicting instructions. |
| #1347 acceptance | "- [ ] Exercise the real publication and retrieval path on the combined draft. State which rules govern that draft during transition. A candidate verifier must not be the sole authority approving its own introduction. Document migration and rollback and link both issues in the PR." | met | Real v2 publication, independent original-validator replay, fresh retrieval, ADR transition/rollback and PR links to both issues exist; this is a fresh independent assessment. Sample-type gaps are recorded separately above. |
| PR #1350 | "No application behavior changes." | met | The complete base..head diff touches review scripts/tests, workflows, skills and documentation only; no `src/` application file changes. |

Changes that no source asks for: none. The debug case study, mirrored instruction updates and CI/document inventories are required by the linked issues and repository review rules. Round-1 formatting overreach SR-008 remains resolved.

## Overall verdict
Not mergeable as-is; changes are required before a fresh implementation review and any finalization. The archive, CI split and candidate-identity foundations are worth retaining, but the closing contract still has direct counterexamples. SR-001, SR-002, SR-003, SR-005, SR-008, SR-009 and SR-012 remain resolved. SR-014 is reintroduced through non-assessment metadata; SR-004, SR-006, SR-010, SR-011, SR-013 and SR-015 remain partial; SR-007 remains an open evidence gate, not a synthesized code defect. Current-head CI pending is allowed for this round by D1, but it and the absent exact-head freeze artifacts block later handoff/merge. This was a complete read-only assessment, not a blocked review: no tests or builds were personally run, and all captured results are identified as inspected evidence.

## Things that are actually fine
- Canonical fetch/push checks, expected-parent leases, object restoration and comment reconciliation are substantive; `retrieval.txt:1-36` resolves all 21 referenced objects from the canonical remote.
- The CI workflow split preserves required check names and exact-head verification, and the live event matrix shows metadata events leaving the main suite untouched.
- The original pre-PR validator replays the complete published v2 history with exit code 0 (`replay-old.txt:1-7`), and the complete 29-row history was available for disposition checks.
- Inspected captures report 35,268 passed/373 skipped/9 xfailed/261 subtests in the rerun, zero high-severity Bandit issues and no mypy regressions; these are not claimed as reviewer executions.

## Concrete problems (ranked by severity)
### P0
- **SR-004 (partial) — `scripts/review_lessons.py:28-35`, `tests/unit/test_review_learning.py:637-645`** — `detail()` treats any string of at least eight characters except four phrases as specific. Values such as `it broke` and `fixed it` therefore pass, while the test checks missing fields and then reuses an impact sentence as the action. **Impact:** compact blockers can lack the required observed impact and actionable next step. **Action:** reject generic/placeholder impact and action text and require a distinct observed impact plus concrete next step at every publication boundary; add negative variants for every OPEN status.
- **SR-006 (partial) — `scripts/review_learning.py:341-343`, `tests/unit/test_review_learning.py:910-951`, `docs/09-architecture-decisions/ADR-094-review-learning.md:218-222,260-266`** — Numeric entities are decoded before markup stripping, so `&#35;` becomes `#` and is then deleted; the ADR simultaneously says the opposite order and claims this prevents exactly that loss. The supposed wrong-total control ends in `or True`, so it cannot fail. **Impact:** visible/raw sizes and simulated savings can be materially wrong while the sensitivity test appears protective. **Action:** decode entities after markup stripping or use a real renderer, add independent `&#35;`/`&#42;` cases, remove the tautology and plant wrong totals that demonstrably fail.
- **SR-010 (partial) — `scripts/review_history.py:104-124`** — The fence regex accepts arbitrary trailing text and indentation. A line such as ` ```python ` inside an existing fence is treated as a closing fence even though CommonMark keeps it as code, so following required headings can be counted while still actually fenced. **Impact:** a report whose professional sections exist only as code can pass direct, legacy and compact validation. **Action:** use a Markdown parser or enforce valid closing fences (matching character/length, at most three spaces, trailing spaces/tabs only), with direct/legacy/compact nonclosing-fence negatives and a replay control.
- **SR-011 (partial) — `scripts/review_candidate.py:39-52`, `scripts/review_history.py:493-509,628-646`, `scripts/review_learning.py:264,675-695`** — `scope()` compares the requirements digest, but the approved anchor stores only head/base/kind, and finalization, handoff, confirm and verify-pr never compare current requirements with that anchor. A clean implementation under requirements R1 can therefore be followed by a clean finalization under changed R2 on the same head; legacy new events are also unbound. **Impact:** changed requirements escape the required cumulative review and can inherit owner approval. **Action:** store requirements provenance in the anchor and enforce the current digest at both publication routes and every readiness/confirmation boundary, failing closed on unbound legacy events; add R1→R2 finalization and post-approval change tests with unchanged controls.
- **SR-013 (partial) — `scripts/review_history.py:493-509,607-646`, `scripts/review_learning.py:489-495,691-695`** — New-publication anchor checks hold, but a replayed historical bypass finalization still sets `covered` and `last`; `verify()` checks only those fields and never requires implementation/carry provenance. Thus implementation on A plus bypass finalization on B can pass verify-pr/handoff on B. **Impact:** incomplete role evidence can still produce a clean readiness result despite replay being intentionally permissive. **Action:** preserve valid finalization provenance and enforce it in verify-pr/handoff/confirm and `final_coverage`, while leaving history replay readable; add a replayed-bypass readiness negative for both protocols.
- **SR-014 (reintroduced) — `scripts/review_archive.py:80-88`, `scripts/review_learning.py:279,669`** — The current-master guard checks `args.base`, not the event's bound `data["base"]`. For decision/carry/design/invalid events, an author-supplied stale base survives `setdefault()` and has no later assessment validator, so publication succeeds with current CLI metadata but stale record metadata. **Impact:** stale-base evidence can be archived as current, reopening the round-2 escape. **Action:** resolve and validate the actual event base for every event kind before any write; add non-assessment stale-event-base/current-CLI-base negatives.
- **SR-015 (partial) — `scripts/review_archive.py:80-88`, `tests/unit/test_review_learning.py:1023-1043`, `build/proof/history.json:247`** — `repository`, `pr` and `requirements` are overwritten, but `base`, `catalogue` and `round` use `setdefault()` and therefore trust author input. The test fakes only the first three fields, and the published decision record actually contains `base: "origin/master"` rather than an exact SHA. **Impact:** decision/carry/design/invalid audit records have forgeable or non-exact provenance, undermining reconstruction and role/kind measurement. **Action:** assign every envelope field from resolved publication bindings, store a full base SHA, and extend author-fake and exported-record tests across every event kind.
- **SR-007 (open evidence gate, not a code defect) — `build/proof/checks.txt:1-27`, `build/proof/history.json`, final `build/proof/` directory re-check** — The pack supplies the live CI matrix, complete baseline, original-validator replay, ten-lesson audit and fresh retrieval. Main CI is still pending under D1, and `v2-freeze-r5.out/.err`, `v2-exercise-r5.out/.err` and `freeze-receipt.json` were absent at the final re-check. Genuine clean/invalidated/finalization samples have not yet materialized, and post-merge retention remains the named ADR-094 addendum-2 follow-up. **Impact:** finalization/merge cannot yet close all acceptance evidence; this does not invalidate the independently proven code findings or justify synthesized history. **Action:** after fixes, obtain a genuine clean implementation and direct finalization on the exact candidate, add and inspect the exact-head freeze/exercise/receipt artifacts, re-verify CI at finalization, and record post-merge evidence-ref retention under the named follow-up.

## Architectural smells
Regex substitution is still serving as both a Markdown parser and a rendering oracle, which is why fence and entity variants keep escaping. Provenance is split across `clean`, `covered`, `approved`, `last`, CLI arguments and author-supplied event fields, while scope, publication and readiness enforce different subsets; one resolved versioned provenance object and one shared policy are needed. Several tests prove that a field or branch exists rather than that the guard rejects a faulty variant, most clearly the missing envelope fakes and the `or True` assertion.

## What you'd do differently
Resolve one versioned provenance record at publication—full base/head SHA, requirements digest, catalogue and round—and enforce it in scope, both publication routes, verify-pr, handoff and confirm, leaving replay as the only permissive reader. Replace regex Markdown handling with a real parser and make preflight reject semantic placeholders and nonclosing-fence variants. Add a failing mutation for every counterexample above before rerunning the full gates and requesting fresh implementation and finalization reviews; do not synthesize clean history.

Review result: changes
## Review learning coverage
```json
{
  "kind": "implementation",
  "model": "mistral-5-0-flash",
  "harness": "Mistral Vibe",
  "verdict": "changes",
  "scope": "Senior implementation round 5 for PR #1350, base b34ae27ede6be5a09a70a0fcb562a5fbca54dc40 and head 6ee8692cdad4ed9f09a4f75b38f99280cc6941e4. Requirements were read before the complete cumulative diff; current source, tests, all 13 index triggers, all four suggested references, all 29 history rows and the complete five-PR baseline were then inspected. Every round-1 through round-4 ID was verified against current code and history. Nonvisual repository tooling only; visual=false. Direct file reads only: no tests, builds, publication, delegation, edits or commits. One read-only Git/grep command was denied by approval policy and supplied no evidence. Captured CI/local/frozen results are inspected evidence, not personal executions; exact-head freeze artifacts were absent at the final proof-directory re-check and remain SR-007.",
  "visual": false,
  "index_checked": true,
  "coverage": [
    {
      "id": "boundary",
      "status": "applied",
      "evidence": "Traced missing/generic fields, fence variants, stale event metadata and every event kind through `scripts/review_archive.py:80-88`, `scripts/review_history.py:104-124` and both publication routes. SR-004, SR-010, SR-014 and SR-015 are explicit counterexamples; `test_preflight_rejects_reordered_and_unactionable` and `test_prepare_binds_envelope_and_refuses_missing_provenance` were inspected, not run."
    },
    {
      "id": "figures",
      "status": "applied",
      "evidence": "Recomputed 17+2+7+4+10=40 verdicts, 45,049 simulated characters and 1,226,327 raw characters from `pr.json` and the complete baseline; inspected `test_overlapping_run_intervals`, `test_reintroduced_metrics_and_unavailable_times` and `test_visible_totals_match_independent_rendering_oracle`. SR-006 supplies a numeric-entity wrong-size counterexample and a tautological wrong-total assertion."
    },
    {
      "id": "release-version-claims",
      "status": "applied",
      "evidence": "Read the lesson and ADR-094 ten-update audit; inspected `tests/unit/test_docs_truth.py::test_wiki_release_labels_match_the_project_version` at `tests/unit/test_docs_truth.py:53-79`. No project version, tag or shipped-version claim changed in this delta, and the existing pin remains present in the inspected green suite."
    },
    {
      "id": "sensitivity",
      "status": "applied",
      "evidence": "Inspected `test_compact_archive_recovery_and_candidate`, `test_scope_anchors_only_at_clean_verified_heads`, both finalization-laundering routes, `test_fenced_headings_and_verdict_are_not_structure` and `test_metadata_cannot_cancel_code_or_mask_required_checks`. SR-006, SR-010, SR-011, SR-013, SR-014 and SR-015 provide faulty variants those guards do not catch; no personal probe was run."
    },
    {
      "id": "signals",
      "status": "na",
      "evidence": "Full index and complete diff scanned: no commands.py, application.py or UI-panel subscription rewiring or deduplication mechanism changed."
    },
    {
      "id": "constraint-drag-roles",
      "status": "na",
      "evidence": "Full index and complete diff scanned: no constraint solver, drag propagation, compound undo or carried-child implementation changed; the lesson was read only for the requested prior-update audit."
    },
    {
      "id": "pivot",
      "status": "na",
      "evidence": "Full index and complete diff scanned: no canvas, species-assignment, geometry-apply, size, species or parent-pivot behavior changed."
    },
    {
      "id": "choices",
      "status": "na",
      "evidence": "Full index and complete diff scanned: no UI-panel incremental refresh, cached options or layer-choice behavior changed."
    },
    {
      "id": "pending",
      "status": "na",
      "evidence": "Full index and complete diff scanned: no UI debounce, focus, selection or form-rebuild path changed; review_history.selection is lesson selection, not a pending UI edit."
    },
    {
      "id": "live",
      "status": "na",
      "evidence": "Full index and complete diff scanned: no scene3d/view3d live geometry, mesh update or model-reuse source changed; rendered CI evidence was inspected but no visual effect is claimed."
    },
    {
      "id": "shadows",
      "status": "na",
      "evidence": "Full index and complete diff scanned: no scene3d/view3d shader, lighting, shadow or height-variation implementation changed."
    },
    {
      "id": "silhouette",
      "status": "na",
      "evidence": "Full index and complete diff scanned: no plant-forge or scene-builder repeated-element, needle, shoot or crown implementation changed."
    },
    {
      "id": "spread",
      "status": "na",
      "evidence": "Full index and complete diff scanned: no canopy fit, growth, seasonal-part or distance-simplification implementation changed."
    }
  ],
  "findings": [
    {
      "id": "SR-001",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "`scripts/review_candidate.py:82-109,148-187` requires clean exact HEAD before/after freezing, writes head plus build digest and recomputes identity at handoff/confirm. `test_compact_archive_recovery_and_candidate` contains stale-head/build refusals and fresh controls; exact-head exercise evidence remains SR-007.",
      "learning": "Resolved in current code: build provenance is bound to the candidate rather than inferred from a hash alone. The existing stale-binary sensitivity check remains sufficient."
    },
    {
      "id": "SR-002",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "`scripts/review_archive.py:130-181` checks canonical fetch/push remotes and restores referenced head/base/from objects. `test_detached_clone_restores_superseded_revision`, `test_wrong_push_remote` and `retrieval.txt:1-36` were inspected; all 21 referenced objects are retrievable.",
      "learning": "Resolved in code and supplied retrieval evidence: repository identity and missing-object recovery no longer rely on digest equality."
    },
    {
      "id": "SR-003",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "`archived()` loads and reconciles evidence before summary/history/verification at `scripts/review_learning.py:214-237`; `test_tail_blocks_first_migration` requires summary, verify-pr, history, handoff and confirm to reject the first unreconciled tail.",
      "learning": "Resolved at the shared reader: an unreconciled first v2 tail cannot be ignored in favor of an older clean v1 pass."
    },
    {
      "id": "SR-004",
      "severity": "P0",
      "status": "partial",
      "origin": "first",
      "evidence": "The direct/legacy/compact routes now call `detail()` for every OPEN status, but `scripts/review_lessons.py:28-35` accepts any eight-character string except four phrases. `it broke` and `fixed it` pass; `tests/unit/test_review_learning.py:637-645` checks missing fields and reuses an impact sentence as action. Related fence residue is SR-010.",
      "impact": "Materially incomplete blocker reports can still be published without a genuine observed impact and actionable next step, violating #1347 section 1.",
      "action": "Reject generic placeholders and require distinct, specific observed-impact and action text at every publication boundary; add semantic negative variants for open, partial and reintroduced findings on direct, legacy and compact routes.",
      "learning": "Partial: boundary uniformity improved, but length checking is surface compliance rather than the required specificity. Improve the existing input/boundary check and its mutation matrix."
    },
    {
      "id": "SR-005",
      "severity": "P0",
      "status": "resolved",
      "origin": "first",
      "evidence": "Mirrored skills use ADR-094 scope and concise archived verdicts; `docs/07-deployment-view/README.md` inventories the split workflows. `test_workflow_inventory_and_scope_language` and `test_documented_ci_inventory_matches_workflow_keys` pin the current language and job set. The remaining ADR entity contradiction is tracked in SR-006.",
      "learning": "Resolved for the reported CI inventory and review-scope drift; no additional narrative document is warranted."
    },
    {
      "id": "SR-006",
      "severity": "P0",
      "status": "partial",
      "origin": "first",
      "evidence": "Event-kind filtering and explicit format_retries_recorded/unavailable now hold, and the regenerated baseline shows unavailable values. However `scripts/review_learning.py:341-343` decodes `&#35;` to `#` before deleting markup, so literal visible punctuation is lost. ADR addenda 3 and 4 prescribe opposite orders at `docs/09-architecture-decisions/ADR-094-review-learning.md:218-222,260-266`. `tests/unit/test_review_learning.py:951` ends in `or True`, and the oracle does not exercise the new entity/fence variants.",
      "impact": "Visible/raw size comparisons and simulated savings can be materially wrong while the independent-oracle test gives false confidence.",
      "action": "Decode entities after markup stripping or use a real Markdown renderer; add independent numeric-punctuation, code-span, shortcut and nested-destination cases, remove every tautological assertion and demonstrate failing wrong-total controls in human and machine outputs.",
      "learning": "Partial: kind filtering, retry availability and baseline regeneration hold, but rendered measurement and sensitivity remain defective. Improve documentation/figures.md rather than adding a duplicate metrics lesson."
    },
    {
      "id": "SR-007",
      "severity": "P0",
      "status": "open",
      "origin": "first",
      "evidence": "The pack now includes the live event matrix, complete five-PR JSON, original-validator exit 0, ten-lesson audit and 21-object fresh retrieval. `checks.txt:1-27` records pending main CI under D1. Three final directory reads found no `v2-freeze-r5.out/.err`, `v2-exercise-r5.out/.err` or `freeze-receipt.json`. The 29-row history contains changes, blocked and decision samples but no genuine clean, invalidated or finalization assessment yet; post-merge retention remains ADR-094 addendum 2's named follow-up.",
      "impact": "Finalization and merge cannot yet demonstrate every closing acceptance item. This is an evidence gate, not a newly proven code defect and not a reason to synthesize a clean round.",
      "action": "After the code fixes, publish a genuine clean implementation and direct finalization on the exact candidate, add and inspect the exact-head freeze/exercise/receipt artifacts, re-verify required CI at finalization and record post-merge evidence-ref retention under the named follow-up.",
      "learning": "Open evidence gate only. Completed technical evidence is credited for its actual scope; missing future events are not fabricated or misreported as implementation defects."
    },
    {
      "id": "SR-008",
      "severity": "P2",
      "status": "resolved",
      "origin": "first",
      "evidence": "The complete current base..head diff was inspected; the round-1 formatting-only hunks have not recurred. Remaining changes are functional, tests or required mirrored workflow documentation.",
      "learning": "Resolved as diff hygiene; no reusable lesson is warranted."
    },
    {
      "id": "SR-009",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "`scripts/review_candidate.py:112-145` generates canonical Start-Process smoke and Start-Process -Wait -PassThru self-test scripts with OGP_SELFTEST_LOG. `test_exercise_uses_canonical_no_inherited_handle_launch` and `test_frozen_launch_handle_controls` provide faulty/passing controls; exact-head captured exercise remains SR-007.",
      "learning": "Resolved in code and test design: the canonical no-inherited-handle condition is exercised rather than masked by a subprocess pipe."
    },
    {
      "id": "SR-010",
      "severity": "P0",
      "status": "partial",
      "origin": "new-evidence",
      "evidence": "Simple fenced headings/verdicts are now refused by `test_fenced_headings_and_verdict_are_not_structure` and `test_fenced_structure_refused_on_publication_routes`. But `scripts/review_history.py:114-120` closes a fence on any matching marker with arbitrary trailing text; an info-string line that CommonMark treats as content becomes a false boundary, exposing subsequent headings to structural checks.",
      "impact": "A report whose required sections exist only inside an actual fenced code block can still pass new-publication validation instead of receiving a local correction.",
      "action": "Parse actual Markdown or enforce valid closing-fence syntax, and add info-string/nonclosing-fence variants for direct, legacy and compact routes while preserving historical replay tolerance.",
      "learning": "Partial: the simple fence case is pinned, but the hand-written parser still does not implement Markdown fence boundaries. Improve the existing input/boundary check."
    },
    {
      "id": "SR-011",
      "severity": "P0",
      "status": "partial",
      "origin": "new-evidence",
      "evidence": "`scope()` now escalates changed or unbound requirements at `scripts/review_candidate.py:39-52`, with an unchanged control in `test_scope_anchors_only_at_clean_verified_heads`. However `History.approved` stores only head/base/kind at `scripts/review_history.py:493-509`; `verify_implementation_anchor` at :628-646 and handoff/confirm at `scripts/review_learning.py:675-695` never compare the current digest. R1 clean implementation → R2 finalization on the same head therefore passes, and legacy new events remain unbound.",
      "impact": "An owner can change requirements without changing the head and have finalization/readiness reuse evidence that never covered the changed requirements.",
      "action": "Bind requirements into the approved anchor and require the current digest at finalization publication and verify-pr/handoff/confirm on both protocols; fail closed on unbound legacy events and add changed-before-finalization and changed-after-approval tests.",
      "learning": "Partial: advisory scope reuse is fixed, but the same changed-requirements escape remains at the enforcement boundaries. Improve the existing sensitivity check rather than creating a parallel scope mechanism."
    },
    {
      "id": "SR-012",
      "severity": "P0",
      "status": "resolved",
      "origin": "new-evidence",
      "evidence": "`scripts/review_learning.py:606-645` interleaves ordinary comments, compact verdicts and full assessments with archive SHA/event metadata. `test_history_full_interleaves_chronologically` pins an ordinary comment between rounds; all 29 current history rows were read in chronological order.",
      "learning": "Resolved in current code: full history preserves one chronology and immutable event identity."
    },
    {
      "id": "SR-013",
      "severity": "P0",
      "status": "partial",
      "origin": "new-evidence",
      "evidence": "Same-head changes and approved-base mismatch are now refused at both publication routes by `verify_implementation_anchor` at `scripts/review_history.py:628-646`, with dedicated legacy/compact pins. But replaying implementation A plus historical bypass finalization B leaves `covered=B` and `last=B`; `verify()` at :607-618 and verify-pr at `scripts/review_learning.py:691-695` require no implementation/carry anchor, so readiness can still pass on B.",
      "impact": "Incomplete or superseded role evidence can support exact-candidate readiness even though new finalization publication is correctly refused.",
      "action": "Preserve the provenance of a valid finalization and require its implementation/carry anchor in verify-pr/handoff/confirm and final_coverage, while keeping replay permissive; add historical-bypass readiness negatives for both protocols.",
      "learning": "Partial: publication-boundary provenance is improved, but readiness still trusts generic clean coverage instead of verified provenance. Improve the existing sensitivity check."
    },
    {
      "id": "SR-014",
      "severity": "P0",
      "status": "reintroduced",
      "origin": "new-evidence",
      "evidence": "`require_current_base()` still guards both routes using CLI metadata, and `test_publish_refuses_stale_base` holds for that path. But compact publication calls it with `args.base` at `scripts/review_learning.py:279,669`; non-assessment `data['base']` survives `setdefault()` at `scripts/review_archive.py:87-88` and skips assessment validation. A stale event base with current CLI base is therefore published.",
      "impact": "Stale-base evidence can be archived as current through decision, carry, design or invalid events, reopening the round-2 publication escape.",
      "action": "Resolve and compare the actual event base with current canonical master for every event kind before any archive/comment write; add non-assessment stale-event-base/current-CLI-base refusal tests and valid controls.",
      "learning": "Reintroduced through the newly added non-assessment envelope path. The existing input/boundary check must compare record metadata, not only CLI arguments."
    },
    {
      "id": "SR-015",
      "severity": "P0",
      "status": "partial",
      "origin": "missed",
      "earlier": "9cba64719f700cead6a2c7fa7049849a744f324a",
      "probe": "Inspect the round-4 decision records published on 6ee8692c and compare their inner keys and base values with #1347's exact-schema sentence; then supply author-fake base, catalogue and round values through non-assessment prepare/replay and trace compact publication.",
      "evidence": "Required model/harness/scope/result/evidence checks and repository/PR/requirements overwriting now exist. But `scripts/review_archive.py:80-88` uses `setdefault()` for base/catalogue/round, so author values survive; non-assessment events have no later validator for them. `tests/unit/test_review_learning.py:1023-1043` fakes only repository/PR/requirements. The real decision at `build/proof/history.json:247` stores `base: \"origin/master\"`, not an exact SHA.",
      "impact": "Decision, carry, design and invalid audit records cannot reliably establish exact base, attempt or lesson-catalogue provenance, undermining reconstruction and role/kind measurement.",
      "action": "Overwrite every envelope field from resolved publication bindings, store a full base SHA and require consistent metadata on replay; extend author-fake and exported-record tests to base/catalogue/round for every event kind before any write.",
      "learning": "Partial: the original missing-field defect is addressed, but the claimed overwrite is incomplete and already visible in published provenance. Improve the existing whole-input-boundary lesson and deterministic schema tests."
    }
  ],
  "proposals": [
    {
      "file": "input/boundary.md",
      "action": "improve",
      "reason": "SR-004, SR-010, SR-014 and SR-015 escaped the selected boundary through generic blocker text, a nonclosing fence with an info string, and author metadata that contradicts CLI metadata. These are variants of the existing whole-input check, not a new lesson. Evidence: https://github.com/cofade/open-garden-planner/pull/1350 and https://github.com/cofade/open-garden-planner/issues/1347.",
      "text": "Amend ## Check with:\n- Submit open findings whose impact/action are short generic placeholders rather than an observed impact and actionable step; require direct, legacy and compact routes to refuse them before any write.\n- Place required headings after a fence-like line with an info string that is not a valid closing fence; require structural validation to keep the entire block fenced and refuse the report on every new-publication route while retaining replay tolerance.\n- For every event kind, supply author values for base, catalogue and round that differ from the publication bindings, including a stale event base with a current CLI base; require the resolved full-SHA envelope to overwrite or refuse them before any archive or comment write.\nAmend ## Expected with:\nGeneric blocker text, fake fence boundaries and contradictory author/CLI provenance are refused at the correct boundary before any write.\n"
    },
    {
      "file": "tests/sensitivity.md",
      "action": "improve",
      "reason": "SR-011 and SR-013 survived the current scope and publication fixtures because changed requirements and historical bypass evidence were not carried through finalization and readiness. Improve the existing sensitivity matrix with those state transitions. Evidence: https://github.com/cofade/open-garden-planner/pull/1350.",
      "text": "Amend ## Check with:\n- Change linked requirements after a clean implementation and require both finalization routes plus verify-pr/handoff/confirm to refuse until a new review covers the changed requirements; include an unchanged-requirements control.\n- Replay a historical bypass finalization and require verify-pr/handoff/confirm and final_coverage to refuse it while history replay remains readable.\nAmend ## Expected with:\nChanged requirements and historical bypass evidence cannot launder readiness; only replay remains permissive.\n"
    },
    {
      "file": "documentation/figures.md",
      "action": "improve",
      "reason": "SR-006 shows that entity decoding order changes visible punctuation and that the current wrong-total assertion is tautological. The existing numerical-reproduction check owns both the renderer and its independent control. Evidence: https://github.com/cofade/open-garden-planner/pull/1350.",
      "text": "Amend ## Check with:\n- Render numeric entities that produce Markdown punctuation, including &#35; and &#42;, with an independent renderer and require literal punctuation to survive visible counting; remove tautological assertions and plant a wrong visible total that makes the test fail.\nAmend ## Expected with:\nEntity decoding cannot turn literal visible punctuation into markup, and the independent oracle has a demonstrated failing wrong-total control.\n"
    }
  ],
  "version": 1,
  "role": "senior",
  "head": "6ee8692cdad4ed9f09a4f75b38f99280cc6941e4",
  "previous": "578e1d34fd5ef8dfac4cc36659a26a6efbf152359531351c0814abc36d0f7d01",
  "base": "b34ae27ede6be5a09a70a0fcb562a5fbca54dc40",
  "suggested": [
    "boundary",
    "figures",
    "release-version-claims",
    "sensitivity"
  ],
  "catalogue": "be9da8ffa2ec3055ba2d514c0fb64bcea272278d2c0ea9ae795a1f0d9a8801fd",
  "round": 5,
  "skill": "ogp-review-learning",
  "repository": "cofade/open-garden-planner",
  "pr": 1350,
  "requirements": "c50ca9c72c273529fba97ca12653380210ed4aa449902bedd002845a1c763112"
}
```