"""Pins the skill-library citation-resolver gate into the test battery (#336).

Mirrors ``tests/unit/test_agent_context_sync.py``: the real corpus must be
clean, plus synthetic ``tmp_path`` cases pin each failure mode the gate is
supposed to catch.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from scripts.check_skill_citations import (
    KNOWN_EXCEPTIONS,
    REPO_ROOT,
    build_adr_pool,
    build_fr_pool,
    build_section_pool,
    check_adr_refs,
    check_fact_refs,
    check_file_line_refs,
    check_fr_refs,
    check_issue_refs,
    check_repo,
    check_section_refs,
    find_corpus_files,
)


@pytest.mark.guard
def test_real_corpus_citations_all_resolve() -> None:
    assert check_repo(REPO_ROOT) == []


def test_reference_files_are_checked_and_host_subtrees_are_excluded(tmp_path: Path) -> None:
    for name in ("example", "skill-creator"):
        folder = tmp_path / ".agents/skills" / name / "references"
        folder.mkdir(parents=True)
        (folder / "nested.md").write_text("See §8.99.\n", encoding="utf-8")
    found = find_corpus_files(tmp_path)
    assert [p.relative_to(tmp_path).as_posix() for p in found] == [
        ".agents/skills/example/references/nested.md"
    ]


def test_shared_fact_requires_one_exact_ast_match(tmp_path: Path) -> None:
    import json

    corpus = _write_corpus_file(tmp_path, "`fact:hidden-panel`\n")
    folder = tmp_path / "quality"
    folder.mkdir()
    (folder / "skill-facts.json").write_text(json.dumps({"hidden-panel": {
        "path": "sample.py", "expression": "panels.show('symbols', False)"
    }}), encoding="utf-8")
    code = tmp_path / "sample.py"
    for source, expected in [
        ("panels.show('symbols', False)", False),
        ("panels.show('symbols', True)", True),
        ("panels.show('other', False)", True),
        ("panels.show('symbols', False)\npanels.show('symbols', False)", True),
    ]:
        code.write_text(source, encoding="utf-8")
        assert bool(check_fact_refs(tmp_path, [corpus])) is expected


@pytest.mark.guard
def test_no_exemption_is_dead(monkeypatch) -> None:
    """An exemption that no longer needs to exist is an unwatched open door
    (mirrors tests/unit/test_settings_chokepoint.py's guard of the same name).
    """
    import scripts.check_skill_citations as mod

    for rel_file, raw in KNOWN_EXCEPTIONS:
        path = REPO_ROOT / rel_file
        assert path.exists(), f"exempt file no longer exists: {rel_file}"
        assert raw in path.read_text(encoding="utf-8"), (
            f"{rel_file} no longer contains the exempted citation {raw!r} — "
            "drop its exemption"
        )

    monkeypatch.setattr(mod, "KNOWN_EXCEPTIONS", {})
    errors = mod.check_repo(REPO_ROOT)
    for rel_file, raw in KNOWN_EXCEPTIONS:
        assert any(rel_file in e and raw in e for e in errors), (
            f"removing the exemption for {rel_file}:{raw!r} produced no "
            "error — this exemption is no longer needed, drop it"
        )


def _write_corpus_file(root: Path, text: str) -> Path:
    skill_dir = root / ".claude" / "skills" / "example"
    skill_dir.mkdir(parents=True, exist_ok=True)
    path = skill_dir / "SKILL.md"
    path.write_text(text, encoding="utf-8")
    return path


def test_detects_nonexistent_section_reference(tmp_path: Path) -> None:
    _write_corpus_file(tmp_path, "See §8.99 for details.\n")

    errors = check_section_refs(
        tmp_path, find_corpus_files(tmp_path), build_section_pool(tmp_path, [])
    )

    assert any("8.99" in e and "section reference" in e for e in errors)


def test_section_reference_passes_when_heading_exists_anywhere(tmp_path: Path) -> None:
    path = _write_corpus_file(tmp_path, "## 8.99 A real heading\n\nSee §8.99.\n")

    errors = check_section_refs(
        tmp_path,
        find_corpus_files(tmp_path),
        build_section_pool(tmp_path, [path]),
    )

    assert errors == []


def _write_adr(root: Path, number: int, h1: str | None = None) -> None:
    """One per-ADR file, as docs/09-architecture-decisions holds them (#1035)."""
    folder = root / "docs" / "09-architecture-decisions"
    folder.mkdir(parents=True, exist_ok=True)
    heading = h1 if h1 is not None else f"# ADR-{number:03d}: Real decision"
    (folder / f"ADR-{number:03d}-real-decision.md").write_text(
        f"---\nid: ADR-{number:03d}\n---\n\n{heading}\n", encoding="utf-8"
    )


def test_detects_nonexistent_adr(tmp_path: Path) -> None:
    _write_adr(tmp_path, 1)
    _write_corpus_file(tmp_path, "Per ADR-099 this is required.\n")

    errors = check_adr_refs(
        tmp_path, find_corpus_files(tmp_path), build_adr_pool(tmp_path)
    )

    assert any("ADR-099" in e for e in errors)


def test_detects_nonexistent_adr_in_the_middle_of_a_slash_list(tmp_path: Path) -> None:
    """Regression: a repeated regex group only keeps its LAST match, so
    'ADR-001/999/002' silently dropped the middle number from .groups().
    """
    _write_adr(tmp_path, 1)
    _write_adr(tmp_path, 2)
    _write_corpus_file(tmp_path, "Rejected repeatedly (ADR-001/999/002).\n")

    errors = check_adr_refs(
        tmp_path, find_corpus_files(tmp_path), build_adr_pool(tmp_path)
    )

    assert any("ADR-999" in e for e in errors)


def test_real_adr_passes(tmp_path: Path) -> None:
    _write_adr(tmp_path, 1)
    _write_corpus_file(tmp_path, "Per ADR-001 this is required.\n")

    errors = check_adr_refs(
        tmp_path, find_corpus_files(tmp_path), build_adr_pool(tmp_path)
    )

    assert errors == []


def test_an_adr_file_without_its_h1_does_not_count(tmp_path: Path) -> None:
    """A file name alone is not a decision: the file must open with '# ADR-nnn:'."""
    _write_adr(tmp_path, 1, h1="## ADR-001: demoted heading")
    _write_corpus_file(tmp_path, "Per ADR-001 this is required.\n")

    errors = check_adr_refs(
        tmp_path, find_corpus_files(tmp_path), build_adr_pool(tmp_path)
    )

    assert any("ADR-001" in e for e in errors)


def test_the_generated_index_is_not_an_adr_source(tmp_path: Path) -> None:
    """The old single-file form in README.md no longer defines an ADR (#1035)."""
    folder = tmp_path / "docs" / "09-architecture-decisions"
    folder.mkdir(parents=True)
    (folder / "README.md").write_text("## ADR-001: Real decision\n", encoding="utf-8")
    _write_corpus_file(tmp_path, "Per ADR-001 this is required.\n")

    errors = check_adr_refs(
        tmp_path, find_corpus_files(tmp_path), build_adr_pool(tmp_path)
    )

    assert any("ADR-001" in e for e in errors)


def _write_fr_topics(tmp_path: Path) -> None:
    folder = tmp_path / "docs" / "functional-requirements"
    (folder / "3d").mkdir(parents=True)
    (folder / "agent-api.md").write_text(
        "# Agent API\n\n- **FR-AGENT-01**: something\n- **FR-AGENT-12a** (#366): more\n",
        encoding="utf-8",
    )
    (folder / "3d" / "workspace.md").write_text(
        "# 3D workspace\n\n- **FR-3D-WS-01**: the pane\n- **FR-ICON-3C-02**: a menu\n",
        encoding="utf-8",
    )


def test_detects_nonexistent_fr(tmp_path: Path) -> None:
    _write_fr_topics(tmp_path)
    _write_corpus_file(
        tmp_path, "See FR-77 and FR-AGENT-99 and FR-3D-WS-09 for the contract.\n"
    )

    errors = check_fr_refs(tmp_path, find_corpus_files(tmp_path), build_fr_pool(tmp_path))

    assert any("FR-77" in e for e in errors)
    assert any("FR-AGENT-99" in e for e in errors)
    assert any("FR-3D-WS-09" in e for e in errors)


def test_family_names_resolve_against_the_prefixes(tmp_path: Path) -> None:
    _write_fr_topics(tmp_path)
    _write_corpus_file(
        tmp_path,
        "Families FR-AGENT, FR-3D-WS, FR-ICON-3C and the group FR-3D-* resolve; "
        "placeholders FR-<PREFIX>-nn and FR-SUN-xx are skipped.\n",
    )

    errors = check_fr_refs(tmp_path, find_corpus_files(tmp_path), build_fr_pool(tmp_path))

    assert errors == []


def test_upper_case_placeholders_are_not_families(tmp_path: Path) -> None:
    _write_fr_topics(tmp_path)
    _write_corpus_file(tmp_path, "Template: FR-AGENT-NN, FR-UI-XX, FR-X-nn.\n")

    errors = check_fr_refs(tmp_path, find_corpus_files(tmp_path), build_fr_pool(tmp_path))

    assert errors == []


def test_fr_references_are_checked_across_docs_but_not_the_generated_index(
    tmp_path: Path,
) -> None:
    from scripts.check_skill_citations import find_fr_doc_files

    _write_fr_topics(tmp_path)
    adr_dir = tmp_path / "docs" / "09-architecture-decisions"
    adr_dir.mkdir(parents=True)
    (adr_dir / "ADR-001-a.md").write_text("Per FR-AGENT-77 and FR-AGNET.\n", encoding="utf-8")
    (tmp_path / "docs" / "functional-requirements" / "README.md").write_text(
        "| FR-AGENT | [agent-api.md](agent-api.md) | 2 | FR-AGENT-13 |\n", encoding="utf-8"
    )

    files = find_fr_doc_files(tmp_path)
    errors = check_fr_refs(tmp_path, files, build_fr_pool(tmp_path))

    assert any("ADR-001-a.md:1: 'FR-AGENT-77'" in e for e in errors)
    assert any("ADR-001-a.md:1: 'FR-AGNET'" in e for e in errors)
    assert not any("README.md" in e for e in errors)


def test_a_misspelt_family_is_reported(tmp_path: Path) -> None:
    _write_fr_topics(tmp_path)
    _write_corpus_file(tmp_path, "See FR-AGNET and FR-2D-* for the contract.\n")

    errors = check_fr_refs(tmp_path, find_corpus_files(tmp_path), build_fr_pool(tmp_path))

    assert any("'FR-AGNET' names no requirement family" in e for e in errors)
    assert any("'FR-2D-*' names no requirement family" in e for e in errors)


def test_an_old_chapter_number_no_longer_resolves(tmp_path: Path) -> None:
    """``FR-27``/``FR-1`` named chapters of the retired single file (#1036)."""
    _write_fr_topics(tmp_path)
    _write_corpus_file(tmp_path, "See FR-27 and FR-1 for the contract.\n")

    errors = check_fr_refs(tmp_path, find_corpus_files(tmp_path), build_fr_pool(tmp_path))

    assert any("FR-27" in e for e in errors)
    assert any("FR-1," in e or "'FR-1'" in e for e in errors)


def test_real_fr_ids_pass(tmp_path: Path) -> None:
    _write_fr_topics(tmp_path)
    _write_corpus_file(
        tmp_path,
        "See FR-AGENT-01, FR-AGENT-12a, FR-3D-WS-01 and FR-ICON-3C-02 for the contract.\n",
    )

    errors = check_fr_refs(tmp_path, find_corpus_files(tmp_path), build_fr_pool(tmp_path))

    assert errors == []


def test_file_line_citation_to_deleted_file_fails(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    _write_corpus_file(tmp_path, "See `nonexistent_module.py:10` for the fix.\n")

    errors = check_file_line_refs(tmp_path, find_corpus_files(tmp_path))

    assert any("does not exist under" in e for e in errors)


def test_file_line_citation_without_a_symbol_span_is_rejected(tmp_path: Path) -> None:
    """A bare `file.py:line` citation only proves "the file has N lines" —
    worthless on a large file, and how core/object_types.py:595/608/622 sat
    wrong by 76 lines undetected (#336 round-3 review). A symbol span is
    mandatory now; this pins that the gate demands one rather than silently
    downgrading to a line-count-only check.
    """
    src = tmp_path / "src" / "pkg"
    src.mkdir(parents=True)
    (src / "mod.py").write_text("x = 1\n" * 20, encoding="utf-8")
    _write_corpus_file(tmp_path, "See `pkg/mod.py:5` for the fix.\n")

    errors = check_file_line_refs(tmp_path, find_corpus_files(tmp_path))

    assert any("no trailing" in e and "symbol" in e for e in errors)


def test_file_line_citation_resolves_outside_src(tmp_path: Path) -> None:
    """Regression: the resolver used to search src/ only, so a citation to a
    real file under tests/ or scripts/ was reported as nonexistent.
    """
    tests_dir = tmp_path / "tests" / "unit"
    tests_dir.mkdir(parents=True)
    (tests_dir / "test_thing.py").write_text("def test_it():\n    pass\n" * 10, encoding="utf-8")
    _write_corpus_file(
        tmp_path, "See `tests/unit/test_thing.py:1` `test_it` for the fixture.\n"
    )

    errors = check_file_line_refs(tmp_path, find_corpus_files(tmp_path))

    assert errors == []


def test_file_line_citation_with_generic_symbol_needs_matching_literal(
    tmp_path: Path,
) -> None:
    """Regression: a generic, recurring name (like a one-line setter reused
    for several panels) must not pass just because *some* call to it exists
    in the window — the specific call the citation names (its smart_symbols
    argument) has to have actually existed somewhere nearby, not merely the
    function name in a call for an unrelated panel.
    """
    src = tmp_path / "src" / "pkg"
    src.mkdir(parents=True)
    lines = ["# padding\n"] * 20
    lines[4] = 'set_panel_visible("plant_details", True)\n'
    (src / "mod.py").write_text("".join(lines), encoding="utf-8")
    _write_corpus_file(
        tmp_path, 'See `pkg/mod.py:5` `set_panel_visible("smart_symbols", False)`.\n'
    )

    errors = check_file_line_refs(tmp_path, find_corpus_files(tmp_path))

    assert any("smart_symbols" in e for e in errors)


def test_file_line_citation_literal_must_be_NEAR_the_symbol_not_just_in_window(
    tmp_path: Path,
) -> None:
    """Stronger regression than the above: the literal genuinely exists
    somewhere in the 300-line window (so a naive "literal found anywhere in
    the window" check would wrongly pass) but nowhere near any occurrence of
    the symbol — only a call tied to a DIFFERENT literal is nearby. Proximity
    to the specific call, not mere co-membership in the window, is what must
    be required.
    """
    src = tmp_path / "src" / "pkg"
    src.mkdir(parents=True)
    lines = ["# padding\n"] * 400
    lines[4] = 'set_panel_visible("plant_details", True)\n'
    lines[199] = "# note: smart_symbols used to live here\n"
    (src / "mod.py").write_text("".join(lines), encoding="utf-8")
    _write_corpus_file(
        tmp_path, 'See `pkg/mod.py:5` `set_panel_visible("smart_symbols", False)`.\n'
    )

    errors = check_file_line_refs(tmp_path, find_corpus_files(tmp_path))

    assert any("smart_symbols" in e for e in errors)


def test_file_line_citation_extracts_call_name_not_receiver(tmp_path: Path) -> None:
    """Regression: symbol extraction used to take the leading identifier of
    the cited snippet, so `self._x.set_panel_visible(...)` checked for
    "self" — trivially present in every Python file — instead of the call
    actually being cited. No string literal in the snippet here, so the
    literal-proximity check (a separate safety net) can't mask the bug:
    this fails or passes purely on which identifier got extracted.
    """
    src = tmp_path / "src" / "pkg"
    src.mkdir(parents=True)
    lines = ["    self.value = 1\n"] * 20  # "self" on every line; no such method
    (src / "mod.py").write_text("".join(lines), encoding="utf-8")
    _write_corpus_file(
        tmp_path,
        "See `pkg/mod.py:5` `self._sidebar_controller.set_panel_visible(mode)`.\n",
    )

    errors = check_file_line_refs(tmp_path, find_corpus_files(tmp_path))

    assert any("set_panel_visible" in e for e in errors)


def test_file_line_citation_with_drifted_line_but_surviving_symbol_passes(
    tmp_path: Path,
) -> None:
    src = tmp_path / "src" / "pkg"
    src.mkdir(parents=True)
    lines = ["# padding\n"] * 120
    lines[109] = "def still_here():\n"
    (src / "mod.py").write_text("".join(lines), encoding="utf-8")
    # Cited line (100) is 10 lines from the symbol's real line (110) — real
    # drift (e.g. a docstring added just above it), but inside the small
    # tolerance window, unlike the #336 case this gate actually caught
    # (76 and ~1300 lines — see the §11.4 entry on why the window is small).
    _write_corpus_file(tmp_path, "See `pkg/mod.py:100` `still_here()`.\n")

    errors = check_file_line_refs(tmp_path, find_corpus_files(tmp_path))

    assert errors == []


def test_file_line_citation_whose_symbol_is_gone_fails(tmp_path: Path) -> None:
    src = tmp_path / "src" / "pkg"
    src.mkdir(parents=True)
    (src / "mod.py").write_text("x = 1\n" * 500, encoding="utf-8")
    _write_corpus_file(tmp_path, "See `pkg/mod.py:10` `removed_function()`.\n")

    errors = check_file_line_refs(tmp_path, find_corpus_files(tmp_path))

    assert any("removed_function" in e for e in errors)


def test_file_line_citation_past_end_of_file_fails(tmp_path: Path) -> None:
    src = tmp_path / "src" / "pkg"
    src.mkdir(parents=True)
    (src / "mod.py").write_text("x = 1\n", encoding="utf-8")
    _write_corpus_file(tmp_path, "See `pkg/mod.py:9999` `x` for the fix.\n")

    errors = check_file_line_refs(tmp_path, find_corpus_files(tmp_path))

    assert any("out of range" in e for e in errors)


def _registry(tmp_path: Path, entries: dict) -> None:
    import json

    data_dir = tmp_path / "tests" / "data"
    data_dir.mkdir(parents=True)
    (data_dir / "issue_registry.json").write_text(
        json.dumps(entries), encoding="utf-8"
    )


def test_detects_unknown_issue_number(tmp_path: Path) -> None:
    _registry(tmp_path, {})
    _write_corpus_file(tmp_path, "Fixed in #99999.\n")

    from scripts.check_skill_citations import load_issue_registry

    errors = check_issue_refs(
        tmp_path, find_corpus_files(tmp_path), load_issue_registry(tmp_path)
    )

    assert any("does not match any known issue or PR" in e for e in errors)


def test_detects_pr_referenced_as_issue(tmp_path: Path) -> None:
    _registry(
        tmp_path,
        {"42": {"title": "Some PR", "state": "MERGED", "is_pr": True}},
    )
    _write_corpus_file(tmp_path, "See issue #42 for context.\n")

    from scripts.check_skill_citations import load_issue_registry

    errors = check_issue_refs(
        tmp_path, find_corpus_files(tmp_path), load_issue_registry(tmp_path)
    )

    assert any("is labeled an issue but #42 is a PR" in e for e in errors)


def test_detects_issue_referenced_as_pr(tmp_path: Path) -> None:
    _registry(
        tmp_path,
        {"42": {"title": "Some issue", "state": "OPEN", "is_pr": False}},
    )
    _write_corpus_file(tmp_path, "See PR #42 for context.\n")

    from scripts.check_skill_citations import load_issue_registry

    errors = check_issue_refs(
        tmp_path, find_corpus_files(tmp_path), load_issue_registry(tmp_path)
    )

    assert any("is labeled a PR but #42 is an issue" in e for e in errors)


def test_bare_issue_reference_does_not_require_open_state(tmp_path: Path) -> None:
    """A bare '#NNN' with no 'issue'/'PR' keyword only needs to exist — most
    citations in this corpus are historical references to long-closed bugs.
    """

    _registry(
        tmp_path,
        {"42": {"title": "Old closed bug", "state": "CLOSED", "is_pr": False}},
    )
    _write_corpus_file(tmp_path, "This was the exact #42 bug.\n")

    from scripts.check_skill_citations import load_issue_registry

    errors = check_issue_refs(
        tmp_path, find_corpus_files(tmp_path), load_issue_registry(tmp_path)
    )

    assert errors == []


def test_symbol_span_must_stay_on_the_same_line_as_the_citation(
    tmp_path: Path,
) -> None:
    """Regression: the optional-symbol connector used to be `\\s*`, which
    crosses newlines — so a citation at the end of one line could bind an
    unrelated code span starting the next line as its "symbol", and that
    span would never be checked as its own citation. The connector must be
    same-line only, so a wrapped citation is correctly seen as having no
    symbol (and rejected) rather than silently borrowing one.
    """
    src = tmp_path / "src" / "pkg"
    src.mkdir(parents=True)
    (src / "mod.py").write_text("x = 1\n" * 20, encoding="utf-8")
    _write_corpus_file(
        tmp_path,
        "See `pkg/mod.py:5`\n`some_other_function()` on the next line.\n",
    )

    errors = check_file_line_refs(tmp_path, find_corpus_files(tmp_path))

    assert any("no trailing" in e and "symbol" in e for e in errors)


def test_multiline_citation_requires_symbol_near_every_cited_line(
    tmp_path: Path,
) -> None:
    """Regression: a multi-line citation (`foo.py:10/20`) names two separate
    claims, not one claim with a spare — the symbol must resolve near BOTH
    cited lines, or a rotted second line hides behind a sound first one.
    """
    src = tmp_path / "src" / "pkg"
    src.mkdir(parents=True)
    lines = ["# padding\n"] * 40
    lines[4] = "def shared_helper():\n"  # line 5: real
    # line 35 (cited as the second occurrence) is well outside line 5's
    # window, and has no such symbol nearby either.
    (src / "mod.py").write_text("".join(lines), encoding="utf-8")
    _write_corpus_file(tmp_path, "See `pkg/mod.py:5/35` `shared_helper`.\n")

    errors = check_file_line_refs(tmp_path, find_corpus_files(tmp_path))

    assert any("shared_helper" in e for e in errors)


def test_seventy_six_line_drift_with_correct_symbol_is_rejected(
    tmp_path: Path,
) -> None:
    """Directly pins the window-size choice against the exact bug shape that
    motivated it (#336 round 3/4): a citation carries the *right* symbol,
    but the cited line has drifted 76 lines from where that symbol actually
    lives. This must fail — a wider window (the first version of this gate
    shipped with 300) would let it through, which is precisely how
    core/object_types.py:595/608/622 sat wrong, undetected, even with a
    symbol attached. Reject on purpose; a passing case here would mean the
    window regressed back to "generous" instead of "small enough to catch
    real drift" — see the §11.4 entry this fixture is modeled on.
    """
    src = tmp_path / "src" / "pkg"
    src.mkdir(parents=True)
    lines = ["# padding\n"] * 800
    lines[670] = "def is_bed_type():\n"  # real line: 671
    (src / "mod.py").write_text("".join(lines), encoding="utf-8")
    _write_corpus_file(tmp_path, "See `pkg/mod.py:595` `is_bed_type`.\n")

    errors = check_file_line_refs(tmp_path, find_corpus_files(tmp_path))

    assert any("is_bed_type" in e for e in errors)
