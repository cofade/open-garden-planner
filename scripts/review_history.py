"""Validate complete Markdown verdicts and replay a single PR's ordered review events."""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache

from scripts.review_lessons import (
    LESSON,
    REFS,
    TREES,
    Record,
    changed,
    commit,
    detail,
    digest,
    git,
    require,
    snapshot,
    suggest,
)

MARK = "\n## Review learning coverage\n"
PREFIX = {"senior": "SR", "3d": "3D"}
ORIGIN = {"first", "missed", "fix", "scope", "new-evidence", "unknown", "manual"}
OPEN = {"open", "partial", "reintroduced"}
CLOSED = {"resolved", "refuted", "superseded"}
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


@lru_cache(maxsize=128)
def selection(base: str, head: str, role: str) -> Record:
    return suggest(base, head, role)


def validate_round(text: str, base: str, head: str, role: str) -> Record:
    body, data = unpack(text)
    require(role in PREFIX and role == data["role"], "wrong reviewer")
    expected = selection(base, head, role)
    for key in ("base", "head", "catalogue"):
        require(data[key] == expected[key], f"wrong {key}")
    require(data["kind"] in {"implementation", "finalization"}, "wrong review type")
    require(type(data["round"]) is int and data["round"] > 0, "invalid round")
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
    for title in HEADINGS[role]:
        require(f"## {title}" in body.splitlines(), f"missing {title}")
    require(not body.lstrip().startswith("REQUIREMENTS NOT READ"), "unread requirements")
    if role == "senior":
        require(
            "Sources read:" in body and "| Source | Requirement" in body,
            "missing requirements evidence",
        )
    else:
        require(data["visual"] is True, "visual scope required")
        require("| Gate |" in body and "| Shot |" in body, "missing 3D measurements")
    clean = data["verdict"] == "clean"
    if clean:
        require(
            not re.search(r"^### P[01]\b|^REJECT\b|\bnot mergeable\b", body, re.I | re.M),
            "clean contradicts verdict",
        )
    require(f"Review result: {data['verdict']}" in body.splitlines(), "missing matching verdict")
    require(body.count("Review result:") == 1, "contradictory verdicts")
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
        detail(item["evidence"], f"finding evidence for {key}")
        detail(item["learning"], f"learning disposition for {key}")
        require(
            not (clean and item["severity"] != "P2" and item["status"] in OPEN),
            f"unresolved blocker {key}",
        )
        if item["status"] in OPEN:
            section = re.search(rf"^### {item['severity']}\b.*?(?=^##|\Z)", body, re.M | re.S)
            require(section and re.search(rf"\b{key}\b", section[0]), f"missing or misranked {key}")
    for severity in ("P0", "P1", "P2"):
        if re.search(rf"^### {severity}\b", body, re.M):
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


def needs_visual(paths: list[str]) -> bool:
    return any(
        re.search(
            r"^src/.*(?:/scene3d/|/view3d/|/plant_forge/|/phenology\.py|\.(qml|frag|vert)$)"
            r"|^scripts/(?:render_beauty_board\.py|example_plans/)"
            r"|^src/.*/(?:resources/data/|core/(?:plant_sizing|plant_species|solar[^/]*|sun[^/]*)\.py)",
            p,
        )
        for p in paths
    )


@dataclass
class History:
    """One instance per PR. A correction never erases a previous report."""

    last: dict[str, Record] = field(default_factory=dict)
    rounds: dict[str, list[str]] = field(default_factory=lambda: {"senior": [], "3d": []})
    findings: dict[str, Record] = field(default_factory=dict)
    proposals: dict[str, Record] = field(default_factory=dict)
    covered: dict[str, str] = field(default_factory=dict)
    counts: Counter[str] = field(default_factory=Counter)
    visual: bool = False
    previous: str = "first"

    def replay(self, report: str) -> None:
        _, data = unpack(report)
        require(data["previous"] == self.previous, "missing, edited or out-of-order report")
        kind = data["kind"]
        role = data["role"]
        head = data["head"]
        require(role in PREFIX and commit(head) == head, "invalid role or head")
        if kind in {"design", "invalid"}:
            detail(data["reason"], "design or invalid attempt explanation")
            self.counts[f"{role}.{kind}"] += 1
            if kind == "invalid":
                self.covered.pop(role, None)
                if role == "3d":
                    self.visual = True
                    self.covered.pop("senior", None)
        elif kind == "decision":
            self.decide(data)
        elif kind == "carry":
            self.carry(data)
        else:
            validate_round(report, data["base"], head, role)
            self.record(data)
        self.previous = digest(report)

    def record(self, data: Record) -> None:
        role, number, head = data["role"], data["round"], data["head"]
        prior = self.rounds[role]
        require(number == len(prior) + 1, "missing or duplicated round")
        require(
            data["kind"] == "implementation" or prior, "finalization needs implementation review"
        )
        paths = selection(data["base"], head, role)["paths"]
        self.visual |= role == "3d" or data["visual"] or needs_visual(paths)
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
                require(origin in ORIGIN and status == "open", "invalid new finding")
                require(
                    (origin == "first") == (number == 1) or origin == "manual",
                    "wrong discovery round",
                )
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
        if data["verdict"] == "clean":
            self.covered[role] = head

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
            require((after is None) == (proposal["action"] == "retire"), "unexpected deletion")
            require((before is None) == (proposal["action"] == "add"), "wrong proposal action")
            self.counts[f"{data['role']}.{proposal['action']}"] += 1
        proposal["decision"] = data["decision"]
        proposal["decision_head"] = data["head"]

    def carry(self, data: Record) -> None:
        role, head, base = data["role"], data["head"], data["from"]
        require(base == self.covered.get(role) == self.last[role]["head"], "no direct clean review")
        git("merge-base", "--is-ancestor", base, head)
        paths = changed(base, head)
        require(paths and paths == data["paths"], "wrong carry delta")
        detail(data["evidence"], "carry justification")
        if data["exception"] == "lesson":
            allowed = set()
            for key in data["accepted"]:
                proposal = self.proposals[key]
                require(
                    proposal.get("decision") == "accepted"
                    and proposal["decision_head"] == head
                    and proposal["action"] in {"add", "improve"},
                    "unapproved lesson",
                )
                for tree in TREES:
                    path = f"{tree}/{REFS}/{proposal['file']}"
                    require(
                        snapshot(head).get(path) == proposal["text"], "lesson differs from proposal"
                    )
                    allowed.add(path)
            require(allowed == set(paths), "mixed lesson commit")
            selection(base, head, role)
        else:
            require(
                data["exception"] == "visual"
                and role == "3d"
                and all(
                    (p.startswith("docs/") or p in {"README.md", "CONTRIBUTING.md"})
                    and p.endswith(".md")
                    and not re.search("3d|render|visual|beauty|shadow|lighting|shader", p, re.I)
                    for p in paths
                ),
                "unsafe 3D carry",
            )
        self.covered[role] = head
        self.counts[f"{role}.carry.{data['exception']}"] += 1

    def verify(self, head: str, base: str, *, final: bool) -> None:
        for role in ["3d", "senior"] if self.visual else ["senior"]:
            require(self.covered.get(role) == head, f"missing or stale {role} review")
            require(self.last[role]["base"] == base, f"stale {role} merge base")
        require(not final or self.last["senior"]["kind"] == "finalization", "finalization missing")
        for proposal in self.proposals.values():
            require("decision" in proposal, "unresolved proposals")
            if proposal["decision"] == "accepted":
                path = f".agents/{REFS}/{proposal['file']}"
                require(
                    snapshot(head).get(path) != snapshot(proposal["head"]).get(path),
                    "accepted lesson reverted",
                )

    def metrics(self) -> Counter[str]:
        counts = self.counts.copy()
        for item in self.findings.values():
            role, origin, severity = item["role"], item["origin"], item["severity"]
            counts[f"{role}.round-{item['round']}.{severity}"] += 1
            if item["status"] == "refuted":
                origin = "refuted"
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
