---
id: ADR-094
title: "Learn from independent reviews on the draft PR"
status: "Accepted for implementation."
refs: ["#1323", "ADR-085"]
---

# ADR-094: Learn from independent reviews on the draft PR

**Status**: Accepted for implementation.

## Context

A reviewer can find a defect after several passes even though the first version
already exhibited it. A repair can also introduce a different defect. The old
handoff carried only the last round and opened a draft after review. Neither
commit messages nor the final review could distinguish those cases.

## Decision

Open the draft after the local gates and before independent implementation review.
Keep CI concurrent. The coordinator publishes each complete review as a separate
PR conversation comment. Keep the existing finalization review, manual approval,
branch protection and local checks. A clean independent review still covers the
whole applicable change every time, with no round limit.

The short native prompts require the mirrored `ogp-review-learning` skill. Its
reference files contain reusable checks. Both the author and reviewer select by
path and inspect the behavioral index independently. Every report addresses the
suggested checks, including explicit exclusions. Read previous verdicts after
independent assessment to reduce anchoring. Verify against actual Git trees.
Keep the specialized 3D measurements and owner preferences in their existing skills.

The skill defines the v1 JSON fields and operator procedure. Implementation and
finalization reports, design and invalid attempts, proposal decisions and carry
records form an ordered chain per PR. A SHA-256 digest of normalized Markdown
identifies the previous event and all parts of one report. Only PR-author records
are replayed. Keep secrets and personal data out. A digest detects accidental
changes and does not authenticate a person or establish that a probe was run.
The coordinator verifies evidence and the owner retains final judgment.

Use the original reviewed object and merge base for each selection. Local
verification requires access to those objects, including superseded revisions
after a rebase. Fetch missing commits by SHA before retrying. Never infer approval
from unavailable history. The current head and CI must pass before readiness.

Only an exact, accepted, mirrored lesson addition or improvement may carry a
clean pass over a lesson-only delta. Use direct evidence URLs when the citation
registry lacks a new number. Any registry change requires normal review.
3D approval may carry over a documented, provably nonvisual Markdown change.
Review the content as well as the paths. Rerender whenever uncertain.
Neither case transfers approval across unrelated history or replaces finalization.

## Consequences

The skill and CLI add work to each review. Raw reports stay on GitHub and lessons
stay small and searchable. No new service, runtime dependency or branch policy is
needed. Local tooling cannot prevent an operator from bypassing the procedure.
The coordinator must follow the gate. Judge trends in distinct discoveries,
fix regressions, refutations and manual escapes over comparable PRs. Exclude
legacy threads without v1 reports. A rate with no eligible cases is unavailable.
Never use a discovery rate or a target round count as a merge criterion.
