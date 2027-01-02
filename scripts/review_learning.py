"""Local review evidence gate. Run from a checkout with the PR's Git objects."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.request
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

if not __package__:
    # Same imports when called via python -m scripts.review_learning.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.check_pr_checks import differences
from scripts.review_archive import (
    PREFIX,
    REPO,
    Archive,
    prepare,
    reconcile,
    restore_objects,
    verdict,
)
from scripts.review_candidate import candidate, freeze, scope
from scripts.review_history import MARK, History, unpack, validate_round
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
            restore_objects(report)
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
        "author,baseRefName,headRefOid,statusCheckRollup,title,createdAt,mergedAt",
    )
    return data


def requirements_digest(number: int) -> str:
    """SR-011: content digest of the PR's closing requirements (issues + comments).

    Bound into every new event at the publication boundary and compared by
    scope(); a changed requirement body or comment escalates review scope even
    when the Git identity (head and base) is unchanged.
    """
    refs = gh(
        "pr", "view", str(number), "--repo", REPO, "--json", "closingIssuesReferences"
    ).get("closingIssuesReferences") or []
    content = [
        gh(
            "issue",
            "view",
            str(ref["number"]),
            "--repo",
            REPO,
            "--json",
            "number,title,body,comments",
        )
        for ref in refs
    ]
    return digest(json.dumps(content, sort_keys=True, ensure_ascii=False))


def comments(number: int) -> list[Record]:
    pages = gh(
        "api", "--paginate", "--slurp", f"repos/{REPO}/issues/{number}/comments?per_page=100"
    )
    return [comment for page in pages for comment in page]


def canonical_master() -> str:
    """Current master tip on the canonical remote, never a possibly stale local ref."""
    return git("ls-remote", "origin", "refs/heads/master").split()[0]


def require_current_base(number: int, base: str, head: str) -> None:
    """SR-014: refuse publication when the report base is not current canonical master."""
    require(view(number)["baseRefName"] == "master", "PR base is not master")
    start = commit(base)
    require(start == canonical_master(), "fetch current master before publishing")
    require(
        git("merge-base", start, head).strip() == start,
        "rebase onto current master before publishing",
    )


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
    data = unpack(report)[1]
    if data.get("kind") == "finalization":
        # SR-013: the legacy route enforces the same prerequisite as the compact
        # route (which verifies before replay). Record/replay itself stays
        # permissive so v1 history is read as published, never re-judged.
        require(data["role"] == "senior", "finalization requires the senior role")
        prior, _ = read_history(records, owner)
        prior.verify_implementation_anchor(head, data["base"], requirements_digest(number))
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


def archived(
    number: int, owner: str, records: list[Record], *, resume: bool = False
) -> tuple[History, set[str], list[tuple[str, str]]]:
    legacy = []
    started = False
    for row in records:
        if row["body"].startswith(PREFIX):
            started = True
        else:
            require(
                not (started and row["body"].startswith(MARKER) and row["user"]["login"] == owner),
                "legacy event after v2",
            )
            legacy.append(row)
    history, seen = read_history(legacy, owner)
    rows = Archive(number, owner).load()
    missing = reconcile(records, owner, rows)
    require(
        not missing or (resume and len(missing) == 1), "incomplete publication: retry exact input"
    )
    for _, report in rows[: len(rows) - len(missing)]:
        restore_objects(report)
        history.replay(report)
        seen.add(history.previous)
    return history, seen, rows


def compact(
    number: int, owner: str, records: list[Record], args: argparse.Namespace, raw: str
) -> Record:
    history, seen, rows = archived(number, owner, records, resume=True)
    bindings = {
        "repository": REPO,
        "pr": number,
        "requirements": requirements_digest(number),
        # SR-015: the bound base is the resolved merge-base SHA, never the
        # author's CLI string, so every event kind records an exact base.
        "base": git("merge-base", commit(args.base), commit(args.head)).strip(),
        "catalogue": catalogue(None)[0],
        "round": len(history.events) + 1,
    }
    report = prepare(raw, history, args.base, args.head, args.role, bindings=bindings)
    key = digest(report)
    if key in seen and args.command == "publish":
        require(key == history.previous and rows and rows[-1][1] == report, "stale retry")
        return {"published": key}
    data = unpack(report)[1]
    require(data["head"] == args.head and commit(args.head) == args.head, "wrong head")
    if data["kind"] in {"implementation", "finalization"}:
        validate_round(report, args.base, args.head, args.role)
        if data["kind"] == "finalization":
            require(args.role == "senior", "finalization requires senior reviewer")
            history.verify_implementation_anchor(
                args.head, data["base"], requirements_digest(number)
            )
    else:
        # SR-015: a forged round on a non-assessment event is refused before any
        # write; the only accepted off-by-one is the byte-identical retry of the
        # last archived row (record() pins assessment rounds during replay).
        expected_round = len(history.events) + 1
        require(
            data.get("round") == expected_round
            or (
                data.get("round") == len(history.events)
                and rows
                and rows[-1][1] == report
            ),
            "stale or forged round",
        )
    require(
        not (data["kind"] == "invalid" and ("original_report" in data or "report" in data)),
        "archive a sanitized reason only",
    )
    if data.get("verdict") == "blocked":
        require(data.get("reason"), "supply the blocker and next action in reason")
    history.replay(report)
    comment = verdict(report, "0" * 40)
    require(len(comment) < 65000, "shorten impact/action fields, keep all blockers")
    if args.command == "preflight":
        args.output.write_text(report, encoding="utf-8")
        return {"digest": key, "preview": comment}
    require(gh("api", "user")["login"] == owner, "only PR author can publish")
    require(view(number)["headRefOid"] == args.head, "head moved")
    # SR-014: the current-base guard reads the event's bound base, not CLI
    # metadata, so a stale author-supplied base cannot survive publication.
    require_current_base(number, data["base"], args.head)
    missing = reconcile(records, owner, rows)
    if missing:
        sha, pending = rows[-1]
        require(pending == report, "resume pending report first")
    else:
        sha = Archive(number, owner).append(report, rows[-1][0] if rows else "")
    current = comments(number)
    pending_comments = reconcile(current, owner, Archive(number, owner).load())
    if pending_comments:
        require(pending_comments == [verdict(report, sha)], "concurrent publisher, reload")
        gh(
            "api",
            f"repos/{REPO}/issues/{number}/comments",
            "--method",
            "POST",
            "--input",
            "-",
            stdin=json.dumps({"body": pending_comments[0]}),
        )
    latest, _, _ = archived(number, owner, comments(number))
    require(
        latest.previous == key and view(number)["headRefOid"] == args.head,
        "publication or head changed",
    )
    return {"published": key}


ENTITIES = {"amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'", "nbsp": " "}


def visible_text(markdown: str) -> str:
    """SR-006: rendered visible text; markup and link destinations excluded.

    Code spans keep their literal content, shortcut reference links resolve
    against the collected definitions, and numeric entities decode.
    """
    text = re.sub(r"<!--.*?-->", "", markdown, flags=re.S)
    defined = set(re.findall(r"^[ \t]*\[([^\]]+)\]:", text, flags=re.M))
    text = re.sub(r"^[ \t]*\[[^\]]+\]:[ \t]*\S.*$", "", text, flags=re.M)
    spans: list[str] = []

    def keep_span(match: re.Match[str]) -> str:
        spans.append(match.group(1))
        return f"\x00{len(spans) - 1}\x00"

    text = re.sub(r"`([^`\n]+)`", keep_span, text)
    text = re.sub(r"!\[([^\]]*)\]\((?:[^()]|\([^()]*\))*\)", r"\1", text)
    text = re.sub(r"\[([^\]]*)\]\((?:[^()]|\([^()]*\))*\)", r"\1", text)
    text = re.sub(r"\[([^\]]*)\]\[[^\]]*\]", r"\1", text)
    text = re.sub(
        r"\[([^\]]+)\]",
        lambda match: match.group(1) if match.group(1) in defined else match.group(0),
        text,
    )
    text = re.sub(r"<((?:https?|mailto):[^>]+)>", r"\1", text)

    def decode_entity_value(name: str) -> str:
        if name.lower().startswith("#x"):
            return chr(int(name[2:], 16))
        if name.startswith("#"):
            return chr(int(name[1:]))
        return ENTITIES.get(name, f"&{name};")

    # SR-006: markup is stripped before entities decode, so a decoded "#" or "*"
    # is never eaten as markup. Entities are protected during stripping exactly
    # like code spans; code-span content stays literal and never decodes.
    entities: list[str] = []

    def keep_entity(match: re.Match[str]) -> str:
        entities.append(match.group(1))
        return f"\x01{len(entities) - 1}\x01"

    text = re.sub(r"&(#x?[0-9a-fA-F]+|\w+);", keep_entity, text)
    text = re.sub(r"[*_`#>~]", "", text)

    def render_entity(match: re.Match[str]) -> str:
        return decode_entity_value(entities[int(match.group(1))])

    text = re.sub(r"\x01(\d+)\x01", render_entity, text)
    text = re.sub(r"\x00(\d+)\x00", lambda match: spans[int(match.group(1))], text)
    return " ".join(text.split())


def interval_union(events: list[Record], begin: str, end_key: str) -> float | None:
    intervals = []
    for event in events:
        if event.get(begin) and event.get(end_key):
            start = datetime.fromisoformat(event[begin])
            finish = datetime.fromisoformat(event[end_key])
            require(start.tzinfo and finish.tzinfo and finish >= start, "invalid recorded interval")
            intervals.append((start, finish))
    end = None
    seconds = 0.0
    for start, finish in sorted(intervals):
        if end is None or finish > end:
            seconds += (finish - max(start, end or start)).total_seconds()
            end = finish
    return seconds if intervals else None


def ci_intervals(history: History) -> Record:
    """SR-006: first-attempt intervals per workflow; frozen self-tests stay separate."""
    grouped = {}
    by_workflow: dict[str, list[Record]] = {}
    for head in sorted({event["head"] for event in history.events}):
        pages = gh(
            "api",
            "--paginate",
            "--slurp",
            f"repos/{REPO}/actions/runs?head_sha={head}&event=pull_request&per_page=100",
        )
        runs = [r for page in pages for r in page["workflow_runs"] if r["head_sha"] == head]
        grouped[head] = [
            {
                "url": r["html_url"],
                "workflow": r["name"],
                "attempt": r["run_attempt"],
                "event": r["event"],
                "outcome": r["conclusion"],
            }
            for r in runs
        ]
        for r in runs:
            if r["status"] == "completed" and r["run_attempt"] == 1:
                by_workflow.setdefault(r["name"], []).append(r)
    frozen = [r for name, rows in by_workflow.items() if "frozen" in name.lower() for r in rows]
    regular = [r for name, rows in by_workflow.items() if "frozen" not in name.lower() for r in rows]
    return {
        "runs": grouped,
        "first_attempt_seconds_by_workflow": {
            name: interval_union(rows, "created_at", "updated_at")
            for name, rows in sorted(by_workflow.items())
        },
        "regular_ci_union_seconds": interval_union(regular, "created_at", "updated_at"),
        "frozen_selftest_union_seconds": interval_union(frozen, "created_at", "updated_at"),
    }


def observations(history: History, records: list[Record], pr: Record) -> Record:
    counts: Counter[str] = Counter()
    clean: dict[str, str] = {}
    seen = set()
    late = set()
    status: dict[tuple[str, str], str] = {}
    heads = set()
    sample = 0
    sample_visible = 0
    for event in history.events:
        role, head = event["role"], event["head"]
        heads.add(head)
        counts["assessment_chars"] += event["report_length"]
        if "format_retries" in event:
            counts["format_retries"] += event["format_retries"]
            counts["format_retries_recorded"] += 1
        else:
            # SR-006: missing retry history is unavailable, never a measured zero.
            counts["format_retries_unavailable"] += 1
        if event["kind"] == "invalid":
            counts["invalid: " + event["reason"]] += 1
        if event["kind"] not in {"implementation", "finalization"} or "verdict" not in event:
            # SR-006: only assessment rounds contribute verdict metrics; an
            # invalid or decision event carrying a legacy verdict field counts nothing.
            continue
        comment = verdict(
            "Assessment" + MARK + "\x60\x60\x60json\n" + json.dumps(event) + "\n\x60\x60\x60",
            "0" * 40,
        )
        sample += len(comment)
        sample_visible += len(visible_text(comment))
        counts[role + "." + event["verdict"]] += 1
        for item in event["findings"]:
            identity = (role, item["id"])
            discovery = (
                identity not in seen
                or item["status"] == "reintroduced"
                and status.get(identity) != "reintroduced"
            )
            if discovery and identity not in late and item["severity"] != "P2" and role in clean:
                late.add(identity)
                counts["late.same_head" if clean[role] == head else "late.changed_head"] += 1
            seen.add(identity)
            status[identity] = item["status"]
        if event["verdict"] == "clean":
            counts.setdefault(role + ".first_clean", event["round"])
            counts[role + ".last_clean"] = event["round"]
            clean[role] = head
            late = {pair for pair in late if pair[0] != role}
    counts["heads"] = len(heads)
    counts["raw_chars"] = sum(len(c["body"]) for c in records)
    counts["visible_chars"] = sum(len(visible_text(c["body"])) for c in records)
    counts["simulated_v2_verdict_chars"] = sample
    counts["simulated_v2_verdict_visible_chars"] = sample_visible
    return {
        "category": "version sync"
        if "sync version" in pr.get("title", "").lower()
        else "visual"
        if history.visual
        else "ordinary",
        "final_coverage": history.covered.get("senior") == pr["headRefOid"]
        and history.last["senior"]["kind"] == "finalization"
        and history.last["senior"]["head"] == pr["headRefOid"]
        and history.approved.get("senior", {}).get("head") == pr["headRefOid"],
        "dispositions": dict(Counter(status.values())),
        "review_seconds": interval_union(history.events, "review_started", "review_finished"),
        "owner_handoff_seconds": interval_union(history.events, "handoff_at", "owner_confirmed_at"),
        "opened": pr.get("createdAt"),
        "merged": pr.get("mergedAt"),
        "publication_times": [r.get("created_at") for r in records if r["body"].startswith(MARKER)],
        **counts,
    }


def statistics(counts: Counter[str]) -> Record:
    result: Record = dict(counts)
    for role in ("senior", "3d"):
        for bucket in ("P0/P1", "P2"):
            key = f"{role}.{bucket}"
            total = counts[f"{key}.eligible"]
            result[f"{key}.rate"] = counts[f"{key}.first"] / total if total else None
    return result


def verify(
    pr: Record, history: History, head: str, base: str, *, final: bool, requirements: str
) -> None:
    required = json.loads((ROOT / "quality/master-protection.json").read_text(encoding="utf-8"))[
        "required_status_checks"
    ]["contexts"]
    failures = differences(pr, head, required)
    require(not failures, ", ".join(failures))
    history.verify(
        head,
        git("merge-base", commit(base), head).strip(),
        final=final,
        requirements=requirements,
    )


def format_human(command: str, result: Record) -> str:
    if command == "check":
        lessons_list = ", ".join(result["lessons"])
        return f"Catalogue: {result['catalogue']}\nLessons ({len(result['lessons'])}): {lessons_list}"
    if command == "suggest":
        lines = [
            f"Role: {result['role']}",
            f"Base: {result['base']}",
            f"Head: {result['head'] or 'working-tree'}",
            f"Catalogue: {result['catalogue']}",
            f"Suggested ({len(result['suggested'])}): {', '.join(result['suggested']) or 'none'}",
            f"Changed paths ({len(result['paths'])}):",
            *(f"  - {p}" for p in result["paths"]),
            "Behavioral index:",
            *(
                f"  - {lid} [{meta['topic']}]: {meta['trigger']} ({meta['file']})"
                for lid, meta in sorted(result["index"].items())
            ),
        ]
        return "\n".join(lines)
    if command == "validate-round":
        return f"Valid round {result['round']} (verdict: {result['verdict']})"
    if command == "publish":
        return f"Published report digest: {result['published']}"
    if command == "verify-pr":
        mode = "final" if result["final"] else "preliminary"
        return f"Verified PR head {result['verified_head']} ({mode})"
    if command == "history":
        rows = result["comments"]
        if not rows:
            return "No PR comments."
        lines = []
        for i, row in enumerate(rows, 1):
            if row.get("kind") == "assessment":
                lines.append(
                    f"--- Assessment {i} ({row['login']}, archive {row['sha'][:10]}) ---\n"
                    f"{row['body']}"
                )
            else:
                lines.append(f"--- Comment {i} ({row['login']}) ---\n{row['body']}")
        return "\n\n".join(lines)
    if command == "summary":
        lines = []
        for number, info in result["pull_requests"].items():
            lines.append(f"PR #{number} (previous: {info['previous']})")
            if "excluded" in info:
                lines.append(f"  Excluded: {info['excluded']}")
                continue
            covered = ", ".join(f"{r}={sha[:8]}" for r, sha in sorted(info["covered"].items()))
            lines.append(f"  Covered: {covered or 'none'}")
            lines.append(f"  Observations: {json.dumps(info.get('observations', {}))}")
            if "ci" in info:
                ci = info["ci"]
                lines.append(
                    "  CI first-attempt seconds by workflow: "
                    + json.dumps(ci["first_attempt_seconds_by_workflow"])
                )
                lines.append(
                    f"  Regular CI union: {ci['regular_ci_union_seconds']} s; "
                    f"frozen self-test union: {ci['frozen_selftest_union_seconds']} s"
                )
            lines.append(f"  Findings: {len(info['findings'])}")
            lines.append(f"  Pending proposals: {', '.join(info['pending']) or 'none'}")
            for role in ("senior", "3d"):
                impl = info["stats"].get(f"{role}.implementation", 0)
                fin = info["stats"].get(f"{role}.finalization", 0)
                des = info["stats"].get(f"{role}.design", 0)
                rate = info["stats"].get(f"{role}.P0/P1.rate")
                rate_str = f"{rate:.2%}" if rate is not None else "n/a"
                if impl or fin or des or rate is not None:
                    lines.append(
                        f"  {role}: design={des} impl={impl} final={fin} P0/P1-first={rate_str}"
                    )
        agg = result["aggregate"]
        lines.append("Aggregate:")
        for role in ("senior", "3d"):
            for bucket in ("P0/P1", "P2"):
                rate = agg.get(f"{role}.{bucket}.rate")
                rate_str = f"{rate:.2%}" if rate is not None else "n/a"
                lines.append(f"  {role} {bucket} first-round rate: {rate_str}")
        return "\n".join(lines)
    return json.dumps(result, indent=2, ensure_ascii=False)


def execute(args: argparse.Namespace) -> Record:
    if args.command == "freeze":
        return freeze(args.head)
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
        number = args.pr[0]
        owner = view(number)["author"]["login"]
        records = comments(number)
        _, _, rows = archived(number, owner, records)
        store = Archive(number, owner)
        entries: list[Record] = []
        row_index = 0
        for comment in records:
            body = comment["body"].replace("\r\n", "\n").strip()
            entries.append(
                {
                    "kind": "comment",
                    "login": comment["user"]["login"],
                    "created_at": comment.get("created_at"),
                    "body": comment["body"],
                }
            )
            if body.startswith(PREFIX) and row_index < len(rows):
                # SR-012: expand each compact verdict into its archived full
                # assessment in place, keeping archive SHA and event metadata.
                sha, report = rows[row_index]
                row_index += 1
                entries.append(
                    {
                        "kind": "assessment",
                        "login": owner,
                        "created_at": comment.get("created_at"),
                        "sha": sha,
                        "event": store.metadata(report),
                        "body": report,
                    }
                )
        for sha, report in rows[row_index:]:
            entries.append(
                {
                    "kind": "assessment",
                    "login": owner,
                    "created_at": None,
                    "pending": True,
                    "sha": sha,
                    "event": store.metadata(report),
                    "body": report,
                }
            )
        if args.full:
            # One chronological sequence: ordinary comments, compact verdicts and
            # full assessments interleaved by verified publication time.
            entries.sort(key=lambda row: (row["created_at"] is None, row["created_at"] or ""))
            return {"comments": entries}
        return {"comments": [row for row in entries if row["kind"] == "comment"]}
    totals: Counter[str] = Counter()
    summaries = {}
    for number in dict.fromkeys(args.pr):
        pr = view(number)
        owner = pr["author"]["login"]
        records = comments(number)
        if args.command in {"publish", "preflight"}:
            report = args.report.read_text(encoding="utf-8")
            if args.command == "preflight" or getattr(args, "compact", False):
                require(pr["headRefOid"] == args.head, "head moved")
                return compact(number, owner, records, args, report)
            require(
                not any(c["body"].startswith(PREFIX) for c in records),
                "v2 already active, use --compact",
            )
            _, data = unpack(report)
            require(data["role"] == args.role, "role mismatch")
            require(not Archive(number, owner).load(), "v2 archive already exists")
            require(pr["headRefOid"] == args.head, "PR head mismatch")
            if data["kind"] not in {"design", "invalid"}:
                require(data["head"] == args.head, "report for another head")
            # SR-014: the event's own resolved base binds publication currency
            # for every legacy event kind, never the author's CLI string.
            event_base = data.get("base")
            require(
                isinstance(event_base, str) and re.fullmatch(r"[a-f0-9]{40}", event_base),
                "legacy event needs a resolved full-SHA base",
            )
            if data["kind"] in {"implementation", "finalization"}:
                validate_round(report, event_base, args.head, args.role)
            require_current_base(number, event_base, args.head)
            publish(number, owner, args.head, report, records)
            return {"published": digest(report.strip())}
        history, seen, _ = archived(number, owner, records)
        if args.command == "scope":
            return scope(history, args.base, args.head, requirements_digest(number))
        if args.command in {"handoff", "confirm"}:
            start = commit(args.base)
            require(start == canonical_master(), "fetch current master")
            require(git("merge-base", start, args.head).strip() == start, "rebase onto master")
            requirements = requirements_digest(number)
            verify(pr, history, args.head, start, final=True, requirements=requirements)
            result = candidate(
                history,
                number,
                start,
                args.head,
                args.exe,
                getattr(args, "approval", None),
                requirements,
            )
            fresh, _, _ = archived(number, owner, comments(number))
            require(fresh.previous == history.previous, "evidence changed")
            verify(view(number), fresh, args.head, start, final=True, requirements=requirements)
            require(
                start == canonical_master() and commit("HEAD") == args.head,
                "base or checkout moved during verification",
            )
            return result
        if args.command == "verify-pr":
            require(commit(args.head) == args.head, "full head required")
            verify(
                pr,
                history,
                args.head,
                args.base,
                final=not args.preliminary,
                requirements=requirements_digest(number),
            )
            require(view(number)["headRefOid"] == args.head, "PR head moved")
            return {"verified_head": args.head, "final": not args.preliminary}
        if seen:
            counts = history.metrics()
            totals.update(counts)
            summaries[number] = {
                "previous": history.previous,
                "stats": statistics(counts),
                "observations": observations(history, records, pr),
                **({"ci": ci_intervals(history)} if getattr(args, "ci", False) else {}),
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
        "freeze",
        "handoff",
        "confirm",
        "scope",
        "preflight",
        "check",
        "suggest",
        "validate-round",
        "publish",
        "verify-pr",
        "summary",
        "history",
    ):
        sub = commands.add_parser(name)
        if name == "freeze":
            sub.add_argument("--head", required=True)
        sub.add_argument("--json", action="store_true", help="machine-readable JSON")
        if name in {
            "handoff",
            "confirm",
            "scope",
            "preflight",
            "suggest",
            "validate-round",
            "publish",
            "verify-pr",
        }:
            sub.add_argument("--base", default="origin/master")
            sub.add_argument("--head", required=name != "suggest")
        if name in {"preflight", "suggest", "validate-round", "publish"}:
            sub.add_argument("--role", required=True, choices=ROLES)
        if name in {"preflight", "publish", "validate-round"}:
            sub.add_argument("--report", type=Path, required=True)
        if name in {
            "handoff",
            "confirm",
            "scope",
            "preflight",
            "publish",
            "verify-pr",
            "summary",
            "history",
        }:
            sub.add_argument("--pr", nargs="+" if name == "summary" else 1, type=int, required=True)
        if name == "summary":
            sub.add_argument(
                "--ci", action="store_true", help="include Actions runs per recorded head"
            )
        if name == "history":
            sub.add_argument("--full", action="store_true")
        if name == "publish":
            publication = sub.add_mutually_exclusive_group()
            publication.add_argument(
                "--compact",
                action="store_true",
                default=True,
                help="publish v2 canonical preflight output (default)",
            )
            publication.add_argument(
                "--legacy",
                action="store_false",
                dest="compact",
                help="finish an existing v1 draft before migration",
            )
        if name == "preflight":
            sub.add_argument("--output", type=Path, required=True)
        if name in {"handoff", "confirm"}:
            sub.add_argument(
                "--exe", type=Path, default=ROOT / "dist/OpenGardenPlanner/OpenGardenPlanner.exe"
            )
        if name == "confirm":
            sub.add_argument(
                "--approval", required=True, help="candidate token after owner approval"
            )
        if name == "verify-pr":
            sub.add_argument("--preliminary", action="store_true", help="before owner handoff only")
    args = parser.parse_args()
    try:
        result = execute(args)
        if args.json:
            print(json.dumps(result, ensure_ascii=False))
        else:
            print(format_human(args.command, result))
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
