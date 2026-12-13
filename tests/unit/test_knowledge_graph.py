"""Pins the knowledge-graph gate (#1034, ADR-090) into the test battery.

The real corpus must be clean (the same guard CI runs), and a synthetic tree pins each
failure mode the gate is supposed to catch: a dangling reference, a missing or
unresolvable ``Pinned by`` test, a dead or reasonless allow-list entry, and the
generated FR index's *next free* numbers, which are not references.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from scripts.knowledge_graph import (
    ALLOW_LIST,
    ROOT,
    build,
    check,
    load_allow_list,
    write_pages,
)

pytestmark = pytest.mark.guard


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _tree(tmp_path: Path) -> Path:
    _write(
        tmp_path / "docs/09-architecture-decisions/ADR-001-an-example.md",
        "# ADR-001: An example\n",
    )
    _write(
        tmp_path / "docs/09-architecture-decisions/ADR-002-another.md",
        "# ADR-002: Another\n",
    )
    _write(
        tmp_path / "docs/functional-requirements/plants.md",
        "---\ntitle: Plants\nprefixes: [FR-PLANT]\n---\n\n"
        "- **FR-PLANT-01**: A first requirement.\n",
    )
    _write(
        tmp_path / "docs/functional-requirements/README.md",
        "| Prefix | File | Count | Next |\n|---|---|---|---|\n"
        "| FR-PLANT | plants.md | 1 | FR-PLANT-02 |\n",
    )
    _write(
        tmp_path / "docs/11-risks-and-technical-debt/pitfalls/01-canvas.md",
        "### PF-CAN-01\n\n- **Pinned by:** `tests/unit/test_example.py::test_it`\n\n"
        "### PF-CAN-02\n\n- **Pinned by:** `tests/unit/test_missing.py`\n\n"
        "### PF-CAN-03\n\nNo pin line at all.\n",
    )
    _write(tmp_path / "tests/unit/test_example.py", "def test_it() -> None:\n    pass\n")
    _write(tmp_path / "docs/guide.md", "See ADR-001, FR-PLANT-01 and PF-CAN-01.\n")
    _write(tmp_path / "CLAUDE.md", "Handoff.\n")
    _write(tmp_path / "AGENTS.md", "Handoff.\n")
    return tmp_path


def _allow(tmp_path: Path, entries: list[dict[str, str]]) -> None:
    _write(tmp_path / ALLOW_LIST, json.dumps(entries))


def test_definitions_mentions_and_the_generated_index(tmp_path: Path) -> None:
    graph = build(_tree(tmp_path))
    definitions = graph.definitions()
    assert "ADR-001" in definitions
    assert "FR-PLANT-01" in definitions
    assert "PF-CAN-01" in definitions
    # The generated index's "next free" number is metadata, not a dangling reference.
    assert "FR-PLANT-02" not in {site.id for site in graph.dangling()}
    assert graph.dangling() == []


def test_a_mention_without_a_definition_is_dangling(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    _write(root / "docs/guide.md", "See ADR-001 and ADR-777.\n")
    errors = check(root, anti_vacuity=False)
    assert any("ADR-777 is mentioned but never defined" in error for error in errors)


def test_an_allow_listed_fake_id_passes_and_a_dead_entry_fails(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    _write(root / "docs/guide.md", "See ADR-001 and ADR-777.\n")
    _allow(root, [{"id": "ADR-777", "reason": "A planted fake used by the test."}])
    errors = check(root, anti_vacuity=False)
    assert not any("ADR-777" in error for error in errors)
    # Every other finding is a real one in this tree: PF-CAN-02's pin does not exist
    # and PF-CAN-03 has no pin line. The dead-entry rule is what this test pins.
    errors = [error for error in errors if "does not resolve" not in error
              and "no 'Pinned by:' line" not in error]
    assert errors == []

    _write(root / "docs/guide.md", "See ADR-001.\n")
    errors = check(root, anti_vacuity=False)
    assert any("ADR-777 is allow-listed but does not dangle" in error for error in errors)


def test_an_allow_list_entry_needs_a_reason(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    _allow(root, [{"id": "ADR-777", "reason": "   "}])
    errors = check(root, anti_vacuity=False)
    assert any("ADR-777 has no reason" in error for error in errors)


def test_a_pin_must_resolve_to_a_file_and_a_definition(tmp_path: Path) -> None:
    errors = check(_tree(tmp_path), anti_vacuity=False)
    assert any("PF-CAN-02 pins" in error and "does not exist" in error for error in errors)
    assert any("PF-CAN-03 has no 'Pinned by:' line" in error for error in errors)


def test_a_pin_naming_a_missing_test_function_fails(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    _write(
        root / "docs/11-risks-and-technical-debt/pitfalls/01-canvas.md",
        "### PF-CAN-01\n\n- **Pinned by:** "
        "`tests/unit/test_example.py::test_that_does_not_exist`\n",
    )
    errors = check(root, anti_vacuity=False)
    assert any("defines no test_that_does_not_exist" in error for error in errors)


def test_a_pitfall_can_say_none_with_a_reason(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    _write(
        root / "docs/11-risks-and-technical-debt/pitfalls/01-canvas.md",
        "### PF-CAN-01\n\n- **Pinned by:** none - the body names no test for this rule.\n",
    )
    assert check(root, anti_vacuity=False) == []


@pytest.mark.guard
def test_real_corpus_has_no_dangling_reference() -> None:
    assert check(ROOT) == []


@pytest.mark.guard
def test_allow_list_has_no_reasonless_entry() -> None:
    allowed, errors = load_allow_list(ROOT)
    assert errors == []
    assert all(reason.strip() for reason in allowed.values())


def test_orphans_need_a_mention_outside_the_defining_file(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    graph = build(root)
    # ADR-002 is defined but only in its own file; ADR-001 is named in docs/guide.md.
    assert "ADR-002" in graph.orphans()
    assert "ADR-001" not in graph.orphans()
    _write(root / "docs/other.md", "See ADR-002.\n")
    assert "ADR-002" not in build(root).orphans()


def test_outgoing_lists_what_the_defining_file_mentions(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    _write(
        root / "docs/09-architecture-decisions/ADR-001-an-example.md",
        "# ADR-001: An example\n\nSee ADR-002.\n",
    )
    graph = build(root)
    assert graph.outgoing("ADR-001").get("ADR-002") == 1


def test_a_none_pin_without_a_reason_fails(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    _write(
        root / "docs/11-risks-and-technical-debt/pitfalls/01-canvas.md",
        "### PF-CAN-01\n\n- **Pinned by:** none\n",
    )
    errors = check(root, anti_vacuity=False)
    assert any("no reason" in error for error in errors)


def test_a_pin_without_a_backticked_test_fails(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    _write(
        root / "docs/11-risks-and-technical-debt/pitfalls/01-canvas.md",
        "### PF-CAN-01\n\n- **Pinned by:** tests/unit/test_example.py\n",
    )
    errors = check(root, anti_vacuity=False)
    assert any("no backticked" in error for error in errors)


def test_build_writes_one_obsidian_page_per_definition(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    pages = write_pages(build(root), root, tmp_path / "pages")
    names = {page.name for page in pages.glob("*.md")}
    assert {"ADR-001.md", "FR-PLANT-01.md", "PF-CAN-01.md"} <= names
    assert "## Defined in" in (pages / "ADR-001.md").read_text(encoding="utf-8")

def test_module_and_test_nodes_are_not_orphans_or_pages(tmp_path: Path) -> None:
    """Synthetic module:/test: nodes serve `chain`; they are not documentation IDs."""
    root = _tree(tmp_path)
    _write(root / "src/open_garden_planner/core/example.py", "VALUE = 1\n")
    _write(root / "tests/unit/test_extra.py", "def test_extra() -> None:\n    pass\n")
    graph = build(root)
    assert all(not key.startswith(("module:", "test:")) for key in graph.orphans())
    pages = write_pages(graph, root, tmp_path / "pages")
    names = {page.name for page in pages.glob("*.md")}
    assert not any(name.startswith(("module_", "test_")) for name in names)

def test_pages_outside_the_repository_still_link(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    outside = tmp_path / "outside-pages"
    write_pages(build(root), root, outside)
    page = (outside / "ADR-001.md").read_text(encoding="utf-8")
    assert "../" in page and "docs/09-architecture-decisions/ADR-001" in page
