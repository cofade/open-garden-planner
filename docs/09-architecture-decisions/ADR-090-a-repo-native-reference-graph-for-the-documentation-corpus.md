---
id: ADR-090
title: "A repo-native reference graph for the documentation corpus, gated in CI"
status: "Accepted (issue #1034; owner decisions 2026-11-26 and 2026-12-10)."
refs: ["#1034", "#1035", "#1036", "#1037"]
---

# ADR-090: A repo-native reference graph for the documentation corpus, gated in CI

**Status**: Accepted (issue #1034; owner decisions 2026-11-26 and 2026-12-10).

**Context**: The project's knowledge lives in a large, densely cross-referenced Markdown
corpus, but the real structure is carried by plain-text IDs (`ADR-nnn`, `PF-XXX-nn`,
`FR-XXX-nn`) and issue numbers, not by Markdown links. Measured on 2026-11-26: 989 tracked
Markdown files (about 8.1 MB), 1 487 standard Markdown links to `.md` files, only 2
`[[wikilinks]]`, 4 393 plain-text ID references in Markdown and 905 in `.py` files. A link
checker cannot see an ID reference, and a file-level graph view collapses the corpus into
about fifteen hub nodes because the ADRs and FRs were one file each at the time (both split
in #1035 and #1036). Agents navigate the corpus with grep and the routing tables: good for
exact terms, weak for semantic recall ("the shadow flickers at sunset" vs "low-sun wobble")
and for multi-hop chains (issue → ADR addendum → pitfall → pinning test → code).

A second problem is honesty of the corpus itself: an ID can be mentioned for years without
ever being defined, and a pitfall's `Pinned by:` line can name a test that was renamed or
deleted. `tests/unit/test_pitfall_catalogue.py` already checks the pins; the ADR/FR
references had no such gate.

**Decision**:

1. **Stage 1 is a stdlib-only reference graph**, `scripts/knowledge_graph.py`. It builds
   nodes for ADRs (one file each, #1035), pitfalls (`PF-*`, ADR-061), functional
   requirements (one topic file each, #1036), user stories, issue/PR numbers, docs files,
   skill files, source modules and test files. Edges are *defines* (where an ID is
   declared), *mentions* (a plain-text ID in a file), *pins* (a pitfall's `Pinned by:`
   test) and *links* (a Markdown link to a tracked file).

2. **The index is built on demand and never committed.** The default output is
   `.cache/knowledge-graph/index.json`, git-ignored; CI builds its own copy for the gate.
   There is no generated artifact to keep fresh in review diffs.

3. **Scan scope is the owner's decision**: `docs/`, `.claude/skills/` (the
   `.agents/skills/` mirror is skipped, because `scripts/check_agent_context.py` already
   pins parity), `src/open_garden_planner/`, `tests/`, and `CLAUDE.md`/`AGENTS.md`. A file
   outside those roots (an agent worktree copy, a scratch folder) cannot enter the graph.

4. **The gate is required in CI**, in the "Agent context parity" job:
   `python scripts/knowledge_graph.py --check`. It fails on:
   - an ADR, pitfall or FR ID that is mentioned but never defined;
   - a pitfall whose `Pinned by:` test does not resolve to a file and, when named, a
     `def`/`class` in it;
   - a pitfall with no `Pinned by:` line at all;
   - an allow-list entry that has no reason or no longer dangles;
   - a vacuous scan (fewer than 200 files, 80 ADRs, 300 pitfalls or 300 FRs).

   Deliberate fake IDs live in `quality/knowledge-graph-allow.json` with one reason each.
   A pattern that would hide real dangling references is not allowed.

5. **Generated indexes are metadata, not references.** The generated
   `docs/functional-requirements/README.md` lists each prefix's *next free* number; the
   graph does not read those as mentions. A retired requirement is simply not defined
   again: a document that still names one is corrected, never given an invented
   definition.

6. **GitHub titles are a local cache, never content.** `--refresh-issues` asks `gh` for
   issue/PR **titles and states only**; bodies and comments are not cached or indexed. A
   build without network access works and leaves titles empty.

7. **Stages 2 and 3 wait for evidence.** Semantic search needs a new dependency and is
   planned only if everyday use of Stage 1 shows a search-by-meaning gap. MCP exposure
   comes only if CLI use shows it is worth it; the CLI is the interface. `build` also writes
   one Markdown page per defined ID under the git-ignored cache (`pages/`), linking the
   definition, its mentions, its pins and its outgoing references, so an Obsidian vault can
   show the ID-level graph without a committed artifact.

**Consequences**:

- No new dependency, no committed index, about seven seconds in CI for 2 300 files,
  2 599 definitions and 736 pins (measured 2026-12-13 on the developer machine).
- The definition formats are now load-bearing: an ADR filename `ADR-nnn-*.md`, a pitfall
  heading `### PF-XXX-nn`, an FR bullet `- **FR-PREFIX-nn** ...`. A change to those
  formats must change the scanner in the same PR.
- A new deliberate fake ID in a test is a visible, reasoned allow-list diff in review.
- `refs`, `chain`, `dangling` and `orphans` give agents and reviewers one command for a
  hop that used to be a grep (and `chain` reaches the code the pinning test imports).
- The gate is lexical: it cannot prove that a mention is *useful*, only that its target
  exists. Precision is a review concern, existence is the gate's.

**Alternatives considered**:

1. **Obsidian graph plus plugins** (Smart Connections, Dataview, a local REST MCP). Needs
   a running desktop instance, is unversioned and invisible to CI, Codex and worktree
   reviewers, and its file-level graph misses all plain-text ID references. Kept only as
   a human reading surface (`.obsidian/` is git-ignored).
2. **Convert every ID reference into a Markdown link.** Mechanically easy but touches
   thousands of lines across docs and about a thousand mentions in citation-gated skill
   files; heading anchors break on every rename; raw Markdown grows for agents with no
   gain over grep; code and tests stay uncovered.
3. **A hosted RAG or vector database.** Sends repository content to an external service
   and adds an account/credential dependency, against the project's local-first stance.
4. **Do nothing.** Grep plus routing tables works for exact terms. Rejected because the
   dangling-reference class is precisely what grep cannot find, and the pitfall pin chain
   is the project's most valuable navigational asset.
5. **Split pitfalls into one file per entry (#1037).** Declined after the graph ran: the
   ID-level nodes already give one node per entry, and the measured navigation did not
   justify moving 414 entries (ADR-061 addendum).

**References**: #1034, #1035, #1036, #1037, ADR-061, ADR-083; `scripts/knowledge_graph.py`;
`quality/knowledge-graph-allow.json`; section 8.10 (guard tests).
