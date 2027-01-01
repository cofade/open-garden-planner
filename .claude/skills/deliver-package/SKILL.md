---
name: deliver-package
description: >
  Pick the next package of open issues and deliver it end to end — establish ground truth
  from GitHub, choose the package, plan against the issue bodies, implement in dependency
  order, run the full gate battery, verify on the frozen exe / live app, senior-review to
  clean, open a draft PR, and report only the manual tests the owner must still do. Use
  when asked to "take the next package", "pick the next issues and implement them",
  "deliver package N", or to work autonomously through a cluster of related issues rather
  than a single user story.
---

# Deliver a package

One pass from "what's next?" to a draft PR that has already survived everything an agent can
throw at it. A **package** here is a cluster of open issues that ship together — not a single
issue.

This skill **sequences** work and adds only what is specific to package scale. Every process
rule it needs already lives in `ogp-change-control` (gates, branching, versioning) and
`ogp-docs-and-writing` (the doc duty matrix); this file points at them rather than restating
them, because a second copy of a gate list is how a gate goes missing. Where this file and
those disagree, **they win and this file is the bug**.

## 1. Establish ground truth before choosing anything

Read the canonical source first, then the compact delivery aid:

- `gh issue list --state open --json number,title,labels,assignees` and each candidate's full
  `gh issue view <n>` — the real source for scope, status, dependencies and the decisions an
  issue is waiting on. **Exclude any issue carrying the `claimed` label** (already actively
  being worked on by another contributor/agent). **The issue tracker is the only work list**;
  the project-board automation was deleted in #293.
- `docs/roadmap.md` — current work, phase status and the one-line delivery index.
- merged PRs and `git log` — delivery history, used to verify work is actually on `master`.

**Packages are identified by convention, not by GitHub structure.** This repo does **not** use
GitHub sub-issues — `#237` and `#284` have none. Membership is carried in the issue *title
suffix* (`US-D2.4: … (Package D2, epic #237)`) and in a `> **Package … map & order**` blockquote
at the head of each body listing every sibling and their order — the exact wording varies
(`Package D map & order` on the D issues, `Package map & order` on F/G), so grep loosely. Read
that blockquote: it is the most current statement of the package's shape that exists. Do not
assume a number range is a package — `#311`–`#321` looks like one but contains `#319`
(Package D3) and `#321` (a standalone touch-input issue).

**GitHub outranks the roadmap.** Package F (`#312`–`#316`) and Package G
(`#311`, `#317`, `#318`, `#320`) are recorded in `docs/roadmap.md`; G is shipped.
Recheck issue state and merged history rather than carrying an old absence/status
claim forward. If the roadmap drifts, correct it in this package's PR.

```bash
GH="C:/Program Files/GitHub CLI/gh.exe"   # Windows dev machine; in a Linux/cloud session use
                                          # the GitHub MCP tools instead (ogp-change-control §2.6)
"$GH" issue list --state open --limit 60 --json number,title,labels,assignees
git log --oneline -15 origin/master
"$GH" pr list --state all --limit 10 --json number,title,headRefName,state,baseRefName
git branch -a --contains <merge-sha>      # is that merged PR's work really ON master?
```

**Stacked PRs are the local trap.** A PR whose base is another feature branch is invisible in
every "what is on master" view, and GitHub **permanently closes it** when that base branch is
deleted by the parent's merge — closed PRs cannot be retargeted. That cost a rebuilt PR in
Package 3 (#310's PR #324, refiled as #325). The recipe that actually worked: **rebase the child
branch onto `master` and open a fresh PR**. Better still, retarget the child to `master` *before*
merging the parent. If you find stranded work, land it first as its own PR and say so.

## 2. Choose the package

Prefer, in order:

1. The package on the **stated critical path** in `docs/roadmap.md` or the epic body, unless
   step 1 just invalidated it.
2. A package whose blockers are now resolved — recheck the issue and the roadmap row; a stale
   note can survive many releases after the blocker actually shipped.
3. A package whose issues form a real dependency chain, so shipping them together is cheaper
   than shipping them apart.

**An issue that states a recommendation is implementable.** Most decision-carrying issues here
carry an owner-authored *"Recommendation: …"* (or *"Recommended resolution: …"*, sometimes
mid-body rather than at the end) plus *"whatever is decided, the ADR must state
it and a test must pin it"* — that is pre-authorisation, not a blocker. Make the call, record it
in an ADR addendum, and surface it in the PR; never decide it silently in code. **Exclude only an
issue that poses an open question with no recommendation**, or one whose answer is a product call
rather than an architectural one. Treating every decision-carrying issue as excluded would drop
most of a package: #328 and #330 both name a decision *and* recommend an answer.

If a blocker is *inside* the package (issue A blocks issue B), that is an argument **for** taking
both, not for skipping B.

State the choice and the reasoning in one short paragraph before writing any code. If the honest
answer is that the highest-value package is blocked on the owner, say so and pick the next one —
do not invent work to look busy.

### Claim and assign every issue before starting

Right after finalizing the package selection — and **before** proceeding to Step 3 or writing
any code — claim every issue in the package so multi-contributor and multi-agent sessions do not
duplicate work or collide:

1. Re-verify none of the selected issues gained the `claimed` label since Step 1, and record the
   assignees each issue already has:
   ```bash
   "$GH" issue view <id> --json number,labels,assignees
   ```
2. Add the `"claimed"` label and assign each issue to the active GitHub account (`@me`):
   ```bash
   for id in <issue-numbers>; do
     "$GH" issue edit "$id" --add-label "claimed" --add-assignee "@me"
   done
   ```
   In a Linux/cloud session without `gh.exe` (`ogp-change-control` §2.6), use the connector's
   targeted `github_add_issue_labels` and `github_add_issue_assignees` actions; do not use a
   full-list update, which can clear unrelated labels or prior assignees.

A claim is a **reservation for the duration of the package**, not a permanent assignment. Keep a
ledger with one row per issue: the issue number, the claiming login (`"$GH" api user --jq .login`),
and whether the claim added the assignment (the issue had no assignee, or the claiming login was
not already among them). Step 8 uses the ledger to release exactly what this package took and
writes it into the draft PR body for the finalizer; a cleanup session after a handoff may run as
a different account, and an assignment that predates the claim must survive it.

## 3. Plan against the issue specs, not against a summary

Read each issue body in full. Issues here carry Verified repo facts (with `file:line` citations),
Contract, Acceptance criteria, Order/dependencies, Docs to update and Gates — usually more
current than the docs, and the citations may still have rotted. **Verify every `file:line` claim
against the code before building on it.** Where the spec is wrong about the code, trust the code,
follow it, and say so in the PR.

Load the skills each issue names in its "before starting" line, plus `ogp-change-control` and
`ogp-architecture-contract` always.

Branch off `master`, one branch and one draft PR per package (`ogp-change-control` §1 for the
naming). If the package is genuinely too large to review in one sitting, slice it (3a/3b/3c) and
heed the stacked-PR rule above.

## 4. Implement in dependency order, gating incrementally

Build the blocker first, then what it unblocks. Run `ruff check src/` after each substantial
piece and the tests for the subsystem you just touched before moving on — a failure found three
files later is three files of rework.

Two disciplines that apply specifically at package scale:

- **One canonical path, never a second one.** The repo's recurring failure mode is a parallel
  implementation that drifts from the original. `create_object` builds items through the loader's
  own `_deserialize_item_core` precisely to avoid a second construction path. If a package needs
  behaviour the GUI already has, **extract the shared path** and have both call it — never copy
  it. A `Callable` injection point with N call sites is N implementations of one behaviour, and
  nothing will tell you when one stops matching the others (see #326 for the worked example).
- **Wrap every user-visible string as you write it** (`self.tr()` / `QCoreApplication.translate`
  / `QT_TR_NOOP`), not in a cleanup pass. The i18n gate checks wrapped source keys in every registered locale; a
  hardcoded f-string sails straight past it (§11.4).

- **Agent parity, per action.** A user action that changes data is one operation that the GUI
  handler and its new MCP tool both call, with a parity scenario (`ogp-agent-parity`, ADR-084);
  `scripts/check_agent_parity.py` fails the build otherwise. Never raise a baseline number and
  never apply the `agent-parity-exemption` label.

Route to `ogp-qt-cad-reference` for canvas/geometry, `ogp-garden-domain-reference` for domain
logic, `ogp-architecture-contract` for serialization / undo / layers / beds / `agent_api` seams,
and **§8.14 + ADR-017 before touching anything bed-related**.

## 5. Test every layer the change touches

Per §8.10, **every user story ships at least one end-to-end integration test in
`tests/integration/test_<feature>.py` — no merge without it, no exceptions**, and every bug fix
pins its regression with a test **observed failing first**.

Beyond that, four habits that repeatedly find real defects here:

- **Assert the refusal path, not just the happy path.** Every agent write tool must leave the
  scene *and the undo stack* untouched when it refuses. A tool that half-applies and then errors
  passes a happy-path test perfectly.
- **Assert the undo-step count, not just that undo works.** "Exactly one undo step per agent
  operation" is a contract. `move_object`'s former two-step reparent case was fixed
  by #635 (v1.34.4); move, membership and their undo must now stay atomic.
- **Parametrise over the parameter a defect scales with.** A bug proportional to rotation is
  exactly 0 at rotation 0, so coverage of the default value proves nothing (#213 / PR #217 is
  the recorded case).
  Same for empty collections, single-element lists, and unset optionals.
- **Add a drift guard for anything inlined from elsewhere.** Inlined `ObjectType` name sets, enum
  value sets and tool-name lists each need a unit test asserting they still match the real
  source, or the next enum member silently escapes the package's coverage.

The gate battery is `ogp-change-control` §2.5/§2.8 plus its §4 step-4 checks (pytest / ruff /
bandit), and `ogp-build-and-run` for the mechanics; run **all** of it
after every review-driven fix, not the subset near the fix. The test rule (#1054, ADR-085):
Before a push, run the selected tests and the guard tests: `venv/Scripts/python.exe scripts/affected_tests.py`, then the commands it prints. Also run `ruff check src/ tests/ scripts/`, `bandit -r src/ --severity-level high` and, after a change of a user-visible string, the translation gate. Push and open the draft pull request before the first implementation review. Publish every verdict and verify clean reviews before readiness. CI runs the full suite, the perf set and the coverage floors. A pull request is not ready while a required check is red or has not reported. When the tool prints `FULL (harness)`, run `pytest tests/ -v` before the push; when it prints `FULL (closure)`, run the direct commands it prints and leave the rest to CI's full run. A change that is visible in 3D also needs the render tier on a GPU. After rebasing onto `master`, also re-run the guard set (`pytest tests/ -m "guard and not perf"`).

On the Windows dev machine that is:

```bash
venv/Scripts/python.exe scripts/affected_tests.py   # then the commands it prints
venv/Scripts/python.exe -m ruff check src/ tests/ scripts/
venv/Scripts/python.exe -m bandit -r src/ --severity-level high
PYTHONUTF8=1 venv/Scripts/python.exe scripts/update_translations.py
# Complete every registered target; the fill helper assists German only.
PYTHONUTF8=1 venv/Scripts/python.exe scripts/fill_translations.py
PYTHONUTF8=1 venv/Scripts/python.exe scripts/compile_translations.py
PYTHONUTF8=1 venv/Scripts/python.exe scripts/check_translations.py
venv/Scripts/python.exe -m pytest tests/unit/test_i18n.py -v
venv/Scripts/python.exe scripts/check_agent_context.py
venv/Scripts/python.exe scripts/check_agent_parity.py          # gates G1-G4, G6, G7
venv/Scripts/python.exe -m pytest tests/parity -n 0           # gate G5, the scenarios
venv/Scripts/python.exe -m PyInstaller installer/ogp.spec --noconfirm
```

…then **both** exe checks — the 8-second smoke *and* `--selftest`. They are
`ogp-change-control` §2.8's commands, not this file's, and this file deliberately does not
carry the literals: it opens by saying a second copy of a gate list is how a gate goes
missing, and an early draft proved the point by copying them into ten more documents. The
invocation traps (PowerShell does not wait on a GUI-subsystem process; a shell pipe hands
the windowed exe a real stdout) are in `ogp-build-and-run`.

## 6. Verify on the running artifact, not only in pytest

**Always.** `AGENTS.md` and `ogp-change-control` §2.8 both require a frozen-exe build, the
8-second smoke **and** `--selftest` before every merge; the only sanctioned excuse is a
Linux/cloud session that cannot run them, and then you **say so in the PR** rather than skipping
silently. pytest runs the source tree; users run the frozen exe, and the two have disagreed on
real releases in three different ways: #291 (the embedded server never started in the frozen
*windowed* exe, because uvicorn's log config dereferences `sys.stdout`, which is `None`
when it is launched with no inherited stdout handle — see §11.4's dated correction),
#277 (a micro mismatch between the core Qt runtime and the Qt 3D wheels of the old 3D view —
removed in Phase 17 L1.10 — that startup and the smoke both survived because that view was
imported **lazily** — nothing to do with stdout; a `console=True` build reproduces it fine), and
the `ogp.spec` `unittest` exclusion that silently broke DXF export in every built exe. Different
root causes, one shared shape: a subsystem that is dead while the process is alive.

Doubly so when the package touches startup, packaging, resources, or the Agent API. For an
**Agent API** package, add the dogfood run D1.4 established: launch the app, point a live MCP
client at the running server, and drive the new tools end to end. It is the only check that
exercises the real transport, the real marshaling hop and the real client's quirks. (Note what it
is *not*: the `?token=` connect-URL design came from the **owner's manual test** on Windows, not
from a dogfood run — ADR-036's "Addendum (manual-test finding)". Step 8's manual-test
sovereignty is not something automation retires.)

**Read what the run says, do not just read the exit code.** A failure is three different things
and they want opposite responses:

| The run shows | It probably means | Do |
|---|---|---|
| exe exits immediately (not 124) | a packaging / hidden-import break | fix `installer/ogp.spec`; never settle for "it works from source" |
| a tool errors only over the live client | transport or marshaling, not logic | fix the seam; a passing in-process test does not refute it |
| a tool returns plausible but wrong data | a genuine logic defect the fixtures missed | that is a finding — add the fixture, never adjust the assertion |

Record what a live run *surprised* you with in `docs/11-risks-and-technical-debt/` §11.4. A run
that only confirmed what you already believed was not worth the electricity.

## 7. Documentation duty — before it counts as done

The matrix is in `AGENTS.md` and `ogp-docs-and-writing`; follow it. Four items are easy to forget
at package scale and are checked here because every recent package PR owed all four:

- **`docs/roadmap.md`** — complete the package's US row and delete its design detail; the
  code, tests, ADR/FR and issue are the record. Update repository wiki sources in
  `docs/wiki/` and validate with `scripts/sync_wiki.py --check` (ADR-051). The published
  Roadmap is a pointer, not a second tracker. Reconcile direct wiki edits before copying
  pages; publish only after owner approval and protected merge.
- **`CLAUDE.md` + `AGENTS.md` "Where to Pick Up After Restart"** — replace the current
  handoff (release + next work), do not append a release narrative; update both in the
  same commit, then run `scripts/check_agent_context.py`.
- **A `debug-verbose` case study in both skill libraries** whenever the package fixed a
  non-obvious bug (symptom → wrong theories → key evidence → root cause → lesson), per
  `AGENTS.md`'s debugging section.
- **§11.4** for anything the package learned the hard way, and an **ADR addendum** for every
  decision an issue asked you to make.

Docs are **English-only** — never let a German UI label leak into doc prose.

## 8. Draft, independent review and handoff

Apply `ogp-review-learning` for author self-check. Push and open the draft first. Publish
concise verdicts linked to full assessments. Complete finalization, CI and frozen handoff before issuing the manual checklist. Follow ADR-094 for later revisions.

Run the `senior-reviewer` agent against the branch diff in a fresh worktree — **for each PR, using ADR-094 scope after fixes and direct finalization before handoff**. The gate itself, its
round-on-round catches, the unmet-gate carve-out and the reviews-are-not-oracles rule all live
in `ogp-change-control` §2.4; read it rather than this paragraph.

Six things that only bite at package scale:

- **Once per PR, not once per package.** A package that ships as two or three PRs needs a review
  per branch — a clean pass on one says nothing about the others.
- **Rounds compound.** Round 2 catches what round 1's *fix* broke, round 3 what rounds 1 and 2
  obscured (#240 / PR #251). Re-run after every round of fixes without a cap.
- **3D-visible work is reviewed twice.** If the package changes anything visible in the 3D
  view, the `ogp-3d-reviewer` pass (truth gates first, renders its own board) must come back
  without P0/P1 before the `senior-reviewer` pass; the `ogp-3d-creator` never approves its
  own work.
- **This skill never overrides a live instruction from the user.** It only refuses to let an
  unmet gate go unreported.
- **The reviewer's worktree has no `.env` and no real credentials.** Any claim it makes about
  "live-confirmed" behaviour is unverified; confirm it yourself. This is
  recorded nowhere else in this repo.
- **The reviewer checks every issue of the package against its own text.** Launch it with the
  brief skeleton of `ogp-change-control` §2.4, list every issue the PR closes under "Closes"
  and every issue it only touches under "Refers to without closing". A review whose
  "Requirements coverage" section misses one of the package's issues is not a clean pass.

### Open the draft with the ledger, then apply the claim dispositions

The package's **first draft PR is the authoritative ledger**. A sibling draft links to it and
reads/updates that record; it does not fork a copy. Open the reviewed draft with the ledger already
present (the first draft) or linked (a sibling), carrying every verified disposition and marking
only unresolved rows `pending — reconciliation not yet run`. Then verify the draft's closing
references and apply the disposition list below, writing each result to the authoritative record.
The handoff paragraph below explains the stop rule. `claimed` means "actively being worked on" (that is its label description),
and the README tells contributors that anything open without it is fair game. A package that
merges partial work, pauses or abandons must release the claims it is not landing, or the next
selection skips that work as if someone were on it.

**Start from the claim ledger record, not from the PR's prose.** Once the draft exists, read its
verified closing references:

```bash
"$GH" pr view <n> --json closingIssuesReferences
```

Use one disposition list for the ledger and the draft's closing references:

- **Retained for closure on merge:** this draft closes it; leave the claim alone.
- **Retained, active follow-up:** the package is still carrying the work on a sibling branch or
  PR. Keep `claimed`, and Step 9 names the branch or PR. A parked branch waiting on the owner is
  not active.
- **Waiting on the owner:** `owner-decision` wins; treat it as a release and add the label, even
  when a follow-up branch exists.
- **Released:** remove `claimed`; remove the assignment only if the claim added it. An assignment
  that predates the claim stays.
- **Dropped during planning or review:** it is in the ledger even if it appears in neither the
  "Closes" nor the "Refers to" list of the PR body. Release it.
- **Never claimed by this package:** leave it alone even if the draft names it as context.
- **Pending verification:** the connector cannot return `closingIssuesReferences`; mark the
  affected draft-dependent decisions pending in Step 9, naming the missing route. A pause or
  abandonment still releases every claim below, without a PR lookup.

The release command is `"$GH" issue edit <n> --remove-label "claimed"`; add
`--remove-assignee "<claimed-login>"` only when the ledger says the claim added the assignment.

**Paused or abandoned:** release every claim, including claims on issues with a follow-up branch.
A pause can happen before a draft exists, so this path needs no PR number. A live draft awaiting
manual testing is not a pause: it keeps its closing issues claimed and applies the dispositions
above to every other claimed issue. **Resuming after a pause:** repeat Step 2's claim check and
reacquire every issue before writing code; another contributor may have taken a released issue.

Step 9 reports the ledger with verified GitHub state: every claimed issue is either retained for
closure on merge by this draft, retained with a named live follow-up branch/PR, released, or
pending with the missing route named; owner-blocked work carries `owner-decision`.

The first draft PR's body is the **authoritative ledger** for the package; a sibling draft links to
it and reads/updates that record rather than copying it. Update each entry's disposition as it is
verified, so Step 9 and `finalize-us` read one current record.

In a Linux/cloud session, use the GitHub connector's user-read and dedicated add/remove label and
assignee actions for the ledger and cleanup (`ogp-change-control` §2.6); do not replace a full
label or assignee list. Verify the closing references through the GitHub GraphQL
`closingIssuesReferences` field (the `gh pr view` read above uses it). If the connector cannot
return that field, use the pending disposition above; the pause and abandonment rule still
releases every claim.

This rule exists because three package batches (#1050, #1178, #1185) left 11 issues carrying
`claimed` after their PRs merged partial work — no branch, no PR, and four of them (#806, #809,
#831, #1012) explicitly waiting on owner calls. Contributors read them as live work and skipped
them.

Then hand off: `ogp-change-control` owns the landing decision, `finalize-us` the post-approval
sequence (CI wait, tag-transition wait, version sync, wiki push). **Stop at the draft** — never
mark ready or merge until the owner confirms manual testing passed (§2.3
carries the list of designs that testing has killed).

## 9. Report

Close with, in this order:

1. what shipped, **per issue**;
2. what the gates say — each layer with its **actual numbers**, and any gate not run, named;
3. what the live / frozen run found, including anything it broke;
4. **only** the manual tests the owner must do — each with what to do, what a pass looks like,
   and what a failure would mean;
5. anything deliberately left out, and why;
6. confirm CI is green (`"$GH" pr checks <n> --watch --fail-fast` — the one gate that runs on a
   different machine than yours, and the only one that can disagree with your local run), and
   that every issue the package closes has `Closes #N` in the PR body, the base is `master`, and
   it is still a draft:
   ```bash
   "$GH" pr view <n> --json closingIssuesReferences,baseRefName,isDraft
   ```
   A package is by construction a multi-issue PR — the highest-density case for one issue
   silently missing its keyword and staying open forever.
7. the Step 2 claim ledger, verified on GitHub: every claimed issue is either retained for closure
   on merge by this PR, retained with a named live follow-up branch/PR, released, or pending with
   the missing route named; owner-blocked work carries `owner-decision`, not `claimed`.

A short honest list beats a long padded one. If something is blocked on the owner, name it and
stop there — **stopping at a draft PR with an honest checklist is a successful outcome.**

## When NOT to use this skill

- A single user story or a one-issue fix → the `AGENTS.md` workflow table + `ogp-change-control`.
- The post-approval wrap-up itself (merge, version sync, wiki) → `finalize-us`.
- Reviewing someone else's PR → `analyze-pr`.
- Deciding what proof a claim needs → `ogp-validation-and-qa`.
- Mechanical "how do I run this" questions → `ogp-build-and-run`.
