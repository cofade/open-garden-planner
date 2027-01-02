"""Validate complete Markdown verdicts and replay a single PR's ordered review events."""

from __future__ import annotations

import ast
import contextlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from scripts.review_lessons import (
    LESSON,
    REFS,
    ROOT,
    TREES,
    Record,
    changed,
    commit,
    detail,
    digest,
    distinct,
    git,
    require,
    snapshot,
    specific,
    suggest,
)

MARK = "\n## Review learning coverage\n"
PREFIX = {"senior": "SR", "3d": "3D"}
ORIGIN = {"first", "missed", "fix", "scope", "new-evidence", "unknown", "manual"}
OPEN = {"open", "partial", "reintroduced"}
CLOSED = {"resolved", "refuted", "superseded"}
MANUAL_NEW_STATUS = {"open", "resolved", "partial", "refuted"}
HEADINGS = {
    "senior": (
        "Requirements coverage",
        "Overall verdict",
        "Things that are actually fine",
        "Concrete problems (ranked by severity)",
        "Architectural smells",
        "What you'd do differently",
    ),
    "3d": (
        "Verdict",
        "Truth gates",
        "Board",
        "Findings",
        "Top 3 levers",
        "Questions for the owner",
    ),
}
CLEAN_CONTRADICTION = re.compile(
    r"^### P[01]\b|^REJECT\b|\bnot mergeable\b|\bAPPROVE WITH CHANGES\b"
    r"|\bmergeable with changes\b|\bneeds significant rework\b"
    r"|\bneeds concrete fixes\b|\bdo not merge\b",
    re.I | re.M,
)
VISUAL_PATH = re.compile(
    r"^src/.*(?:/scene3d/|/view3d/|/plant_forge/|/plant_art/|/object_art/|\.(?:qml|frag|vert)$)"
    r"|^src/.*/core/(?:phenology|growth_model|object_height|plant_height_estimate|plant_sizing"
    r"|plant_species|roof_style|surroundings|building_lights|string_lights|pergola|greenhouse"
    r"|fill_patterns|shadow_geometry|shade_aggregation|heatmap_render|sim_clock|camera_path"
    r"|camera_tours|solar[^/]*|sun[^/]*|lunar|furniture_renderer|sprite_orientation"
    r"|container_model|object_types)\.py$"
    r"|^src/.*/ui/operations/view3d\.py$"
    r"|^src/.*/resources/(?:data|textures|examples|plants|objects)/"
    r"|^scripts/(?:render_[^/]+\.py|run_render_tier\.py|example_plans/)"
    r"|^\.(?:claude|agents)/skills/(?:ogp-lush-cinematic|ogp-3d-renderer|ogp-3d-sunshade-campaign)/"
)
DEP_FILES = frozenset({"pyproject.toml", "uv.lock", "pylock.toml"})
VISUAL_DOC_TERMS = re.compile(
    r"\b(?:3d|quick\s*3d|scene3d|view3d|plant_forge|plant_art|object_art|render(?:er|ing|ed)?|"
    r"visual|beauty(?:\s+board)?|shadow(?:s)?|lighting|shader(?:s)?|material(?:s)?|texture(?:s)?|"
    r"camera(?:s)?|foliage|canopy|lush[\s-]cinematic|built\s+world|weather|particle(?:s)?|"
    r"surroundings|sim_clock|simulation\s+clock|phenology|growth_model|roof_style|sky|exposure|"
    r"lod|silhouette|sun\s+study|shade\s+map|object\s+height|preset(?:s)?)\b",
    re.I,
)
VISUAL_DOC_PATH = re.compile(
    r"3d|render|visual|beauty|shadow|lighting|shader|material|texture|camera|foliage|canopy|"
    r"built-world|living-garden|surroundings|simulation-clock|sim-clock|phenology|growth|"
    r"plant-forge|plant-art|sky|solar|sun|adr-0(?:48|53|59|60|64|65|69|70|72|93)\b",
    re.I,
)


def unpack(text: str) -> tuple[str, Record]:
    body, sep, payload = text.rpartition(MARK)
    require(
        sep and payload.startswith("```json\n") and payload.rstrip().endswith("\n```"),
        "missing Review learning coverage JSON",
    )
    data = json.loads(payload.rstrip()[8:-4])
    require(isinstance(data, dict) and data.get("version") == 1, "unknown report format")
    require(
        data["previous"] == "first" or re.fullmatch(r"[a-f0-9]{64}", data["previous"]),
        "bad chain link",
    )
    return detail(body, "report body"), data


FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
FENCE_CLOSE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*$")


def outside_fences(text: str) -> str:
    """SR-010: blank fenced code block contents, keeping the line layout.

    Only CommonMark-valid fences count: at most three spaces of indentation,
    and a closing fence uses the same character, at least the opening length,
    with nothing but spaces/tabs after it. An info-string line such as
    ```python inside an open fence is content, not a closer. New publications
    are validated against the fence-stripped text; replay keeps the historical
    raw-text rules so v1 history reads as published.
    """
    out = []
    fence: tuple[str, int] | None = None
    for line in text.splitlines():
        if fence is None:
            match = FENCE_OPEN.match(line)
            if match and not (match.group(1)[0] == "`" and "`" in match.group(2)):
                fence = (match.group(1)[0], len(match.group(1)))
                out.append("")
                continue
            out.append(line)
            continue
        match = FENCE_CLOSE.match(line)
        if match and match.group(1)[0] == fence[0] and len(match.group(1)) >= fence[1]:
            fence = None
        out.append("")
    return "\n".join(out)


@lru_cache(maxsize=128)
def selection(base: str, head: str, role: str) -> Record:
    return suggest(base, head, role)


def _mod_to_relpath(mod: str, pkg_root: Path, root: Path) -> str | None:
    if not mod.startswith("open_garden_planner"):
        return None
    parts = mod.split(".")[1:]
    if not parts:
        candidate = pkg_root / "__init__.py"
        return candidate.relative_to(root).as_posix() if candidate.is_file() else None
    target = pkg_root.joinpath(*parts)
    if target.with_suffix(".py").is_file():
        return target.with_suffix(".py").relative_to(root).as_posix()
    if (target / "__init__.py").is_file():
        return (target / "__init__.py").relative_to(root).as_posix()
    return None


@lru_cache(maxsize=8)
def _visual_import_closure(root_str: str) -> frozenset[str]:
    """Static first-party modules imported by 3D builders, views, and render scripts."""
    root = Path(root_str)
    pkg_root = root / "src/open_garden_planner"
    if not pkg_root.is_dir():
        return frozenset()
    seeds = [
        *((pkg_root / "core/scene3d").rglob("*.py") if (pkg_root / "core/scene3d").is_dir() else ()),
        *((pkg_root / "ui/view3d").rglob("*.py") if (pkg_root / "ui/view3d").is_dir() else ()),
        *((root / "scripts").glob("render_*.py") if (root / "scripts").is_dir() else ()),
    ]
    closure: set[str] = set()
    for seed in seeds:
        try:
            tree = ast.parse(seed.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        pkg_parts: list[str] = []
        with contextlib.suppress(ValueError):
            pkg_parts = ["open_garden_planner", *seed.relative_to(pkg_root).parts[:-1]]
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    rel = _mod_to_relpath(alias.name, pkg_root, root)
                    if rel:
                        closure.add(rel)
            elif isinstance(node, ast.ImportFrom):
                if node.level > 0 and pkg_parts:
                    base_parts = pkg_parts[: len(pkg_parts) - node.level + 1]
                    mod = ".".join(base_parts + ([node.module] if node.module else []))
                else:
                    mod = node.module or ""
                rel = _mod_to_relpath(mod, pkg_root, root)
                if rel:
                    closure.add(rel)
                for alias in node.names:
                    if alias.name != "*":
                        rel2 = _mod_to_relpath(
                            f"{mod}.{alias.name}" if mod else alias.name, pkg_root, root
                        )
                        if rel2:
                            closure.add(rel2)
    return frozenset(closure)


def _dep_change_is_version_sync_only(base: str, head: str, path: str) -> bool:
    """True only when a manifest/lock diff changes solely the project's own version string."""
    diff = git("diff", "-U0", base, head, "--", path)
    changed_lines = [
        line[1:].strip()
        for line in diff.splitlines()
        if line[:1] in {"+", "-"} and not line.startswith(("+++", "---"))
    ]
    if not changed_lines:
        return True
    return all(re.fullmatch(r'version\s*=\s*"[0-9]+\.[0-9]+\.[0-9]+"', ln) for ln in changed_lines)


def needs_visual(
    paths: list[str], base: str | None = None, head: str | None = None
) -> bool:
    closure = _visual_import_closure(str(ROOT))
    for path in paths:
        if (
            base
            and head
            and path.startswith((".agents/skills/ogp-3d-", ".claude/skills/ogp-3d-"))
            and path.endswith(".md")
        ):

            def references(ref: str, name: str) -> str:
                return re.sub(r"(?<=\.py):\d+\b", ":LINE", git("show", f"{ref}:{name}"))

            if git(
                "diff", "--diff-filter=M", "--name-only", base, head, "--", path
            ).strip() and references(base, path) == references(head, path):
                continue
        if VISUAL_PATH.search(path) or path in closure:
            return True
        if path in DEP_FILES:
            if not base or not head:
                return True
            if not _dep_change_is_version_sync_only(base, head, path):
                return True
    return False


def _is_nonvisual_doc(base: str, head: str, path: str) -> bool:
    if not (
        (path.startswith("docs/") or path in {"README.md", "CONTRIBUTING.md"})
        and path.endswith(".md")
    ):
        return False
    if VISUAL_DOC_PATH.search(path):
        return False
    diff = git("diff", "-U0", base, head, "--", path)
    changed_text = "\n".join(
        line[1:]
        for line in diff.splitlines()
        if line[:1] in {"+", "-"} and not line.startswith(("+++", "---"))
    )
    if VISUAL_DOC_TERMS.search(changed_text):
        return False
    try:
        header = "\n".join(git("show", f"{head}:{path}").splitlines()[:20])
    except Exception:
        return False
    return not VISUAL_DOC_TERMS.search(header)


def validate_round(text: str, base: str, head: str, role: str, *, replay: bool = False) -> Record:
    body, data = unpack(text)
    require(role in PREFIX and role == data["role"], "wrong reviewer")
    expected = selection(base, head, role)
    for key in ("base", "head", "catalogue"):
        require(data[key] == expected[key], f"wrong {key}")
    require(data["kind"] in {"implementation", "finalization"}, "wrong review type")
    round_num = data["round"]
    require(type(round_num) is int and round_num > 0, "invalid round")
    require(data["verdict"] in {"clean", "changes", "blocked"}, "unknown verdict")
    require(
        data["skill"] == "ogp-review-learning"
        and data["index_checked"] is True
        and data["suggested"] == expected["suggested"],
        "missing skill or wrong selection",
    )
    require(isinstance(data["visual"], bool), "missing visual scope assessment")
    detail(data["scope"], "behavioral scope and visual impact")
    for key in ("model", "harness"):
        require(isinstance(data[key], str) and data[key].strip(), f"missing {key}")
    # SR-010: structural checks ignore fenced code blocks on new publications;
    # replay keeps the historical raw-text rules so v1 history reads as published.
    struct = body if replay else outside_fences(body)
    for title in HEADINGS[role]:
        require(f"## {title}" in struct.splitlines(), f"missing {title}")
    if not replay:
        # SR-010: new publications carry exactly the role headings in order; an
        # extra heading before them is a local formatting correction, not a round.
        headings = tuple(re.findall(r"^## (.+)$", struct, re.M))
        require(headings == HEADINGS[role], "use exact role headings in order")
    first = re.search(r"^## ", struct, re.M)
    require(
        replay
        or (first and not struct[: first.start()].strip()),
        "prose before the first required heading; correct locally and rerun preflight",
    )
    require(not struct.lstrip().startswith("REQUIREMENTS NOT READ"), "unread requirements")
    if role == "senior":
        require(
            "Sources read:" in struct and "| Source | Requirement" in struct,
            "missing requirements evidence",
        )
    else:
        require(data["visual"] is True, "visual scope required")
        require("| Gate |" in struct and "| Shot |" in struct, "missing 3D measurements")
    clean = data["verdict"] == "clean"
    if clean:
        require(not CLEAN_CONTRADICTION.search(struct), "clean contradicts verdict")
    require(
        f"Review result: {data['verdict']}" in struct.splitlines(), "missing matching verdict"
    )
    require(struct.count("Review result:") == 1, "contradictory verdicts")
    require(isinstance(data["coverage"], list), "coverage must be a list")
    seen = set()
    for check in data["coverage"]:
        key = check["id"]
        require(key in expected["index"] and key not in seen, f"unknown or duplicate lesson {key}")
        seen.add(key)
        require(check["status"] in {"applied", "na", "unable"}, "invalid lesson status")
        evidence = detail(check["evidence"], f"evidence for {key}")
        if check["status"] == "applied":
            require(
                re.search(r"\w+\.\w+:\d+|\btest_\w+|\b\w+\.png\b|\d+\s*(?:%|px|cm|ms)", evidence),
                f"cite file:line, test, shot or measurement for {key}",
            )
        if check["status"] == "unable":
            require(not clean, "unverified lesson")
    require(set(data["suggested"]) <= seen, "missing suggested lessons")
    require(
        isinstance(data["findings"], list) and isinstance(data["proposals"], list),
        "missing findings or proposals",
    )
    ids = set()
    for item in data["findings"]:
        key = item["id"]
        require(
            re.fullmatch(PREFIX[role] + r"-\d{3,}", key) and key not in ids, "invalid finding ID"
        )
        ids.add(key)
        require(
            item["severity"] in {"P0", "P1", "P2"} and item["status"] in OPEN | CLOSED,
            f"invalid finding {key}",
        )
        origin = item.get("origin")
        require(origin in ORIGIN, f"invalid finding origin {key}")
        if round_num == 1:
            require(origin == "first" and item["status"] == "open", f"invalid round-1 finding {key}")
        elif origin == "missed":
            require(
                isinstance(item.get("earlier"), str) and item["earlier"].strip(),
                f"miss requires earlier reviewed SHA for {key}",
            )
            detail(item.get("probe"), f"missed check for {key}")
        detail(item["evidence"], f"finding evidence for {key}")
        detail(item["learning"], f"learning disposition for {key}")
        require(
            not (clean and item["severity"] != "P2" and item["status"] in OPEN),
            f"unresolved blocker {key}",
        )
        if item["status"] in OPEN:
            section = re.search(rf"^### {item['severity']}\b.*?(?=^##|\Z)", struct, re.M | re.S)
            require(section and re.search(rf"\b{key}\b", section[0]), f"missing or misranked {key}")
    if not replay:
        # SR-004: every publication boundary (direct, legacy and compact) requires
        # specific, distinct impact and action for each open blocker before any
        # write; generic placeholders and reused sentences are refused.
        for item in data["findings"]:
            if item["status"] in OPEN:
                impact = specific(item.get("impact"), f"{item['id']} needs specific impact")
                action = specific(item.get("action"), f"{item['id']} needs specific action")
                distinct(impact, action, f"{item['id']} impact and action")
    if data["verdict"] == "changes":
        require(
            any(f["status"] in OPEN for f in data["findings"]),
            "changes verdict requires at least one open finding",
        )
    for severity in ("P0", "P1", "P2"):
        if re.search(rf"^### {severity}\b", struct, re.M):
            require(
                any(f["severity"] == severity and f["status"] in OPEN for f in data["findings"]),
                f"untracked {severity}",
            )
    for proposal in data["proposals"]:
        require(
            LESSON.fullmatch(proposal["file"])
            and proposal["action"] in {"add", "improve", "consolidate", "retire"},
            "invalid proposal",
        )
        detail(proposal["reason"], "proposal rationale")
        detail(proposal["text"], "proposed lesson or amendment")
    return data


@dataclass
class History:
    """One instance per PR. A correction never erases a previous report."""

    last: dict[str, Record] = field(default_factory=dict)
    clean: dict[str, Record] = field(default_factory=dict)
    approved: dict[str, Record] = field(default_factory=dict)
    rounds: dict[str, list[str]] = field(default_factory=lambda: {"senior": [], "3d": []})
    findings: dict[str, Record] = field(default_factory=dict)
    proposals: dict[str, Record] = field(default_factory=dict)
    covered: dict[str, str] = field(default_factory=dict)
    counts: Counter[str] = field(default_factory=Counter)
    visual: bool = False
    previous: str = "first"
    events: list[Record] = field(default_factory=list)

    def replay(self, report: str) -> None:
        _, data = unpack(report)
        require(data["previous"] == self.previous, "missing, edited or out-of-order report")
        kind = data["kind"]
        role = data["role"]
        head = data["head"]
        require(role in PREFIX and commit(head) == head, "invalid role or head")
        if kind in {"design", "invalid"}:
            detail(data["reason"], "design or invalid attempt explanation")
            for key in ("model", "harness", "base"):
                require(
                    isinstance(data.get(key), str) and data[key].strip(),
                    f"missing {key} in {kind} event",
                )
            require(
                type(data.get("round")) is int and data["round"] > 0,
                f"invalid round in {kind} event",
            )
            self.counts[f"{role}.{kind}"] += 1
            if kind == "invalid":
                self.covered.pop(role, None)
                self.clean.pop(role, None)
                self.approved.pop(role, None)
                if role == "3d":
                    self.visual = True
                    self.covered.pop("senior", None)
                    self.clean.pop("senior", None)
                    self.approved.pop("senior", None)
        elif kind == "decision":
            self.decide(data)
        elif kind == "carry":
            self.carry(data)
        else:
            # Replay reads history as published; the preamble rule binds new
            # publications at the preflight boundary, not the append-only record.
            validate_round(report, data["base"], head, role, replay=True)
            self.record(data)
        self.previous = digest(report)
        self.events.append(dict(data, report_length=len(report)))

    def record(self, data: Record) -> None:
        role, number, head = data["role"], data["round"], data["head"]
        prior = self.rounds[role]
        require(number == len(prior) + 1, "missing or duplicated round")
        require(
            data["kind"] == "implementation" or prior, "finalization needs implementation review"
        )
        paths = selection(data["base"], head, role)["paths"]
        self.visual |= role == "3d" or data["visual"] or needs_visual(paths, data["base"], head)
        if role == "senior" and self.visual:
            require(self.covered.get("3d") == head, "clean 3D review required first")
        if role == "3d":
            self.covered.pop("senior", None)
        old = {key for key, f in self.findings.items() if f["role"] == role}
        require(old <= {f["id"] for f in data["findings"]}, "missing prior disposition")
        for item in data["findings"]:
            key, status = item["id"], item["status"]
            if key in old:
                saved = self.findings[key]
                require(saved["severity"] == item["severity"], "severity changed")
                if saved["status"] in CLOSED and status in OPEN:
                    require(status == "reintroduced", "reopened finding must be identified")
                require(
                    item["origin"] == saved["origin"], "original finding classification changed"
                )
                saved.update(status=status, evidence=item["evidence"], learning=item["learning"])
                if status in {"partial", "reintroduced"}:
                    self.counts[f"{role}.{status}"] += 1
            else:
                origin = item["origin"]
                require(origin in ORIGIN, "invalid new finding")
                if origin == "manual":
                    require(prior, "manual finding requires a prior valid round")
                    require(status in MANUAL_NEW_STATUS, "invalid new finding")
                    if status == "partial":
                        self.counts[f"{role}.partial"] += 1
                else:
                    require(status == "open", "invalid new finding")
                    require((origin == "first") == (number == 1), "wrong discovery round")
                if origin == "missed":
                    require(item["earlier"] in prior, "miss requires earlier reviewed SHA")
                    detail(item["probe"], "missed check")
                self.findings[key] = {**item, "role": role, "round": number}
        for proposal in data["proposals"]:
            key = f"{role}/{number}/{proposal['file']}"
            require(key not in self.proposals, "duplicate proposal")
            self.proposals[key] = {**proposal, "role": role, "head": head}
        self.last[role] = data
        prior.append(head)
        self.counts[f"{role}.{data['kind']}"] += 1
        self.covered.pop(role, None)
        # SR-013: any new round revokes the implementation/carry anchor; only a
        # clean implementation round, an explicit verified carry, or a clean
        # finalization confirming the same-head anchor re-establishes it.
        anchor = self.approved.pop(role, None)
        if data["verdict"] == "clean":
            self.covered[role] = head
            self.clean[role] = data
            if data["kind"] == "implementation":
                self.approved[role] = {
                    "head": head,
                    "base": data["base"],
                    "kind": "implementation",
                    "requirements": data.get("requirements"),
                }
            elif (
                data["kind"] == "finalization"
                and anchor is not None
                and anchor["head"] == head
                and anchor["base"] == data["base"]
                and anchor.get("requirements") == data.get("requirements")
            ):
                # SR-013/SR-011: a clean finalization preserves the same-head
                # implementation/carry anchor it confirms only when head, base
                # and requirements all match; a bypass finalization without
                # such an anchor establishes nothing.
                self.approved[role] = anchor

    def decide(self, data: Record) -> None:
        key = data["proposal"]
        proposal = self.proposals[key]
        require(proposal["role"] == data["role"] and "decision" not in proposal, "bad decision")
        detail(data["evidence"], "decision evidence")
        require(data["decision"] in {"accepted", "rejected"}, "invalid decision")
        if data["decision"] == "accepted":
            path = f".agents/{REFS}/{proposal['file']}"
            before = snapshot(proposal["head"]).get(path)
            after = snapshot(data["head"]).get(path)
            require(
                before != after
                and after == snapshot(data["head"]).get(path.replace(".agents/", ".claude/")),
                "proposed change missing or unequal",
            )
            action = proposal["action"]
            if action == "retire":
                require(before is not None and after is None, "unexpected deletion")
            elif action == "add":
                require(before is None and after is not None, "wrong proposal action")
            elif action == "improve":
                require(before is not None and after is not None, "unexpected deletion")
            else:
                # consolidate may edit the file in place or remove a duplicate file.
                require(before is not None, "wrong proposal action")
            self.counts[f"{data['role']}.{action}"] += 1
        proposal["decision"] = data["decision"]
        proposal["decision_head"] = data["head"]

    def _verified_lesson_paths(self, head: str, accepted_keys: list[str]) -> set[str]:
        require(isinstance(accepted_keys, list) and accepted_keys, "unapproved lesson")
        allowed: set[str] = set()
        tree_files = snapshot(head)
        for key in accepted_keys:
            proposal = self.proposals[key]
            require(
                proposal.get("decision") == "accepted"
                and proposal["action"] in {"add", "improve"},
                "unapproved lesson",
            )
            decision_head = proposal["decision_head"]
            if decision_head != head:
                git("merge-base", "--is-ancestor", decision_head, head)
            expected_text = proposal["text"].replace("\r\n", "\n")
            for tree in TREES:
                path = f"{tree}/{REFS}/{proposal['file']}"
                require(tree_files.get(path) == expected_text, "lesson differs from proposal")
                allowed.add(path)
        return allowed

    def carry(self, data: Record) -> None:
        role, head, base = data["role"], data["head"], data["from"]
        require(
            role in self.covered and role in self.last and base == self.last[role]["head"],
            "no direct clean review",
        )
        git("merge-base", "--is-ancestor", base, head)
        git("merge-base", "--is-ancestor", self.covered[role], head)
        paths = changed(base, head)
        require(paths and paths == data["paths"], "wrong carry delta")
        detail(data["evidence"], "carry justification")
        if data["exception"] == "lesson":
            allowed = self._verified_lesson_paths(head, data.get("accepted", []))
            require(allowed == set(paths), "mixed lesson commit")
            selection(base, head, role)
        else:
            require(data["exception"] == "visual" and role == "3d", "unsafe 3D carry")
            accepted = data.get("accepted", [])
            allowed = self._verified_lesson_paths(head, accepted) if accepted else set()
            rest = [p for p in paths if p not in allowed]
            if data.get("independent"):
                detail(data["independent"], "independent reviewer and nonvisual proof")
                require(
                    not needs_visual(rest, base, head)
                    and all(
                        _is_nonvisual_doc(base, head, p)
                        or p.startswith(("tests/unit/", "scripts/review_"))
                        and p.endswith(".py")
                        for p in rest
                    ),
                    "unsafe 3D carry",
                )
            else:
                require(all(_is_nonvisual_doc(base, head, p) for p in rest), "unsafe 3D carry")
            if allowed:
                selection(base, head, role)
        self.covered[role] = head
        anchor_base = self.last[role].get("base")
        require(anchor_base, "carry needs the reviewed base of the carried-from round")
        self.approved[role] = {
            "head": head,
            "base": anchor_base,
            "kind": "carry",
            "requirements": data.get("requirements"),
        }
        self.counts[f"{role}.carry.{data['exception']}"] += 1

    def verify(self, head: str, base: str, *, final: bool, requirements: str) -> None:
        for role in ["3d", "senior"] if self.visual else ["senior"]:
            require(self.covered.get(role) == head, f"missing or stale {role} review")
            require(self.last[role]["base"] == base, f"stale {role} merge base")
            # SR-013/SR-011: readiness requires the implementation/carry anchor
            # with matching head, base and current requirements digest. Replayed
            # bypass finalizations set covered/last but never establish an anchor.
            anchor = self.approved.get(role)
            require(
                anchor is not None and anchor["head"] == head,
                f"missing or stale {role} implementation anchor",
            )
            require(anchor["base"] == base, f"stale {role} anchor base")
            require(
                anchor.get("requirements") == requirements,
                f"stale or unbound {role} anchor requirements",
            )
        require(
            not final
            or (
                self.last["senior"]["kind"] == "finalization"
                and self.last["senior"]["head"] == head
            ),
            "finalization missing",
        )
        for proposal in self.proposals.values():
            require("decision" in proposal, "unresolved proposals")
            if proposal["decision"] == "accepted":
                path = f".agents/{REFS}/{proposal['file']}"
                require(
                    snapshot(head).get(path) != snapshot(proposal["head"]).get(path),
                    "accepted lesson reverted",
                )

    def verify_implementation_anchor(self, head: str, base: str, requirements: str) -> None:
        """SR-013/SR-011: finalization may only confirm a head whose current clean
        state is anchored by a clean same-head implementation review or an explicit
        verified carry, and the anchor's own base and requirements digest must match
        the publication boundary.

        Enforced at both publication boundaries; record/replay stays permissive
        so v1 history — including bypass finalizations — reads as published.
        """
        for role in ["3d", "senior"] if self.visual else ["senior"]:
            require(
                self.covered.get(role) == head,
                f"missing or stale {role} clean review",
            )
            anchor = self.approved.get(role)
            require(
                anchor is not None and anchor["head"] == head,
                f"missing or stale {role} implementation review or verified carry",
            )
            require(anchor["base"] == base, f"stale {role} anchor base")
            require(
                anchor.get("requirements") == requirements,
                f"stale or unbound {role} anchor requirements",
            )

    def metrics(self) -> Counter[str]:
        counts = self.counts.copy()
        for item in self.findings.values():
            role, origin, severity = item["role"], item["origin"], item["severity"]
            counts[f"{role}.round-{item['round']}.{severity}"] += 1
            if item["status"] in {"refuted", "superseded"}:
                origin = item["status"]
            counts[f"{role}.{origin}"] += 1
            group = "P2" if severity == "P2" else "P0/P1"
            prefix = f"{role}.{group}"
            if origin == "first" or (
                origin == "missed" and item["earlier"] == self.rounds[role][0]
            ):
                counts[f"{prefix}.eligible"] += 1
                counts[f"{prefix}.first"] += int(origin == "first")
            else:
                counts[f"{prefix}.excluded"] += 1
        return counts
