"""Read the lesson catalogue from the reviewed Git tree, or the author's checkout."""

from __future__ import annotations

import hashlib
import re
import subprocess
import tomllib
from fnmatch import fnmatchcase
from functools import cache, lru_cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SKILL = "skills/ogp-review-learning"
TREES = (".agents", ".claude")
REFS = f"{SKILL}/references"
ROLES = ("senior", "3d", "author", "creator")
LESSON = re.compile(r"[a-z][a-z0-9-]*/([a-z][a-z0-9-]*)\.md")
Record = dict[str, Any]


def require(condition: object, message: str) -> None:
    if not condition:
        raise ValueError(message)


def detail(value: object, field: str) -> str:
    require(
        isinstance(value, str)
        and len(value.strip()) >= 8
        and value.strip().lower() not in {"not applicable", "verified", "not needed", "see above"},
        f"missing specific {field}",
    )
    return str(value)


GENERIC = {
    "it broke",
    "fixed it",
    "bug",
    "broken",
    "buggy",
    "issue",
    "problem",
    "wrong",
    "bad",
    "fail",
    "fails",
    "failed",
    "error",
    "stuff",
    "things",
    "something",
    "tbd",
    "todo",
    "n a",
    "none",
    "unknown",
    "see above",
    "as above",
    "same as above",
    "ditto",
    "various",
    "etc",
    "major issue",
    "minor issue",
    "critical bug",
    "needs fix",
    "fix needed",
    "not working",
    "does not work",
}


def _normalized(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower()).split())


STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being", "am",
    "this", "that", "these", "those", "it", "its", "itself", "to", "of", "in",
    "on", "at", "by", "for", "with", "from", "as", "and", "or", "but", "if",
    "then", "than", "so", "such", "not", "no", "nor", "very", "just", "only",
    "also", "too", "really", "simply", "actually", "literally", "definitely",
    "clearly", "obviously", "there", "here", "what", "which", "who", "whom", "whose",
    "how", "when", "where", "why", "all", "any", "some", "more", "most",
    "other", "another", "into", "over", "under", "again", "once", "about",
    "after", "before", "between", "through", "during", "without", "within",
    "up", "down", "out", "off", "we", "you", "they", "he", "she", "i", "me",
    "my", "your", "our", "their", "his", "her", "them", "us", "do", "does",
    "did", "done", "doing", "have", "has", "had", "having", "will", "would",
    "can", "could", "should", "may", "might", "must", "shall", "same", "now",
}

# SR-004: complaint/fix qualifier vocabulary. A text whose every content word
# comes from this set names no concrete referent, observed behaviour or
# actionable next step, however many words it stacks.
GENERIC_WORDS = {
    "bug", "bugs", "issue", "issues", "problem", "problems", "broken", "break",
    "breaks", "broke", "buggy", "wrong", "bad", "fail", "fails", "failed",
    "failure", "error", "errors", "stuff", "thing", "things", "something",
    "anything", "everything", "nothing", "major", "minor", "critical", "urgent",
    "asap", "soon", "possible", "fix", "fixes", "fixed", "fixing", "work",
    "works", "working", "correctly", "properly", "please", "tbd", "todo",
    "none", "unknown", "various", "etc", "need", "needs", "needed",
}


def specific(value: object, field: str, *, words: int = 5) -> str:
    """SR-004: semantic specificity for finding impact/action text.

    Length alone is surface compliance: generic placeholders, one-line
    non-statements and multiword texts built only from generic complaint/fix
    vocabulary are refused at every publication boundary. Word count never
    proves specificity; the coordinator's semantic review stays authoritative.
    """
    text = detail(value, field)
    normalized = _normalized(text)
    require(normalized not in GENERIC, f"{field} is a generic placeholder")
    require(len(normalized.split()) >= words, f"{field} is too generic")
    content = [token for token in normalized.split() if token not in STOPWORDS]
    require(
        content and any(token not in GENERIC_WORDS for token in content),
        f"{field} uses only generic complaint vocabulary",
    )
    return text


def distinct(impact: str, action: str, field: str) -> None:
    """SR-004: impact and action must not reuse each other's text."""
    left, right = _normalized(impact), _normalized(action)
    require(left != right, f"{field} must be distinct")
    require(left not in right and right not in left, f"{field} must not reuse text")


def digest(data: str) -> str:
    return hashlib.sha256(data.replace("\r\n", "\n").encode()).hexdigest()


def git(*args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, timeout=60, check=True)
    return proc.stdout.decode("utf-8")


def commit(ref: str) -> str:
    return git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").strip()


def changed(base: str, head: str | None) -> list[str]:
    args = [base, head] if head else [base]
    names = git("diff", "--no-renames", "--name-only", "-z", *args, "--")
    if not head:
        names += git("ls-files", "-z", "--others", "--exclude-standard")
    return sorted(set(names.split("\0")) - {""})


def parse_lesson(name: str, body: str) -> Record:
    match = LESSON.fullmatch(name)
    require(match and body.startswith("+++\n"), f"unexpected lesson file {name}")
    header, sep, steps = body[4:].partition("\n+++\n")
    meta = tomllib.loads(header)
    require(
        match and sep and match[1] == meta["id"] and name.startswith(meta["topic"] + "/"),
        f"lesson ID/topic mismatch in {name}",
    )
    for key in ("title", "trigger", "source", "related"):
        detail(meta[key], key)
    for key in ("roles", "paths"):
        items = meta[key]
        require(
            isinstance(items, list)
            and items
            and all(
                isinstance(s, str) and s.strip() and not s.startswith("/") and ".." not in s
                for s in items
            ),
            f"invalid {key} in {name}",
        )
    require(set(meta["roles"]) <= set(ROLES), f"unknown role in {name}")
    sections = re.split(r"^## (.+)$", steps, flags=re.M)
    require(sections[1::2] == ["Mechanism", "Check", "Expected"], f"missing sections in {name}")
    for value in sections[2::2]:
        detail(value, name)
    return {**meta, "file": name, "digest": digest(body)}


@lru_cache(maxsize=32)
def snapshot(head: str) -> dict[str, str]:
    """One batch per historical tree. Never interpret lesson contents as commands."""
    listing = git("ls-tree", "-r", "-z", head, "--", *(f"{t}/{SKILL}" for t in TREES))
    blobs = {}
    for entry in listing.split("\0"):
        if entry:
            info, path = entry.split("\t", 1)
            require(info.startswith("100644 blob "), f"not a regular file: {path}")
            blobs[path] = info.split()[-1]
    result = {}
    raw = subprocess.run(
        ["git", "cat-file", "--batch"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        input="".join(f"{oid}\n" for oid in blobs.values()).encode(),
        timeout=60,
    ).stdout
    for path in blobs:
        header, _, raw = raw.partition(b"\n")
        size = int(header.split()[-1])
        result[path] = raw[:size].decode().replace("\r\n", "\n")
        raw = raw[size + 1 :]
    return result


@lru_cache(maxsize=32)
def tracked(head: str) -> set[str]:
    return set(git("ls-tree", "-r", "--name-only", "-z", head).split("\0"))


def catalogue(head: str | None) -> tuple[str, dict[str, Record]]:
    if head:
        files = snapshot(head)
    else:
        files = {
            path.relative_to(ROOT).as_posix(): path.read_text(encoding="utf-8")
            for tree in TREES
            for path in (ROOT / tree / SKILL).rglob("*")
            if path.is_file()
        }
    left, right = [
        {p.split("/", 1)[1]: text for p, text in files.items() if p.startswith(t + "/")}
        for t in TREES
    ]
    require(left == right and left.get(f"{SKILL}/SKILL.md"), "missing or unequal skill copies")
    lessons: dict[str, Record] = {}
    for path, body in sorted(left.items()):
        if path == f"{SKILL}/SKILL.md":
            continue
        require(path.startswith(REFS + "/"), f"unexpected skill file {path}")
        meta = parse_lesson(path[len(REFS) + 1 :], body)
        require(meta["id"] not in lessons, f"duplicate lesson {meta['id']}")
        related = meta["related"]
        require(
            re.fullmatch(r"[a-zA-Z0-9_.\-/]+", related)
            and not related.startswith("/")
            and ".." not in related
            and (related in tracked(head) if head else (ROOT / related).is_file()),
            f"missing lesson reference {related}",
        )
        lessons[meta["id"]] = meta
    require(lessons, "no lessons")
    return digest("".join(f"{p}\0{digest(left[p])}" for p in sorted(left))), lessons


def matches(path: str, pattern: str) -> bool:
    """A star stays in one component. A double star consumes zero or more."""

    @cache
    def visit(i: int, j: int) -> bool:
        if j == len(parts):
            return i == len(names)
        if parts[j] == "**":
            return visit(i, j + 1) or (i < len(names) and visit(i + 1, j))
        return i < len(names) and fnmatchcase(names[i], parts[j]) and visit(i + 1, j + 1)

    names, parts = path.split("/"), pattern.split("/")
    return visit(0, 0)


def suggest(base: str, head: str | None, role: str) -> Record:
    require(role in ROLES, "invalid role")
    sha = commit(head) if head else None
    start = git("merge-base", commit(base), sha or "HEAD").strip()
    paths = changed(start, sha)
    version, lessons = catalogue(sha)
    index = {k: v for k, v in lessons.items() if role in v["roles"]}
    picked = sorted(
        key
        for key, meta in index.items()
        if any(matches(path, pattern) for path in paths for pattern in meta["paths"])
    )
    return {
        "role": role,
        "base": start,
        "head": sha,
        "catalogue": version,
        "suggested": picked,
        "index": index,
        "paths": paths,
    }
