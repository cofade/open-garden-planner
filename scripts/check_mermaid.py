"""Validate fenced Mermaid diagrams under ``docs/`` (#1113).

Pure-Python static syntax checker (no Node dependency) that catches the
Mermaid 11 parse errors observed in ``docs/06-runtime-view/README.md`` and
across ``docs/``:

1. Unsupported or missing diagram header on the first non-comment line.
2. Unescaped semicolons (``;``) in ``sequenceDiagram`` statements (Mermaid
   reads ``;`` as a statement separator; use ``,`` or ``#59;`` instead).
3. Unbalanced block keywords (``alt``/``opt``/``loop``/``par``/``rect``/
   ``critical``/``break``/``box`` vs ``end``) or ``subgraph`` vs ``end``.
4. Unquoted flowchart/graph node labels containing parser-significant
   characters (``(``, ``)``, ``[``, ``]``, ``{``, ``}``, ``;``).
5. Unclosed ````mermaid`` code fences.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

_VALID_HEADER = re.compile(
    r"^(?:(?:flowchart|graph)\s+(?:TD|TB|BT|RL|LR)"
    r"|sequenceDiagram|stateDiagram(?:-v2)?|classDiagram|erDiagram|xychart-beta)$"
)

_SEQ_BLOCK_OPEN = re.compile(
    r"^(alt|opt|loop|par|rect|critical|break|box)(?:\s|$)"
)
_SEQ_BLOCK_MID = re.compile(r"^(else|and|option)(?:\s|$)")
_SEQ_RESERVED_IDS = frozenset({
    "link", "links", "properties", "details", "end", "else", "and", "option",
    "alt", "opt", "loop", "par", "rect", "critical", "break", "box", "note",
    "participant", "actor", "activate", "deactivate", "autonumber",
})
_SEQ_PARTICIPANT_DECL = re.compile(
    r"^(?:create\s+)?(?:participant|actor)\s+([^\s:]+)", re.IGNORECASE
)
_SEQ_KEYWORD_STMT = re.compile(
    r"^(?:participant\s+\S|actor\s+\S|create\s+(?:participant|actor)\s+\S"
    r"|destroy\s+\S|activate\s+\S|deactivate\s+\S|autonumber\b"
    r"|title(?:\s*:|\s+\S)|accTitle\s*:|accDescr\s*:|accDescr\s*\{"
    r"|link\s+\S|links\s+\S|properties\s+\S|details\s+\S)",
    re.IGNORECASE,
)
_SEQ_NOTE_STMT = re.compile(r"^Note\s+(?:right of|left of|over)\s+.+?:", re.IGNORECASE)
_SEQ_MSG_STMT = re.compile(
    r"^([^:\s][^:]*?)\s*(?:<<-->>|<<->>|-->>|->>|-->|->|--x|-x|--\)|-\))[+-]?\s*([^:\s][^:]*?)\s*:"
)
_HTML_ENTITY = re.compile(r"&[A-Za-z]+;|#\d+;|#x[0-9A-Fa-f]+;")
# Flowchart node shapes with unquoted labels (first char inside delimiter is not '"')
_UNQUOTED_STADIUM = re.compile(r"\b[A-Za-z_][\w-]*\(\[([^\"\]][^\]]*)\]\)")
_UNQUOTED_RECT = re.compile(r"\b[A-Za-z_][\w-]*\[([^\"\]\(\[/\\][^\]]*)\]")
_UNQUOTED_DIAMOND = re.compile(r"\b[A-Za-z_][\w-]*\{([^\"\{\}][^\}]*)\}")
_SPECIAL_FLOWCHART_CHARS = frozenset("();[]{}")


@dataclass(frozen=True)
class MermaidError:
    path: Path
    line: int
    message: str


def extract_blocks(path: Path) -> tuple[list[tuple[int, list[tuple[int, str]]]], list[MermaidError]]:
    """Return ``(blocks, fence_errors)`` for all ```mermaid blocks in ``path``."""
    lines = path.read_text(encoding="utf-8").splitlines()
    blocks: list[tuple[int, list[tuple[int, str]]]] = []
    errors: list[MermaidError] = []
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        if stripped == "```mermaid" or stripped.startswith("```mermaid "):
            start_line = i + 1
            i += 1
            body: list[tuple[int, str]] = []
            closed = False
            while i < len(lines):
                if lines[i].strip().startswith("```"):
                    closed = True
                    break
                body.append((i + 1, lines[i]))
                i += 1
            if not closed:
                errors.append(MermaidError(path, start_line, "unclosed ```mermaid fence"))
            else:
                blocks.append((start_line, body))
        i += 1
    return blocks, errors


_SEQ_BLOCK_MID_OWNER = {
    "else": "alt",
    "and": "par",
    "option": "critical",
}
_SEQ_ACC_DESCR_OPEN = re.compile(r"^accDescr\s*\{", re.IGNORECASE)


def check_block(path: Path, start_line: int, body: list[tuple[int, str]]) -> list[MermaidError]:
    """Validate one Mermaid diagram block."""
    errors: list[MermaidError] = []
    non_empty = [
        (ln, line.strip())
        for ln, line in body
        if line.strip() and not line.strip().startswith("%%")
    ]
    if not non_empty:
        return [MermaidError(path, start_line, "empty mermaid block")]

    header_line, header = non_empty[0]
    if not _VALID_HEADER.match(header):
        return [MermaidError(path, header_line, f"unsupported mermaid diagram header: {header!r}")]

    is_sequence = header == "sequenceDiagram"
    is_flowchart = re.match(r"^(?:flowchart|graph)\s+", header) is not None

    block_stack: list[str] = []
    in_acc_descr = False
    for ln, stripped in non_empty[1:]:
        if is_sequence:
            if in_acc_descr:
                if "}" in stripped:
                    in_acc_descr = False
                continue
            if _SEQ_ACC_DESCR_OPEN.match(stripped):
                if "}" not in stripped:
                    in_acc_descr = True
                continue
            cleaned = _HTML_ENTITY.sub("", stripped)
            if ";" in cleaned:
                errors.append(
                    MermaidError(
                        path,
                        ln,
                        "unescaped ';' in sequenceDiagram (Mermaid treats ';' as a statement separator; use ',' or '#59;')",
                    )
                )
            open_match = _SEQ_BLOCK_OPEN.match(stripped)
            mid_match = _SEQ_BLOCK_MID.match(stripped)
            if open_match:
                block_stack.append(open_match.group(1))
            elif mid_match:
                kw = mid_match.group(1)
                expected_owner = _SEQ_BLOCK_MID_OWNER[kw]
                if not block_stack:
                    errors.append(
                        MermaidError(path, ln, f"unexpected {kw!r} outside {expected_owner!r} block")
                    )
                elif block_stack[-1] != expected_owner:
                    errors.append(
                        MermaidError(
                            path,
                            ln,
                            f"unexpected {kw!r} inside {block_stack[-1]!r} block (only valid in {expected_owner!r})",
                        )
                    )
            elif stripped == "end":
                if not block_stack:
                    errors.append(MermaidError(path, ln, "unexpected 'end' without matching block"))
                else:
                    block_stack.pop()
            elif stripped.startswith("Note ") and ":" not in stripped:
                errors.append(MermaidError(path, ln, "Note statement missing ':'"))
            else:
                msg_match = _SEQ_MSG_STMT.match(stripped)
                part_match = _SEQ_PARTICIPANT_DECL.match(stripped)
                if part_match and part_match.group(1).lower() in _SEQ_RESERVED_IDS:
                    errors.append(
                        MermaidError(
                            path,
                            ln,
                            f"reserved Mermaid keyword {part_match.group(1)!r} cannot be used as a participant ID",
                        )
                    )
                elif msg_match:
                    for endpoint in (msg_match.group(1).strip(), msg_match.group(2).strip()):
                        if endpoint.lower() in _SEQ_RESERVED_IDS:
                            errors.append(
                                MermaidError(
                                    path,
                                    ln,
                                    f"reserved Mermaid keyword {endpoint!r} cannot be used as a sequence participant ID",
                                )
                            )
                elif not (
                    _SEQ_KEYWORD_STMT.match(stripped)
                    or _SEQ_NOTE_STMT.match(stripped)
                ):
                    errors.append(
                        MermaidError(path, ln, f"unrecognized sequenceDiagram statement: {stripped!r}")
                    )
        elif is_flowchart:
            if stripped.startswith("subgraph ") or stripped == "subgraph":
                block_stack.append("subgraph")
            elif stripped == "end":
                if not block_stack:
                    errors.append(MermaidError(path, ln, "unexpected 'end' without matching subgraph"))
                else:
                    block_stack.pop()
            # Check for unterminated/unmatched quotes or bracket/brace delimiters.
            delim_err = _check_flowchart_delimiters(stripped)
            if delim_err is not None:
                errors.append(MermaidError(path, ln, delim_err))
            # Check each ';'-separated statement for dangling edge arrows.
            for stmt in _split_flowchart_statements(stripped):
                edge_err = _check_flowchart_edges(stmt)
                if edge_err is not None:
                    errors.append(MermaidError(path, ln, edge_err))
            # Check unquoted node labels containing parser-significant characters
            for pattern, kind in (
                (_UNQUOTED_STADIUM, "stadium ([...])"),
                (_UNQUOTED_RECT, "rectangle [...]"),
                (_UNQUOTED_DIAMOND, "diamond {...}"),
            ):
                for match in pattern.finditer(stripped):
                    label = _HTML_ENTITY.sub("", match.group(1))
                    bad = sorted({ch for ch in label if ch in _SPECIAL_FLOWCHART_CHARS})
                    if bad:
                        errors.append(
                            MermaidError(
                                path,
                                ln,
                                f"unquoted {kind} label contains {''.join(bad)!r}; wrap label in double quotes",
                            )
                        )

    if in_acc_descr:
        errors.append(MermaidError(path, start_line, "unclosed accDescr block missing '}'"))
    if block_stack:
        errors.append(
            MermaidError(path, start_line, f"{len(block_stack)} unclosed block(s) missing 'end'")
        )

    return errors


_DANGLING_EDGE_END = re.compile(
    r"(?:<-->|o--o|x--x|-\.->|-\.-|==>|===|-->|--[ox]|---)\s*(?:\|[^|]*\|)?\s*$"
)
_DANGLING_EDGE_START = re.compile(
    r"^(?:<-->|o--o|x--x|-\.->|-\.-|==>|===|-->|--[ox]|---)(?:\s|$|\|)"
)


def _check_flowchart_delimiters(line: str) -> str | None:
    """Return an error message when quotes or node brackets/braces are unbalanced."""
    in_quote = False
    stack: list[str] = []
    pairs = {"[": "]", "{": "}", "(": ")"}
    closers = {"]": "[", "}": "{", ")": "("}
    for ch in line:
        if ch == '"':
            in_quote = not in_quote
            continue
        if in_quote:
            continue
        if ch in pairs:
            stack.append(ch)
        elif ch in closers:
            if not stack or stack[-1] != closers[ch]:
                return f"unmatched closing delimiter {ch!r} in flowchart statement"
            stack.pop()
    if in_quote:
        return "unterminated double-quoted label"
    if stack:
        return f"unterminated delimiter {stack[-1]!r} in flowchart statement"
    return None


def _split_flowchart_statements(line: str) -> list[str]:
    """Split a flowchart line on ';' outside double quotes."""
    parts: list[str] = []
    buf: list[str] = []
    in_quote = False
    for ch in line:
        if ch == '"':
            in_quote = not in_quote
            buf.append(ch)
        elif ch == ";" and not in_quote:
            part = "".join(buf).strip()
            if part:
                parts.append(part)
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _check_flowchart_edges(line: str) -> str | None:
    """Return an error message when a flowchart edge is missing its source or target."""
    if _DANGLING_EDGE_START.match(line):
        return "flowchart edge is missing a source node"
    if _DANGLING_EDGE_END.search(line):
        return "flowchart edge is missing a target node"
    return None


def check_docs(docs_root: Path) -> list[MermaidError]:
    """Validate all Mermaid blocks under ``docs_root``."""
    errors: list[MermaidError] = []
    for md in sorted(docs_root.rglob("*.md")):
        blocks, fence_errors = extract_blocks(md)
        errors.extend(fence_errors)
        for start_line, body in blocks:
            errors.extend(check_block(md, start_line, body))
    return errors


def main(argv: list[str] | None = None) -> int:
    docs_root = Path(argv[0]) if argv else ROOT / "docs"
    errors = check_docs(docs_root)
    if errors:
        for err in errors:
            rel = err.path.relative_to(ROOT).as_posix() if err.path.is_relative_to(ROOT) else str(err.path)
            print(f"{rel}:{err.line}: {err.message}", file=sys.stderr)
        print(f"Found {len(errors)} Mermaid diagram error(s).", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
