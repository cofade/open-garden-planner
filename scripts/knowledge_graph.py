"""Build and check the repository's typed reference graph (#1034, ADR-090).

The project's knowledge is a densely cross-referenced Markdown corpus, but the real
structure ("see ADR-069 addendum 3, PF-CAN-70, #1014") is carried by plain-text IDs and
issue numbers, which neither a link checker nor a file-level graph viewer can see.

This module is **stdlib only** and builds the graph on demand. Nothing generated is
committed: the index lands in ``.cache/knowledge-graph/index.json`` (git-ignored), and
CI builds its own copy for the gate.

What it reads:

* ``docs/**/*.md``, ``.claude/skills/**/*.md`` (the ``.agents/skills/`` mirror is skipped:
  ``scripts/check_agent_context.py`` already pins parity), ``CLAUDE.md``/``AGENTS.md``;
* ``src/**/*.py`` and ``tests/**/*.py`` for ID mentions in comments and docstrings.

Nodes are ADRs, pitfalls (``PF-*``), functional requirements (``FR-*``), user stories
(``US-*``), issue/PR numbers (``#nnn``), docs files, skill files, source modules and test
files. Edges are *defines* (where an ID is declared), *mentions* (a plain-text ID in a
file), *pins* (a pitfall's ``Pinned by:`` test) and *links* (a Markdown link to a
tracked file).

The gate (``--check``, run by CI's "Agent context parity" job) fails on:

* an ADR, pitfall or FR ID that is mentioned but never defined;
* a pitfall with no ``Pinned by:`` line, or one whose pinned test does not resolve;
* an allow-list entry that is dead, or has no reason;
* a vacuous scan (too few files or definitions).

Deliberate fake IDs live in ``quality/knowledge-graph-allow.json`` with one reason each,
never in a pattern that would hide a real dangling reference.

Usage::

    python scripts/knowledge_graph.py refs ADR-069
    python scripts/knowledge_graph.py chain PF-CAN-70
    python scripts/knowledge_graph.py dangling
    python scripts/knowledge_graph.py orphans
    python scripts/knowledge_graph.py build --json .cache/knowledge-graph/index.json
    # ... and one Obsidian-readable page per ID under .cache/knowledge-graph/pages/
    python scripts/knowledge_graph.py --check
    python scripts/knowledge_graph.py --check --refresh-issues

``--refresh-issues`` asks ``gh`` for issue/PR **titles and states only** (never bodies or
comments) and caches them under ``.cache/knowledge-graph/issues.json``. A build without
network access works and leaves titles empty.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: Where the generated index and the issue-title cache live, relative to the root.
CACHE_DIR = Path(".cache/knowledge-graph")
INDEX_PATH = CACHE_DIR / "index.json"
ISSUES_PATH = CACHE_DIR / "issues.json"
#: The committed allow-list of deliberate fake IDs, relative to the root.
ALLOW_LIST = Path("quality/knowledge-graph-allow.json")

#: The ID families the gate checks.
GATED_KINDS = ("adr", "pitfall", "fr")

#: The prefixes ``docs/functional-requirements/`` declares, read from each file's
#: front matter (``prefixes``), so a typo cannot invent a family.
FR_DEFINITION = re.compile(r"^- \*\*(FR-[A-Z0-9]+-\d+)\*\*", re.MULTILINE)
PITFALL_DEFINITION = re.compile(r"^### (PF-[A-Z0-9]+-\d+)\s*$", re.MULTILINE)
ADR_DEFINITION = re.compile(r"^ADR-(\d{3})-", re.MULTILINE)

#: Mentions, longest-first so ``FR-AGENT-101`` is not read as ``FR-AGENT-10``.
ADR_MENTION = re.compile(r"\bADR-(\d{3})\b")
PITFALL_MENTION = re.compile(r"\bPF-[A-Z0-9]+-\d+\b")
FR_MENTION = re.compile(r"\bFR-[A-Z0-9]+-\d+\b")
US_MENTION = re.compile(r"\bUS-[A-Z0-9]+(?:\.[0-9]+)?\b")
ISSUE_MENTION = re.compile(r"(?<![\w&])#(\d{2,5})\b")
MARKDOWN_LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
PIN_LINE = re.compile(r"^- \*\*Pinned by:\*\*\s*(.*)$", re.MULTILINE)
BACKTICKED = re.compile(r"`([^`]+)`")

#: Files and directories never scanned.
SKIP_DIRS = {
    ".git", "venv", ".venv", "build", "dist", "node_modules", "__pycache__",
    ".cache", "coverage-data", "htmlcov", ".pytest_cache", ".mypy_cache",
}
#: Generated indexes whose ID-shaped text is metadata, not a reference. The FR index
#: lists each prefix's *next free* number, which is not a defined requirement.
GENERATED_INDEXES = {"docs/functional-requirements/README.md"}
#: A docs/skill file larger than this is not read (a guard against a stray dump).
MAX_TEXT_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True)
class Site:
    """One occurrence of an ID: where it is, and whether it defines or mentions it."""

    id: str
    kind: str
    path: str
    line: int
    #: ``define``, ``mention``, ``pin`` or ``link``.
    edge: str
    detail: str = ""


@dataclass
class Graph:
    """The built graph: definitions, mentions, pins and the scanned files."""

    sites: list[Site] = field(default_factory=list)
    paths: list[str] = field(default_factory=list)
    issue_titles: dict[str, str] = field(default_factory=dict)
    root: Path | None = None

    def by_id(self) -> dict[str, list[Site]]:
        grouped: dict[str, list[Site]] = defaultdict(list)
        for site in self.sites:
            grouped[site.id].append(site)
        return dict(grouped)

    def definitions(self) -> dict[str, list[Site]]:
        return {
            key: [s for s in sites if s.edge == "define"]
            for key, sites in self.by_id().items()
            if any(s.edge == "define" for s in sites)
        }

    def mentions(self) -> dict[str, list[Site]]:
        return {
            key: [s for s in sites if s.edge == "mention"]
            for key, sites in self.by_id().items()
        }

    def dangling(self) -> list[Site]:
        """Every gated ID that is mentioned but never defined anywhere."""
        definitions = set(self.definitions())
        return [
            site
            for site in self.sites
            if site.edge == "mention"
            and site.kind in GATED_KINDS
            and site.id not in definitions
        ]

    def orphans(self) -> list[str]:
        """Defined IDs no file outside their own definition mentions.

        The defining file always contains its own id (the heading, the bullet itself), so
        a self-mention does not count as a reference; otherwise every definition would
        look referenced and the command would be useless.
        """
        out: list[str] = []
        for key, definitions in self.definitions().items():
            if definitions[0].kind not in GATED_KINDS:
                continue
            paths = {site.path for site in definitions}
            referenced = any(
                site.path not in paths for site in self.mentions().get(key, [])
            )
            if not referenced:
                out.append(key)
        return sorted(out)

    def outgoing(self, key: str) -> dict[str, int]:
        """The IDs the *entry* of ``key`` mentions in turn.

        A pitfall's entry is its heading's slice; a functional requirement's is its bullet
        to the next bullet (other requirements in the same topic file are not "what this one
        mentions"); an ADR's file is the whole file, which is one entry.
        """
        counts: dict[str, int] = {}
        for definition in self.definitions().get(key, []):
            block = self._entry_text(definition)
            for kind, pattern, key_of in (
                ("adr", ADR_MENTION, lambda m: f"ADR-{m.group(1)}"),
                ("pitfall", PITFALL_MENTION, lambda m: m.group(0)),
                ("fr", FR_MENTION, lambda m: m.group(0)),
                ("issue", ISSUE_MENTION, lambda m: f"#{m.group(1)}"),
            ):
                del kind
                for match in pattern.finditer(block):
                    name = key_of(match)
                    if name != key:
                        counts[name] = counts.get(name, 0) + 1
        return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))

    def _entry_text(self, definition: Site) -> str:
        root = self.root
        if root is None:
            return ""
        path = root / definition.path
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            return ""
        if definition.kind == "pitfall":
            matches = list(PITFALL_DEFINITION.finditer(text))
            for index, match in enumerate(matches):
                if match.group(1) == definition.id:
                    end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
                    return text[match.start():end]
            return ""
        if definition.kind == "fr":
            pattern = FR_DEFINITION
            matches = list(pattern.finditer(text))
            for index, match in enumerate(matches):
                if match.group(1) == definition.id:
                    end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
                    return text[match.start():end]
            return ""
        return text

    def pins(self) -> list[Site]:
        return [site for site in self.sites if site.edge == "pin"]

    def refs(self, key: str) -> list[Site]:
        return self.by_id().get(key, [])


# --------------------------------------------------------------------------- scanning


#: The roots the owner decision names: docs, the skill library (one copy), src and
#: tests, plus the two root agent files. Nothing else is scanned, so a worktree copy
#: under ``.claude/worktrees/`` or an untracked scratch folder cannot enter the graph.
SCAN_ROOTS = ("docs", ".claude/skills", "src/open_garden_planner", "tests")
SCAN_SUFFIXES = {".md", ".py", ".qml", ".txt"}


def _text_files(root: Path) -> list[Path]:
    """Every Markdown, Python and prose file the graph reads, sorted.

    Walks the explicit :data:`SCAN_ROOTS`; ``Path.rglob`` from the root would descend
    into ``venv/`` and every agent worktree under ``.claude/worktrees/``.
    """
    out: list[Path] = []
    for relative_root in SCAN_ROOTS:
        base = root / relative_root
        if not base.is_dir():
            continue
        for directory, names, files in os.walk(base):
            names[:] = sorted(name for name in names if name not in SKIP_DIRS)
            path = Path(directory)
            for name in sorted(files):
                candidate = path / name
                if candidate.suffix.lower() not in SCAN_SUFFIXES:
                    continue
                try:
                    if candidate.stat().st_size > MAX_TEXT_BYTES:
                        continue
                except OSError:
                    continue
                out.append(candidate)
    for name in ("CLAUDE.md", "AGENTS.md"):
        path = root / name
        if path.is_file():
            out.append(path)
    return out


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _adr_definitions(root: Path, path: Path) -> list[Site]:
    sites: list[Site] = []
    directory = root / "docs/09-architecture-decisions"
    if directory not in path.parents:
        return sites
    match = ADR_DEFINITION.match(path.name)
    if not match:
        return sites
    key = f"ADR-{match.group(1)}"
    sites.append(Site(key, "adr", path.relative_to(root).as_posix(), 1, "define", path.stem))
    return sites


def _pitfall_sites(root: Path, path: Path, text: str) -> list[Site]:
    sites: list[Site] = []
    if "docs/11-risks-and-technical-debt/pitfalls" not in path.relative_to(root).as_posix():
        return sites
    matches = list(PITFALL_DEFINITION.finditer(text))
    for index, match in enumerate(matches):
        key = match.group(1)
        relative = path.relative_to(root).as_posix()
        line = _line_of(text, match.start())
        sites.append(Site(key, "pitfall", relative, line, "define", key))
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        entry = text[match.end():end]
        pin = PIN_LINE.search(entry)
        if pin is None:
            continue
        body = pin.group(1).strip()
        if body.lower().startswith("none"):
            continue  # the reason is checked by the gate (see _pin_line_problem)
        for token in BACKTICKED.findall(body):
            target = token.split("::", 1)[0]
            if target.startswith("tests/"):
                sites.append(
                    Site(key, "pitfall", relative, _line_of(text, match.end() + pin.start()),
                         "pin", token)
                )
    return sites


def _fr_definitions(root: Path, path: Path, text: str) -> list[Site]:
    sites: list[Site] = []
    if "docs/functional-requirements" not in path.relative_to(root).as_posix():
        return sites
    for match in FR_DEFINITION.finditer(text):
        sites.append(
            Site(
                match.group(1),
                "fr",
                path.relative_to(root).as_posix(),
                _line_of(text, match.start()),
                "define",
            )
        )
    return sites


def _mentions(root: Path, path: Path, text: str) -> list[Site]:
    relative = path.relative_to(root).as_posix()
    sites: list[Site] = []
    families = (
        ("adr", ADR_MENTION, lambda m: f"ADR-{m.group(1)}"),
        ("pitfall", PITFALL_MENTION, lambda m: m.group(0)),
        ("fr", FR_MENTION, lambda m: m.group(0)),
        ("us", US_MENTION, lambda m: m.group(0)),
        ("issue", ISSUE_MENTION, lambda m: f"#{m.group(1)}"),
    )
    for kind, pattern, key_of in families:
        for match in pattern.finditer(text):
            sites.append(
                Site(key_of(match), kind, relative, _line_of(text, match.start()), "mention")
            )
    for match in MARKDOWN_LINK.finditer(text):
        target = match.group(1).split("#", 1)[0]
        if not target or "://" in target or target.startswith("mailto:"):
            continue
        # Normalise lexically: ``Path.resolve()`` queries the filesystem and reparse
        # points for every one of the ~1,500 links, which dominated the build.
        relative_target = posixpath.normpath(posixpath.join(posixpath.dirname(relative), target))
        if relative_target.startswith("../") or not (root / relative_target).is_file():
            continue
        sites.append(
            Site(f"file:{relative_target}", "file", relative,
                 _line_of(text, match.start()), "link", relative_target)
        )
    return sites


def _scan_file(root: Path, path: Path) -> list[Site]:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    relative = path.relative_to(root).as_posix()
    sites: list[Site] = []
    if path.suffix.lower() == ".md":
        sites += _adr_definitions(root, path)
        sites += _pitfall_sites(root, path, text)
        sites += _fr_definitions(root, path, text)
        if relative not in GENERATED_INDEXES:
            sites += _mentions(root, path, text)
    else:
        # Python, QML and text: IDs in comments, docstrings and strings are mentions.
        # A module or test file is itself a node so ``chain`` can name it.
        if relative.startswith("src/") and relative.endswith(".py"):
            sites.append(Site(f"module:{relative}", "module", relative, 1, "define"))
        elif relative.startswith("tests/") and relative.endswith(".py"):
            sites.append(Site(f"test:{relative}", "test", relative, 1, "define"))
        sites += _mentions(root, path, text)
    return sites


def _refresh_issue_titles(root: Path, path: Path) -> dict[str, str]:
    """Ask ``gh`` for the titles/states of every referenced issue, cached locally."""
    gh = shutil.which("gh")
    if gh is None:
        return {}
    titles: dict[str, str] = {}
    try:
        succeeded = False
        for kind in ("issue", "pr"):
            result = subprocess.run(
                [gh, kind, "list", "--state", "all", "--limit", "2000",
                 "--json", "number,title,state"],
                cwd=root, capture_output=True, text=True, timeout=120, check=False,
            )
            if result.returncode != 0:
                continue
            succeeded = True
            for item in json.loads(result.stdout or "[]"):
                titles[str(item["number"])] = (
                    f"{item['title']} ({kind}, {item['state'].lower()})"
                )
        if not succeeded:
            return _load_issue_titles(path)
    except (OSError, subprocess.SubprocessError, ValueError):
        return _load_issue_titles(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(titles, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return titles


def _load_issue_titles(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}


def build(root: Path = ROOT, *, refresh_issues: bool = False) -> Graph:
    """Build the graph for the tree at ``root``."""
    graph = Graph(root=root)
    for path in _text_files(root):
        relative = path.relative_to(root).as_posix()
        graph.paths.append(relative)
        graph.sites.extend(_scan_file(root, path))
    cache = root / ISSUES_PATH
    graph.issue_titles = (
        _refresh_issue_titles(root, cache) if refresh_issues else _load_issue_titles(cache)
    )
    return graph


# --------------------------------------------------------------------------- the gate


def _resolve_pin(root: Path, token: str) -> str | None:
    """Why a ``Pinned by`` token does not resolve, or ``None`` when it does."""
    parts = token.split("::")
    target = parts[0]
    names = parts[1:]
    path = root / target
    if not path.is_file():
        return f"{target} does not exist"
    if not target.endswith(".py"):
        return None
    text = path.read_text(encoding="utf-8", errors="replace")
    for name in names:
        pattern = re.compile(
            rf"^(?:\s*)(?:async\s+)?(?:def|class)\s+{re.escape(name)}\b", re.MULTILINE
        )
        if pattern.search(text) is None:
            return f"{target} defines no {name}"
    return None


def load_allow_list(root: Path) -> tuple[dict[str, str], list[str]]:
    """The allow-listed IDs and their reasons, plus shape errors."""
    path = root / ALLOW_LIST
    if not path.is_file():
        return {}, []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return {}, [f"{ALLOW_LIST.as_posix()}: not valid JSON: {error}"]
    if not isinstance(data, list):
        return {}, [f"{ALLOW_LIST.as_posix()}: expected a list of {{id, reason}} objects"]
    allowed: dict[str, str] = {}
    errors: list[str] = []
    for index, entry in enumerate(data):
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
            errors.append(f"{ALLOW_LIST.as_posix()}: entry {index} has no string id")
            continue
        reason = entry.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            errors.append(
                f"{ALLOW_LIST.as_posix()}: {entry['id']} has no reason; every deliberate "
                "fake ID says why it exists"
            )
            continue
        allowed[entry["id"]] = reason
    return allowed, errors


def check(
    root: Path = ROOT, *, anti_vacuity: bool = True, graph: Graph | None = None
) -> list[str]:
    """Every gate finding for the tree at ``root``; empty when the gate passes.

    ``anti_vacuity`` is on for the real repository (a scan that found too little is a
    broken gate, not a clean tree); synthetic ``tmp_path`` trees in the unit tests turn
    it off, because a fixture has three files, not the whole corpus.
    """
    graph = graph if graph is not None else build(root)
    errors: list[str] = []
    if anti_vacuity and len(graph.paths) < 200:
        errors.append(
            f"{len(graph.paths)} file(s) scanned; the graph is blind (expected the whole "
            "docs, skill, source and test tree)"
        )
    definitions = graph.definitions()
    if anti_vacuity:
        for kind, minimum in (("adr", 80), ("pitfall", 300), ("fr", 300)):
            found = [key for key, sites in definitions.items() if sites[0].kind == kind]
            if len(found) < minimum:
                errors.append(
                    f"{len(found)} {kind} definition(s) found; expected at least {minimum}. "
                    "The definition pattern no longer matches the corpus."
                )
    allowed, allow_errors = load_allow_list(root)
    errors += allow_errors
    dangling = graph.dangling()
    for site in dangling:
        if site.id in allowed:
            continue
        errors.append(
            f"{site.path}:{site.line}: {site.id} is mentioned but never defined. Fix: "
            "define it, correct the reference, or (only for a deliberate fake ID) list it "
            f"with a reason in {ALLOW_LIST.as_posix()}"
        )
    live = {site.id for site in dangling}
    for key in sorted(set(allowed) - live):
        errors.append(
            f"{ALLOW_LIST.as_posix()}: {key} is allow-listed but does not dangle; drop the "
            "dead entry"
        )
    for site in graph.pins():
        problem = _resolve_pin(root, site.detail)
        if problem is not None:
            errors.append(
                f"{site.path}:{site.line}: {site.id} pins {site.detail!r}, which does not "
                f"resolve: {problem}"
            )
    pinned = {site.id for site in graph.pins()}
    for key, sites in sorted(definitions.items()):
        if sites[0].kind != "pitfall":
            continue
        entry = _pitfall_entry_text(root, sites[0])
        problem = _pin_line_problem(entry, key in pinned)
        if problem is not None:
            errors.append(f"{sites[0].path}:{sites[0].line}: {key} {problem}")
    return errors


def _pin_line_problem(entry: str, has_test_pin: bool) -> str | None:
    """Why a pitfall entry's ``Pinned by:`` line is unusable, or ``None``."""
    pin = PIN_LINE.search(entry)
    if pin is None:
        return (
            "has no 'Pinned by:' line; name the test that pins it, or 'none' with the "
            "reason"
        )
    body = pin.group(1).strip()
    if body.lower().startswith("none"):
        reason = body[4:].lstrip(" -:;,").strip()
        if not reason:
            return "says 'none' with no reason; say why no test pins it"
        return None
    if not has_test_pin:
        return (
            "names no backticked tests/... test; name the test, or 'none' with the reason"
        )
    return None


def _pitfall_entry_text(root: Path, site: Site) -> str:
    text = (root / site.path).read_text(encoding="utf-8")
    matches = list(PITFALL_DEFINITION.finditer(text))
    for index, match in enumerate(matches):
        if match.group(1) != site.id:
            continue
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        return text[match.start():end]
    return ""


# --------------------------------------------------------------------------- output


#: Obsidian-readable pages, one per defined ID; local and git-ignored (ADR-090 item 7).
PAGES_DIR = CACHE_DIR / "pages"


def write_pages(graph: Graph, root: Path, directory: Path | None = None) -> Path:
    """Write one Markdown page per defined ID, for Obsidian's graph and backlinks.

    The pages are a local reading surface, not a committed artifact: they live under the
    git-ignored cache and are regenerated on demand. Each page links its definition, every
    mention and its pins, and uses ``[[ID]]`` wikilinks for the IDs the graph defines.
    """
    target = directory or (root / PAGES_DIR)
    target.mkdir(parents=True, exist_ok=True)
    for stale in target.glob('*.md'):
        stale.unlink()
    definitions = graph.definitions()
    defined = set(definitions)
    for key, sites in sorted(definitions.items()):
        if sites[0].kind not in GATED_KINDS:
            continue
        filename = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in key) + ".md"
        lines = [f"# {key}", ""]
        lines.append("## Defined in")
        for site in sites:
            lines.append(f"- [{site.path}:{site.line}]({_page_link(target, root, site.path)})")
        mentions = [s for s in graph.mentions().get(key, []) if s.path not in {x.path for x in sites}]
        lines.append("")
        lines.append(f"## Mentioned in ({len(mentions)})")
        for site in mentions[:200]:
            lines.append(f"- [{site.path}:{site.line}]({_page_link(target, root, site.path)})")
        pins = [s for s in graph.pins() if s.id == key]
        if pins:
            lines.append("")
            lines.append("## Pinned by")
            for site in pins:
                lines.append(f"- `{site.detail}`")
        outgoing = graph.outgoing(key)
        if outgoing:
            lines.append("")
            lines.append("## Mentions in its entry")
            for name, count in list(outgoing.items())[:100]:
                label = f"[[{name}]]" if name in defined else name
                lines.append(f"- {label} ({count})")
        (target / filename).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target


def _page_link(pages: Path, root: Path, path: str) -> str:
    """A relative link from a page to a repository file."""
    candidate = root / path
    try:
        relative = candidate.resolve().relative_to(root.resolve())
    except (ValueError, OSError):
        relative = Path(path)
    up = "../" * len(pages.resolve().relative_to(root.resolve()).parts)
    return (up + relative.as_posix()).replace("\\", "/")


def _print_refs(graph: Graph, key: str) -> int:
    sites = graph.refs(key)
    if not sites:
        print(f"{key}: nothing in the graph")
        return 1
    definitions = [s for s in sites if s.edge == "define"]
    mentions = [s for s in sites if s.edge == "mention"]
    pins = [s for s in sites if s.edge == "pin"]
    links = [s for s in sites if s.edge == "link"]
    if key.startswith("#") and key[1:] in graph.issue_titles:
        print(f"{key}: {graph.issue_titles[key[1:]]}")
    if definitions:
        print(f"{key} is defined in:")
        for site in definitions:
            print(f"  {site.path}:{site.line}")
    if pins:
        print("pinned by:")
        for site in pins:
            print(f"  {site.detail}  ({site.path}:{site.line})")
    outgoing = graph.outgoing(key)
    if outgoing:
        print("mentions in its entry:")
        for name, count in list(outgoing.items())[:30]:
            print(f"  {name}  ({count})")
        if len(outgoing) > 30:
            print(f"  ... {len(outgoing) - 30} more")
    print(f"mentioned {len(mentions)} time(s):")
    for site in mentions[:40]:
        print(f"  {site.path}:{site.line}")
    if len(mentions) > 40:
        print(f"  ... {len(mentions) - 40} more")
    if links:
        print(f"links to {len(links)} file(s)")
    return 0


def _test_imports(root: Path, target: str) -> list[str]:
    """The first-party modules a test file imports, as ``src/`` paths.

    ``chain`` uses it for the last hop the issue names: pitfall -> pinning test -> the
    code the test touches.
    """
    path = root / target
    if not path.is_file() or path.suffix != ".py":
        return []
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return []
    found: set[str] = set()
    for node in ast.walk(tree):
        targets: list[str] = []
        if isinstance(node, ast.Import):
            targets = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            targets = [node.module]
        for name in targets:
            if not name.startswith("open_garden_planner."):
                continue
            parts = name.removeprefix("open_garden_planner.").split(".")
            for length in range(len(parts), 0, -1):
                base = root / "src" / "open_garden_planner" / Path(*parts[:length])
                if base.with_suffix(".py").is_file():
                    found.add(f"src/open_garden_planner/{Path(*parts[:length]).as_posix()}.py")
                    break
                if (base / "__init__.py").is_file():
                    found.add(
                        f"src/open_garden_planner/{Path(*parts[:length]).as_posix()}/__init__.py"
                    )
                    break
    return sorted(found)


def _print_chain(graph: Graph, key: str, root: Path) -> int:
    sites = graph.refs(key)
    if not sites:
        print(f"{key}: nothing in the graph")
        return 1
    definitions = [s for s in sites if s.edge == "define"]
    pins = [s for s in sites if s.edge == "pin"]
    if not definitions:
        print(f"{key} is never defined")
        return 1
    print(f"{key}  ({definitions[0].path}:{definitions[0].line})")
    if not pins:
        print("  no resolvable pinning test")
        return 0
    for pin in pins:
        print(f"  -> {pin.detail}")
        target = pin.detail.split("::", 1)[0]
        for module in _test_imports(root, target):
            print(f"       {module}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build the repository's typed reference graph (#1034, ADR-090)."
    )
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument(
        "--check", action="store_true",
        help="run the CI gate: dangling references and pitfall pins",
    )
    parser.add_argument(
        "--refresh-issues", action="store_true",
        help="refresh the local issue/PR title cache with gh (titles and states only)",
    )
    parser.add_argument(
        "--json", type=Path, default=None,
        help=f"write the index here (default for 'build': {INDEX_PATH.as_posix()})",
    )
    parser.add_argument("command", nargs="?", choices=("refs", "chain", "dangling", "orphans",
                                                       "build", "summary"))
    parser.add_argument("id", nargs="?")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    if args.check:
        graph = build(root)
        errors = check(root, graph=graph)
        for error in errors:
            print(error)
        if errors:
            print(f"Knowledge graph gate failed: {len(errors)} finding(s).")
            return 1
        print(
            f"Knowledge graph passed: {len(graph.paths)} files, "
            f"{len(graph.definitions())} definitions, {len(graph.pins())} pins."
        )
        return 0
    graph = build(root, refresh_issues=args.refresh_issues)
    if args.command in ("refs", "chain") and not args.id:
        parser.error(f"{args.command} needs an ID, for example {args.command} ADR-084")
    if args.command == "refs" and args.id:
        return _print_refs(graph, args.id)
    if args.command == "chain" and args.id:
        return _print_chain(graph, args.id, root)
    if args.command == "dangling":
        definitions = set(graph.definitions())
        seen: set[str] = set()
        for site in graph.dangling():
            if site.id in seen:
                continue
            seen.add(site.id)
            print(f"{site.id}  first at {site.path}:{site.line}")
        print(f"{len(seen)} dangling id(s); {len(definitions)} defined")
        return 0
    if args.command == "orphans":
        for key in graph.orphans():
            print(key)
        return 0
    if args.command == "summary":
        print(f"files: {len(graph.paths)}")
        print(f"definitions: {len(graph.definitions())}")
        print(f"pins: {len(graph.pins())}")
        print(f"mentions: {sum(1 for s in graph.sites if s.edge == 'mention')}")
        print(f"issue titles cached: {len(graph.issue_titles)}")
        return 0
    destination = args.json or (root / INDEX_PATH)
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "files": graph.paths,
        "issue_titles": graph.issue_titles,
        "sites": [
            {
                "id": site.id,
                "kind": site.kind,
                "path": site.path,
                "line": site.line,
                "edge": site.edge,
                "detail": site.detail,
            }
            for site in graph.sites
        ],
    }
    destination.write_text(json.dumps(payload, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    pages = write_pages(graph, root, destination.parent / "pages")
    print(
        f"wrote {destination} ({len(graph.sites)} sites, {len(graph.paths)} files, "
        f"{len(graph.definitions())} definitions) and {pages}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
