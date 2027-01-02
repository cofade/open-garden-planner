"""Append-only per-PR evidence. Git supplies immutable objects and atomic ref creation/update."""

from __future__ import annotations

import io
import json
import re
import subprocess
from dataclasses import dataclass

from scripts import review_history
from scripts import review_lessons as lessons
from scripts.review_history import CLOSED, MARK, OPEN, History, unpack
from scripts.review_lessons import Record, digest, git, require

REPO = "cofade/open-garden-planner"
PREFIX = "<!-- ogp-review-v2 "
FILE = "assessment.md"


def prepare(
    raw: str, history: History, base: str, head: str, role: str, *, bindings: Record
) -> str:
    """Accept structured sections or legacy Markdown. Never infer a reviewer's conclusion.

    bindings carries the publication envelope (repository, pr, requirements
    digest, base, catalogue, round) computed at the publication boundary; it is
    bound into every new event, never taken from author-supplied input.
    """
    raw = raw.strip().replace("\r\n", "\n")
    # SR-011: canonical (already prepared) input is immutable at republication;
    # fresh JSON sections are author input and receive the boundary envelope.
    prepared = not raw.startswith("{")
    if raw.startswith("{"):
        data = json.loads(raw)
        sections = data.pop("sections")
        body = "\n\n".join(f"## {title}\n{value}" for title, value in sections.items())
        if "verdict" in data:
            body += "\n\nReview result: " + data["verdict"]
    else:
        body, sep, payload = raw.rpartition(MARK)
        require(sep, "supply JSON sections or a Review learning coverage block")
        data = json.loads(
            payload.strip().removeprefix("\x60\x60\x60json").removesuffix("\x60\x60\x60")
        )
    require(
        not re.search(
            r"(?i)(?:[a-z]:[\\/](?:users|documents and settings)[\\/]|/(?:home|Users)/[^/\s]+/|gh[pousr]_[a-z0-9]{30,}|github_pat_[a-z0-9_]{30,}|-----BEGIN [^\n]*PRIVATE KEY-----)",
            body + "\n" + json.dumps(data, ensure_ascii=False),
        ),
        "redact private paths and credentials before publication",
    )
    defaults = {"version": 1, "role": role, "head": head, "previous": history.previous}
    selected = None
    if data["kind"] in {"implementation", "finalization"}:
        # SR-010: headings inside fenced code blocks are not report structure.
        struct = review_history.outside_fences(body)
        headings = tuple(re.findall(r"^## (.+)$", struct, re.M))
        require(headings == review_history.HEADINGS[role], "use exact role headings in order")
        first = re.search(r"^## ", struct, re.M)
        require(
            first and not struct[: first.start()].strip(),
            "remove prose before the first required heading; correct locally, no new review round",
        )
        for item in data["findings"]:
            if item["status"] in OPEN:
                impact = lessons.specific(
                    item.get("impact"), f"{item['id']} needs specific impact"
                )
                action = lessons.specific(
                    item.get("action"), f"{item['id']} needs specific action"
                )
                lessons.distinct(impact, action, f"{item['id']} impact and action")
        selected = review_history.selection(base, head, role)
        defaults.update({key: selected[key] for key in ("base", "suggested", "catalogue")})
        defaults.update(round=len(history.rounds[role]) + 1, skill="ogp-review-learning")
        # Only explicitly referenced closed dispositions can be reused.
        for key in data.pop("unchanged", []):
            prior = history.findings[key]
            require(prior["role"] == role and prior["status"] in CLOSED, f"recheck {key}")
            data["findings"].append({k: v for k, v in prior.items() if k not in {"role", "round"}})
    else:
        # SR-015: decision, carry, design and invalid events carry the same
        # provenance as assessments; the author supplies the substantive fields.
        for key in ("model", "harness", "scope", "result"):
            lessons.detail(data.get(key), f"{data['kind']} event needs specific {key}")
        if data["kind"] in {"decision", "carry"}:
            lessons.detail(data.get("evidence"), f"{data['kind']} event needs evidence references")
    for key, value in defaults.items():
        data.setdefault(key, value)
    # SR-015/SR-011: the envelope and requirements digest are bound here, at the
    # publication boundary; author-supplied values are overwritten, never trusted,
    # for every event kind.
    for key in ("repository", "pr", "requirements"):
        require(key in bindings, f"missing publication binding {key}")
        # SR-011: a prepared report keeps the envelope it was bound with. A
        # bound value that differs from the current publication binding means
        # the assessment predates the current requirements, so refuse instead
        # of silently rebinding it. Byte-identical retries (unchanged binding)
        # and legacy input without the field are unaffected.
        require(
            not prepared or key not in data or data[key] == bindings[key],
            f"stale prepared {key}; obtain a fresh independent assessment",
        )
        data[key] = bindings[key]
    if selected is not None:
        data["base"] = selected["base"]
        data["catalogue"] = selected["catalogue"]
    else:
        for key in ("base", "catalogue"):
            require(key in bindings, f"missing publication binding {key}")
            data[key] = bindings[key]
        # Round stays setdefault here: re-preparing an already prepared report
        # must stay byte-identical for the retry path. Forged rounds are refused
        # at the compact boundary and by record() during replay.
        data.setdefault("round", bindings["round"])
    require(data["role"] == role, "wrong reviewer")
    require(
        "format_retries" not in data
        or (type(data["format_retries"]) is int and data["format_retries"] >= 0),
        "invalid formatting retry count",
    )
    if data["kind"] not in {"implementation", "finalization"}:
        require("verdict" not in data, "only assessment events carry verdicts")
    return (
        body.strip()
        + MARK
        + "\x60\x60\x60json\n"
        + json.dumps(data, ensure_ascii=False, indent=2)
        + "\n\x60\x60\x60"
    )


def verdict(report: str, sha: str) -> str:
    body, data = unpack(report)
    kind = data["kind"]
    result = str(data.get("verdict", data.get("decision", kind))).upper()
    label = (
        f"{data['role']} · {kind} {data.get('round', '')} · {result} · \x60{data['head'][:10]}\x60"
    )
    lines = [f"**{label}**"]
    if "verdict" in data:
        applied = sum(c["status"] == "applied" for c in data["coverage"])
        lines.append(f"{applied} lessons applied. Role verdict only. Check readiness separately.")
        counts: dict[str, int] = {}
        for item in data["findings"]:
            status = item["status"]
            if status in OPEN:
                action = item.get("action", "See ranked fix in assessment")
                lines.append(
                    f"- **{item['severity']} {item['id']}** ({status}, {item['origin']}) "
                    f"{item.get('impact', item['evidence'])} — {action}"
                )
            else:
                counts[status] = counts.get(status, 0) + 1
        if counts:
            lines.append(", ".join(f"{n} {s}" for s, n in sorted(counts.items())))
        if result == "BLOCKED":
            lines.append(data.get("reason") or body.splitlines()[0])
    else:
        lines.append(data.get("reason") or data["evidence"])
    link = f"https://github.com/{REPO}"
    lines.append(f"[Full assessment]({link}/blob/{sha}/{FILE}) · [History]({link}/commits/{sha}/)")
    return f"{PREFIX}{sha} {digest(report)} -->\n" + "\n\n".join(lines)


def pipe(value: str, *args: str) -> str:
    return (
        subprocess.run(
            ["git", *args],
            cwd=lessons.ROOT,
            input=value.encode(),
            check=True,
            capture_output=True,
            timeout=90,
        )
        .stdout.decode()
        .strip()
    )


def canonical_remote(remote: str) -> None:
    allowed = {
        prefix + REPO
        for prefix in ("https://github.com/", "git@github.com:", "ssh://git@github.com/")
    }
    for options in ([], ["--push"]):
        urls = git("remote", "get-url", *options, "--all", remote).splitlines()
        require(
            len(urls) == 1 and urls[0].removesuffix(".git") in allowed,
            "set canonical GitHub fetch and push remote",
        )


def restore_objects(report: str) -> None:
    """Load exact historical trees, including revisions superseded by a rebase."""
    data = unpack(report)[1]
    for key in ("head", "base", "from"):
        ref = data.get(key)
        if ref and re.fullmatch("[a-f0-9]{40}", ref):
            try:
                lessons.commit(ref)
            except subprocess.CalledProcessError:
                canonical_remote("origin")
                git("fetch", "--no-tags", "--no-write-fetch-head", "origin", ref)
                require(lessons.commit(ref) == ref, "unavailable reviewed object")


@dataclass
class Archive:
    number: int
    owner: str
    remote: str = "origin"

    @property
    def ref(self) -> str:
        return f"refs/heads/review-evidence/pr-{self.number}"

    def load(self) -> list[tuple[str, str]]:
        canonical_remote(self.remote)
        remote = git("ls-remote", "--refs", self.remote, self.ref).split()
        if not remote:
            return []
        tip = remote[0]
        git("fetch", "--no-tags", "--no-write-fetch-head", self.remote, self.ref)
        rows = []
        previous = ""
        # One process for the chain and one for all blobs. Byte lengths include UTF-8.
        chain = git("rev-list", "--parents", "--reverse", "--first-parent", tip).splitlines()
        queries = "".join(
            f"{line.split()[0]}:{name}\n" for line in chain for name in ("event.json", FILE)
        )
        output = subprocess.run(
            ["git", "cat-file", "--batch"],
            cwd=lessons.ROOT,
            input=queries.encode(),
            capture_output=True,
            check=True,
            timeout=90,
        )
        stream = io.BytesIO(output.stdout)

        def blob() -> str:
            header = stream.readline().split()
            require(len(header) == 3 and header[1] == b"blob", "missing assessment or metadata")
            value = stream.read(int(header[2]))
            require(stream.read(1) == b"\n", "incomplete evidence blob")
            return value.decode("utf-8")

        for line in chain:
            sha, _, parent = line.partition(" ")
            require(parent == previous, "archive parent mismatch")
            meta = json.loads(blob())
            report = blob()
            require(meta == self.metadata(report), "wrong PR, publisher or archive digest")
            rows.append((sha, report))
            previous = sha
        return rows

    def metadata(self, report: str) -> Record:
        return {
            "version": 2,
            "repository": REPO,
            "pr": self.number,
            "publisher": self.owner,
            "digest": digest(report),
        }

    def append(self, report: str, previous: str) -> str:
        canonical_remote(self.remote)
        entries = []
        for name, value in [(FILE, report), ("event.json", json.dumps(self.metadata(report)))]:
            blob = pipe(value, "hash-object", "-w", "--stdin")
            entries.append(f"100644 blob {blob}\t{name}\n")
        tree = pipe("".join(entries), "mktree")
        parents = ["-p", previous] if previous else []
        sha = git(
            "-c",
            f"user.name={self.owner}",
            "-c",
            f"user.email={self.owner}@users.noreply.github.com",
            "commit-tree",
            tree,
            *parents,
            "-m",
            f"Review evidence for PR {self.number}",
        ).strip()
        git("push", f"--force-with-lease={self.ref}:{previous}", self.remote, f"{sha}:{self.ref}")
        return sha


def reconcile(records: list[Record], owner: str, rows: list[tuple[str, str]]) -> list[str]:
    actual = [c for c in records if c["body"].startswith(PREFIX)]
    require(len(actual) <= len(rows), "missing archive, fetch evidence before retry")
    for comment, (sha, report) in zip(actual, rows, strict=False):
        require(
            comment["user"]["login"] == owner
            and comment.get("created_at") == comment.get("updated_at")
            and comment["body"].replace("\r\n", "\n").strip() == verdict(report, sha),
            "edited, unauthorized or out-of-order v2 comment",
        )
    return [verdict(report, sha) for sha, report in rows[len(actual) :]]
