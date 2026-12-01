"""Guard: every fenced Mermaid diagram under ``docs/`` parses cleanly (#1113)."""

from __future__ import annotations

from pathlib import Path

import pytest
from scripts import check_mermaid

pytestmark = pytest.mark.guard

ROOT = Path(__file__).resolve().parents[2]


def test_all_docs_mermaid_diagrams_are_valid() -> None:
    """Every ```mermaid block under docs/ passes scripts/check_mermaid.py."""
    errors = check_mermaid.check_docs(ROOT / "docs")
    assert not errors, "\n".join(
        f"{err.path.relative_to(ROOT).as_posix()}:{err.line}: {err.message}"
        for err in errors
    )


def test_check_mermaid_catches_semicolon_in_sequence_diagram(tmp_path: Path) -> None:
    md = tmp_path / "bad.md"
    md.write_text(
        "```mermaid\nsequenceDiagram\n    A->>B: first; second\n```\n",
        encoding="utf-8",
    )
    errors = check_mermaid.check_docs(tmp_path)
    assert len(errors) == 1
    assert "unescaped ';'" in errors[0].message


def test_check_mermaid_allows_html_entity_semicolon(tmp_path: Path) -> None:
    md = tmp_path / "ok.md"
    md.write_text(
        "```mermaid\nsequenceDiagram\n    A->>B: first#59; second &gt; third\n```\n",
        encoding="utf-8",
    )
    assert check_mermaid.check_docs(tmp_path) == []


def test_check_mermaid_catches_unquoted_flowchart_parens(tmp_path: Path) -> None:
    md = tmp_path / "bad_flow.md"
    md.write_text(
        "```mermaid\nflowchart TD\n    A([View (Split)])\n```\n",
        encoding="utf-8",
    )
    errors = check_mermaid.check_docs(tmp_path)
    assert len(errors) == 1
    assert "unquoted" in errors[0].message


def test_check_mermaid_catches_unclosed_block_and_fence(tmp_path: Path) -> None:
    md = tmp_path / "unbalanced.md"
    md.write_text(
        "```mermaid\nsequenceDiagram\n    alt ok\n        A->>B: hi\n```\n",
        encoding="utf-8",
    )
    errors = check_mermaid.check_docs(tmp_path)
    assert any("unclosed block" in err.message for err in errors)

    unclosed = tmp_path / "unclosed.md"
    unclosed.write_text("```mermaid\nflowchart TD\n    A --> B\n", encoding="utf-8")
    errors2 = check_mermaid.check_docs(tmp_path)
    assert any("unclosed ```mermaid fence" in err.message for err in errors2)


def test_check_mermaid_catches_header_typo_and_unterminated_label(tmp_path: Path) -> None:
    typo = tmp_path / "typo.md"
    typo.write_text("```mermaid\nsequenceDiagramTypo\n    A->>B: hi\n```\n", encoding="utf-8")
    errors = check_mermaid.check_docs(tmp_path)
    assert any("unsupported mermaid diagram header" in err.message for err in errors)

    unterm = tmp_path / "unterm.md"
    unterm.write_text("```mermaid\nflowchart TD\n    A[Render\n```\n", encoding="utf-8")
    errors2 = check_mermaid.check_docs(tmp_path)
    assert any("unterminated delimiter" in err.message for err in errors2)


def test_check_mermaid_catches_unmatched_closer_dangling_edge_and_tab_header(tmp_path: Path) -> None:
    closer = tmp_path / "closer.md"
    closer.write_text("```mermaid\nflowchart TD\n    A[alpha]] --> B\n```\n", encoding="utf-8")
    assert any("unmatched closing delimiter" in err.message for err in check_mermaid.check_docs(tmp_path))

    closer.unlink()
    dangling = tmp_path / "dangling.md"
    dangling.write_text("```mermaid\nflowchart TD\n    A -->\n```\n", encoding="utf-8")
    assert any("missing a target node" in err.message for err in check_mermaid.check_docs(tmp_path))

    dangling.unlink()
    dangling_semi = tmp_path / "dangling_semi.md"
    dangling_semi.write_text("```mermaid\nflowchart TD\n    A -->;\n```\n", encoding="utf-8")
    assert any("missing a target node" in err.message for err in check_mermaid.check_docs(tmp_path))

    dangling_semi.unlink()
    nonsense = tmp_path / "nonsense.md"
    nonsense.write_text("```mermaid\nsequenceDiagram\n    nonsense\n```\n", encoding="utf-8")
    assert any("unrecognized sequenceDiagram statement" in err.message for err in check_mermaid.check_docs(tmp_path))

    nonsense.unlink()
    bad_mid = tmp_path / "bad_mid.md"
    bad_mid.write_text(
        "```mermaid\nsequenceDiagram\n    alt ok\n        A->>B: hi\n    and wrong\n        B->>A: bye\n    end\n```\n",
        encoding="utf-8",
    )
    assert any("unexpected 'and' inside 'alt'" in err.message for err in check_mermaid.check_docs(tmp_path))

    bad_mid.unlink()
    acc_ok = tmp_path / "acc_ok.md"
    acc_ok.write_text(
        "```mermaid\nsequenceDiagram\n    accDescr {\n        Multi-line description\n        across two lines\n    }\n    A->>B: hi\n```\n",
        encoding="utf-8",
    )
    assert check_mermaid.check_docs(tmp_path) == []

    acc_ok.unlink()
    reserved = tmp_path / "reserved.md"
    reserved.write_text(
        "```mermaid\nsequenceDiagram\n    participant Links as BedMembershipChange\n    Command->>Links: reconcile\n```\n",
        encoding="utf-8",
    )
    reserved_errs = check_mermaid.check_docs(tmp_path)
    assert len(reserved_errs) == 2
    assert all("reserved Mermaid keyword" in err.message for err in reserved_errs)

    reserved.unlink()
    else_colon = tmp_path / "else_colon.md"
    else_colon.write_text(
        "```mermaid\nsequenceDiagram\n    alt ok\n        A->>B: hi\n    else:\n        B->>A: bye\n    end\n```\n",
        encoding="utf-8",
    )
    assert any("unrecognized sequenceDiagram statement" in err.message for err in check_mermaid.check_docs(tmp_path))

    else_colon.unlink()
    tabbed = tmp_path / "tabbed.md"
    tabbed.write_text("```mermaid\nflowchart\tTD\n    A[Render\n```\n", encoding="utf-8")
    assert any("unterminated delimiter" in err.message for err in check_mermaid.check_docs(tmp_path))
