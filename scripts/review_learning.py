"""Local review evidence gate. Run from a checkout with the PR's Git objects."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any

if not __package__:
    # Same imports when called via python -m scripts.review_learning.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.check_pr_checks import differences
from scripts.review_history import History, unpack, validate_round
from scripts.review_lessons import (
    ROLES,
    ROOT,
    Record,
    catalogue,
    commit,
    digest,
    git,
    require,
    suggest,
)

REPO = "cofade/open-garden-planner"
MARKER = "<!-- ogp-review-"
PART = re.compile(r"<!-- ogp-review-v1 ([a-f0-9]{64}) (\d+)/(\d+) -->\n")
LIMIT = 30000


def parts(report: str) -> list[str]:
    """The ID covers the entire report. Preserve whitespace across GitHub boundaries."""
    report = report.replace("\r\n", "\n").strip()
    chunks = [report[i : i + LIMIT] for i in range(0, len(report), LIMIT)]
    require(chunks, "empty report")
    return [
        f"{MARKER}v1 {digest(report)} {i}/{len(chunks)} -->\n{chunk}\n<!-- /ogp-review -->"
        for i, chunk in enumerate(chunks, 1)
    ]


def read_history(comments: list[Record], owner: str) -> tuple[History, set[str]]:
    history = History()
    seen: set[str] = set()
    chunks: list[str] = []
    for comment in comments:
        text = comment["body"].replace("\r\n", "\n").strip()
        if not text.startswith(MARKER) or comment["user"]["login"] != owner:
            continue
        match = PART.match(text)
        require(match and text.endswith("\n<!-- /ogp-review -->"), "malformed review comment")
        require(comment.get("created_at") == comment.get("updated_at"), "edited review comment")
        assert match
        chunks.append(text)
        require(int(match[2]) == len(chunks), "missing or duplicate part")
        if match[2] == match[3]:
            report = "".join(chunk.split("\n", 1)[1].rsplit("\n", 1)[0] for chunk in chunks)
            require(parts(report) == chunks and match[1] not in seen, "edited or duplicate report")
            history.replay(report)
            seen.add(match[1])
            chunks = []
    require(not chunks, "incomplete multipart report")
    return history, seen


def gh(*args: str, stdin: str | None = None) -> Any:
    return json.loads(
        subprocess.run(
            ["gh", *args],
            input=stdin,
            encoding="utf-8",
            check=True,
            capture_output=True,
            timeout=120,
        ).stdout
    )


def view(number: int) -> Record:
    data: Record = gh(
        "pr",
        "view",
        str(number),
        "--repo",
        REPO,
        "--json",
        "author,baseRefName,headRefOid,statusCheckRollup",
    )
    return data


def comments(number: int) -> list[Record]:
    pages = gh(
        "api", "--paginate", "--slurp", f"repos/{REPO}/issues/{number}/comments?per_page=100"
    )
    return [comment for page in pages for comment in page]


def history_text(number: int) -> list[Record]:
    """Read-only reviewers can have network access without a gh login."""
    try:
        return comments(number)
    except (OSError, subprocess.SubprocessError):
        rows = []
        page = 1
        while True:
            url = f"https://api.github.com/repos/{REPO}/issues/{number}/comments?per_page=100&page={page}"
            with urllib.request.urlopen(url, timeout=30) as response:
                batch = json.load(response)
            require(isinstance(batch, list), "invalid comments response")
            rows.extend(batch)
            if len(batch) < 100:
                return rows
            page += 1


def publish(number: int, owner: str, head: str, report: str, records: list[Record]) -> None:
    require(gh("api", "user")["login"] == owner, "only the PR author can publish review records")
    chunks = parts(report)
    # Resume a partial publication only when the exact prefix is already present.
    present = [
        c["body"].replace("\r\n", "\n").strip()
        for c in records
        if c["user"]["login"] == owner and c["body"].startswith(MARKER)
    ]
    count = sum(chunk in present for chunk in chunks)
    if count < len(chunks):
        require(not count or present[-count:] == chunks[:count], "inconsistent publication")
        simulated = records + [{"body": c, "user": {"login": owner}} for c in chunks[count:]]
        read_history(simulated, owner)
        require(view(number)["headRefOid"] == head, "head changed before publication")
        for chunk in chunks[count:]:
            gh(
                "api",
                f"repos/{REPO}/issues/{number}/comments",
                "--method",
                "POST",
                "--input",
                "-",
                stdin=json.dumps({"body": chunk}),
            )
    _, seen = read_history(comments(number), owner)
    require(digest(report.strip()) in seen, "publication incomplete")


def statistics(counts: Counter[str]) -> Record:
    result: Record = dict(counts)
    for role in ("senior", "3d"):
        for bucket in ("P0/P1", "P2"):
            key = f"{role}.{bucket}"
            total = counts[f"{key}.eligible"]
            result[f"{key}.rate"] = counts[f"{key}.first"] / total if total else None
    return result


def verify(pr: Record, history: History, head: str, base: str, *, final: bool) -> None:
    required = json.loads((ROOT / "quality/master-protection.json").read_text(encoding="utf-8"))[
        "required_status_checks"
    ]["contexts"]
    failures = differences(pr, head, required)
    require(not failures, ", ".join(failures))
    history.verify(head, git("merge-base", commit(base), head).strip(), final=final)


def execute(args: argparse.Namespace) -> Record:
    if args.command == "check":
        version, lessons = catalogue(None)
        return {"catalogue": version, "lessons": sorted(lessons)}
    if args.command == "suggest":
        require(args.head or args.role in {"author", "creator"}, "reviewers need --head")
        return suggest(args.base, args.head, args.role)
    if args.command == "validate-round":
        report = args.report.read_text(encoding="utf-8")
        data = validate_round(report, args.base, args.head, args.role)
        return {"valid": True, "verdict": data["verdict"], "round": data["round"]}
    if args.command == "history":
        return {
            "comments": [
                {"login": c["user"]["login"], "body": c["body"]} for c in history_text(args.pr[0])
            ]
        }
    totals: Counter[str] = Counter()
    summaries = {}
    for number in dict.fromkeys(args.pr):
        pr = view(number)
        owner = pr["author"]["login"]
        records = comments(number)
        if args.command == "publish":
            report = args.report.read_text(encoding="utf-8")
            _, data = unpack(report)
            require(pr["headRefOid"] == args.head, "PR head mismatch")
            if data["kind"] not in {"design", "invalid"}:
                require(data["head"] == args.head, "report for another head")
            if data["kind"] in {"implementation", "finalization"}:
                validate_round(report, args.base, args.head, args.role)
            publish(number, owner, args.head, report, records)
            return {"published": digest(report.strip())}
        history, seen = read_history(records, owner)
        if args.command == "verify-pr":
            require(commit(args.head) == args.head, "full head required")
            verify(pr, history, args.head, args.base, final=not args.preliminary)
            require(view(number)["headRefOid"] == args.head, "PR head moved")
            return {"verified_head": args.head, "final": not args.preliminary}
        if seen:
            counts = history.metrics()
            totals.update(counts)
            summaries[number] = {
                "previous": history.previous,
                "stats": statistics(counts),
                "covered": history.covered,
                "findings": history.findings,
                "pending": [k for k, p in history.proposals.items() if "decision" not in p],
            }
        else:
            summaries[number] = {"excluded": "No v1 review history", "previous": "first"}
    return {"pull_requests": summaries, "aggregate": statistics(totals)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in (
        "check",
        "suggest",
        "validate-round",
        "publish",
        "verify-pr",
        "summary",
        "history",
    ):
        sub = commands.add_parser(name)
        sub.add_argument("--json", action="store_true", help="compact JSON")
        if name in {"suggest", "validate-round", "publish", "verify-pr"}:
            sub.add_argument("--base", default="origin/master")
            sub.add_argument("--head", required=name != "suggest")
        if name in {"suggest", "validate-round", "publish"}:
            sub.add_argument("--role", required=True, choices=ROLES)
        if name in {"publish", "validate-round"}:
            sub.add_argument("--report", type=Path, required=True)
        if name in {"publish", "verify-pr", "summary", "history"}:
            sub.add_argument("--pr", nargs="+" if name == "summary" else 1, type=int, required=True)
        if name == "verify-pr":
            sub.add_argument("--preliminary", action="store_true", help="before owner handoff only")
    args = parser.parse_args()
    try:
        result = execute(args)
        print(json.dumps(result, indent=None if args.json else 2, ensure_ascii=False))
        return 0
    except (
        OSError,
        KeyError,
        TypeError,
        ValueError,
        IndexError,
        AttributeError,
        subprocess.SubprocessError,
    ) as error:
        print(f"Review verification failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
