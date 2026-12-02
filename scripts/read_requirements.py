#!/usr/bin/env python3
"""Read linked GitHub issue requirements verbatim for senior review (#1062).

Standard-library only so it runs in any Python 3.11+ checkout or worktree
without a virtualenv. Never reads, prints, or sends any credential token.

Exit codes:
  0 — every candidate number was read, or there was no candidate number at all.
  2 — usage error (bad arguments, invalid --repo, not a git repo, unknown ref).
  3 — at least one candidate number could not be read by any route.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_REPO = "cofade/open-garden-planner"
_REPO_RE = re.compile(r"\A[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z")
_CLOSING_KW_RE = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+#(\d{1,6})\b",
    re.IGNORECASE,
)
_MENTION_RE = re.compile(r"(?<![\w&/])#(\d{1,6})\b")
_BRANCH_NUM_RE = re.compile(r"^[a-z]+/(\d{1,6})(?=[-_]|$)")
_NEXT_LINK_RE = re.compile(r'<([^>]+)>;\s*rel="next"')

RELATION_ORDER: tuple[str, ...] = (
    "closing",
    "closing-keyword",
    "requested",
    "branch-name",
    "mentioned",
)
_RELATION_RANK: dict[str, int] = {name: idx for idx, name in enumerate(RELATION_ORDER)}

NO_LINKED_ISSUE_LINE = (
    "NO LINKED ISSUE FOUND — this is allowed; review against the author's stated intent below."
)
OFFLINE_HINT = (
    "Hint: this process has no network access to GitHub. Read the issue with your "
    "harness's GitHub connector instead (Codex: github_fetch_issue), including its comments."
)


@dataclass
class IssueComment:
    author: str
    created_at: str
    body: str


@dataclass
class IssueRecord:
    number: int
    title: str
    state: str
    labels: list[str]
    url: str
    body: str
    comments: list[IssueComment]
    is_pr: bool
    route: str
    failed_routes: list[tuple[str, str]] = field(default_factory=list)
    repo: str = ""


@dataclass
class CommitEntry:
    sha7: str
    subject: str
    body: str
    raw_message: str = ""


@dataclass
class PrInfo:
    number: int
    title: str
    body: str
    is_draft: bool
    closing_issues: list[int] = field(default_factory=list)
    cross_repo_closing: list[tuple[str, int]] = field(default_factory=list)


def _gh_binary() -> str:
    found = shutil.which("gh")
    if found:
        return found
    win_default = Path(r"C:\Program Files\GitHub CLI\gh.exe")
    if win_default.is_file():
        return str(win_default)
    return "gh"


def _run_git(args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        timeout=30,
        check=False,
    )
    return subprocess.CompletedProcess(
        proc.args,
        proc.returncode,
        stdout=proc.stdout.decode("utf-8", errors="replace"),
        stderr=proc.stderr.decode("utf-8", errors="replace"),
    )


def detect_repo(cwd: Path | None = None) -> str:
    proc = _run_git(["remote", "get-url", "origin"], cwd=cwd)
    if proc.returncode != 0:
        return DEFAULT_REPO
    url = proc.stdout.strip()
    m = re.search(r"github\.com[:/]([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?$", url)
    if m and _REPO_RE.match(m.group(1)):
        return m.group(1)
    return DEFAULT_REPO


def get_git_context(
    base: str, head: str, cwd: Path | None = None
) -> tuple[str, str, list[CommitEntry]]:
    """Return ``(head_sha, branch_name, commits_oldest_first)`` or raise ``ValueError``."""
    top = _run_git(["rev-parse", "--is-inside-work-tree"], cwd=cwd)
    if top.returncode != 0 or top.stdout.strip() != "true":
        raise ValueError("not a git repository")
    head_proc = _run_git(["rev-parse", "--verify", f"{head}^{{commit}}"], cwd=cwd)
    if head_proc.returncode != 0:
        raise ValueError(f"unknown or non-commit head ref: {head}")
    base_proc = _run_git(["rev-parse", "--verify", f"{base}^{{commit}}"], cwd=cwd)
    if base_proc.returncode != 0:
        raise ValueError(f"unknown or non-commit base ref: {base}")
    branch_proc = _run_git(["rev-parse", "--abbrev-ref", head], cwd=cwd)
    branch = branch_proc.stdout.strip() if branch_proc.returncode == 0 else "HEAD"
    # When --head is a full SHA matching the checked-out HEAD, preserve the branch name.
    if branch in ("", "HEAD"):
        cur_sha = _run_git(["rev-parse", "--verify", "HEAD"], cwd=cwd)
        if cur_sha.returncode == 0 and cur_sha.stdout.strip() == head_proc.stdout.strip():
            cur_branch = _run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=cwd)
            if cur_branch.returncode == 0 and cur_branch.stdout.strip():
                branch = cur_branch.stdout.strip()

    log_proc = _run_git(
        ["log", "--reverse", "--format=%h%x1f%B%x00", f"{base}..{head}"],
        cwd=cwd,
    )
    if log_proc.returncode != 0:
        raise ValueError(f"git log failed for {base}..{head}: {log_proc.stderr.strip()}")
    commits: list[CommitEntry] = []
    for raw in log_proc.stdout.split("\x00"):
        if not raw or "\x1f" not in raw:
            continue
        sha_part, msg_raw = raw.split("\x1f", 1)
        sha7 = sha_part.strip()
        if not sha7:
            continue
        msg_lines = msg_raw.splitlines()
        subject = msg_lines[0] if msg_lines else ""
        body = "\n".join(msg_lines[1:]).lstrip("\r\n") if len(msg_lines) > 1 else ""
        commits.append(CommitEntry(sha7, subject, body, raw_message=msg_raw))
    return head_proc.stdout.strip(), branch, commits


def fetch_pr_info(pr_number: int | None, repo: str, cwd: Path | None = None) -> PrInfo | None:
    """Query ``gh pr view`` for PR metadata. Failure is non-fatal and returns ``None``."""
    cmd = [_gh_binary(), "pr", "view"]
    if pr_number is not None:
        cmd.extend([str(pr_number), "-R", repo])
    cmd.extend([
        "--json",
        "number,title,body,isDraft,url,closingIssuesReferences",
    ])
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None
    target_repo_low = repo.lower()
    pr_url = data.get("url")
    if isinstance(pr_url, str) and pr_url:
        pr_repo_m = re.search(
            r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/pull/\d+",
            pr_url,
        )
        if pr_repo_m and pr_repo_m.group(1).lower() != target_repo_low:
            # Auto-discovered PR belongs to a different repository than --repo:
            # do not consume its title/body as bare references in --repo.
            return None
    closing: list[int] = []
    cross_repo_closing: list[tuple[str, int]] = []
    for ref in data.get("closingIssuesReferences") or []:
        if not isinstance(ref, dict) or not isinstance(ref.get("number"), int):
            continue
        ref_num = ref["number"]
        ref_repo: str | None = None
        repo_obj = ref.get("repository")
        if isinstance(repo_obj, dict):
            nwo = repo_obj.get("nameWithOwner")
            if isinstance(nwo, str) and nwo:
                ref_repo = nwo
            else:
                owner = repo_obj.get("owner")
                owner_login = owner.get("login") if isinstance(owner, dict) else None
                name = repo_obj.get("name")
                if isinstance(owner_login, str) and isinstance(name, str):
                    ref_repo = f"{owner_login}/{name}"
        if ref_repo is None and isinstance(ref.get("url"), str):
            url_m = re.search(
                r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/issues/\d+",
                ref["url"],
            )
            if url_m:
                ref_repo = url_m.group(1)
        if ref_repo is not None and ref_repo.lower() != target_repo_low:
            cross_repo_closing.append((ref_repo, ref_num))
        else:
            closing.append(ref_num)
    return PrInfo(
        number=int(data["number"]),
        title=str(data.get("title") or ""),
        body=str(data.get("body") or ""),
        is_draft=bool(data.get("isDraft", False)),
        closing_issues=closing,
        cross_repo_closing=cross_repo_closing,
    )


def extract_references(text: str) -> tuple[set[int], set[int]]:
    """Extract ``(closing_keyword_numbers, mentioned_numbers)`` from *text*."""
    closing_spans: list[tuple[int, int]] = []
    closing: set[int] = set()
    for m in _CLOSING_KW_RE.finditer(text):
        closing.add(int(m.group(1)))
        closing_spans.append(m.span())
    mentioned: set[int] = set()
    for m in _MENTION_RE.finditer(text):
        pos = m.start()
        if not any(lo <= pos < hi for lo, hi in closing_spans):
            mentioned.add(int(m.group(1)))
    return closing, mentioned


def extract_branch_number(branch: str) -> int | None:
    m = _BRANCH_NUM_RE.match(branch)
    return int(m.group(1)) if m else None


def collect_candidates(
    *,
    requested: list[int],
    branch: str,
    pr: PrInfo | None,
    commits: list[CommitEntry],
) -> dict[int, list[str]]:
    """Return ``{number: sorted_relations_strongest_first}`` across all sources."""
    rels: dict[int, set[str]] = {}

    def _add(num: int, rel: str) -> None:
        rels.setdefault(num, set()).add(rel)

    for num in requested:
        _add(num, "requested")
    if pr is not None:
        for num in pr.closing_issues:
            _add(num, "closing")
        for blob in (pr.title, pr.body):
            ck, mn = extract_references(blob)
            for num in ck:
                _add(num, "closing-keyword")
            for num in mn:
                _add(num, "mentioned")
    for commit in commits:
        full_msg = f"{commit.subject}\n{commit.body}" if commit.body else commit.subject
        ck, mn = extract_references(full_msg)
        for num in ck:
            _add(num, "closing-keyword")
        for num in mn:
            _add(num, "mentioned")
    branch_num = extract_branch_number(branch)
    if branch_num is not None:
        _add(branch_num, "branch-name")

    return {
        num: sorted(names, key=lambda r: _RELATION_RANK[r])
        for num, names in sorted(rels.items())
    }


def fetch_via_gh(number: int, repo: str, *, include_comments: bool = True) -> IssueRecord:
    """Route 1: read issue through GitHub CLI without shell."""
    proc = subprocess.run(
        [
            _gh_binary(),
            "issue",
            "view",
            str(number),
            "-R",
            repo,
            "--json",
            "number,title,state,labels,body,comments,url",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
        raise RuntimeError(err)
    data = json.loads(proc.stdout)
    url = str(data.get("url") or "")
    is_pr = "/pull/" in url
    comments: list[IssueComment] = []
    if include_comments and not is_pr:
        for c in data.get("comments") or []:
            author_obj = c.get("author") or {}
            login = str(author_obj.get("login") or "unknown")
            comments.append(
                IssueComment(
                    author=login,
                    created_at=str(c.get("createdAt") or ""),
                    body=str(c.get("body") or ""),
                )
            )
    labels = [
        str(lbl.get("name") or "")
        for lbl in (data.get("labels") or [])
        if isinstance(lbl, dict) and lbl.get("name")
    ]
    return IssueRecord(
        number=int(data.get("number", number)),
        title=str(data.get("title") or ""),
        state=str(data.get("state") or ""),
        labels=labels,
        url=url,
        body=str(data.get("body") or ""),
        comments=comments,
        is_pr=is_pr,
        route="gh",
    )


def _rest_get_json(url: str) -> tuple[Any, str | None]:
    """Perform one anonymous GitHub REST GET; return ``(payload, next_url)``."""
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "ogp-read-requirements",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
        link_header = resp.headers.get("Link") or ""
        m = _NEXT_LINK_RE.search(link_header)
        next_url = m.group(1) if m else None
    return payload, next_url


def fetch_via_rest(number: int, repo: str, *, include_comments: bool = True) -> IssueRecord:
    """Route 2: anonymous GitHub REST API (no tokens)."""
    if not _REPO_RE.match(repo):
        raise ValueError(f"invalid repository: {repo!r}")
    base_url = f"https://api.github.com/repos/{repo}/issues/{int(number)}"
    data, _ = _rest_get_json(base_url)
    url = str(data.get("html_url") or "")
    is_pr = ("pull_request" in data) or ("/pull/" in url)
    comments: list[IssueComment] = []
    if include_comments and not is_pr:
        next_url: str | None = f"{base_url}/comments?per_page=100"
        while next_url:
            page, next_url = _rest_get_json(next_url)
            if isinstance(page, list):
                for c in page:
                    user = c.get("user") or {}
                    comments.append(
                        IssueComment(
                            author=str(user.get("login") or "unknown"),
                            created_at=str(c.get("created_at") or ""),
                            body=str(c.get("body") or ""),
                        )
                    )
    labels = [
        str(lbl.get("name") or "")
        for lbl in (data.get("labels") or [])
        if isinstance(lbl, dict) and lbl.get("name")
    ]
    return IssueRecord(
        number=int(data.get("number", number)),
        title=str(data.get("title") or ""),
        state=str(data.get("state") or "").upper(),
        labels=labels,
        url=url,
        body=str(data.get("body") or ""),
        comments=comments,
        is_pr=is_pr,
        route="rest",
    )


def format_relation(relations: list[str]) -> str:
    if not relations:
        return "mentioned"
    headline, *others = relations
    if not others:
        return headline
    return f"{headline} (also: {', '.join(others)})"


def render_text(
    *,
    repo: str,
    base: str,
    head: str,
    head_sha: str,
    branch: str,
    pr: PrInfo | None,
    candidates: dict[int, list[str]],
    issues: list[IssueRecord],
    referenced_prs: list[IssueRecord],
    unread: dict[int | str, list[tuple[str, str]]],
    commits: list[CommitEntry],
) -> str:
    lines: list[str] = [
        f"REQUIREMENTS for {repo}",
        f"Range: {base}..{head} ({head_sha})",
        f"Branch: {branch}",
        (
            f"Pull request: #{pr.number} ({'draft' if pr.is_draft else 'ready'})"
            if pr is not None
            else "Pull request: none found"
        ),
        "",
    ]

    def _relations_for(rec: IssueRecord) -> list[str]:
        rec_repo = rec.repo.lower() if rec.repo else repo.lower()
        if rec_repo != repo.lower():
            return ["closing"]
        return candidates.get(rec.number, [])

    for rec in issues:
        header_num = (
            f"{rec.repo}#{rec.number}"
            if rec.repo and rec.repo.lower() != repo.lower()
            else f"#{rec.number}"
        )
        lines.append(f"=== ISSUE {header_num} — {rec.title} ===")
        lines.append(f"relation: {format_relation(_relations_for(rec))}")
        lbl_text = ", ".join(rec.labels) if rec.labels else "(none)"
        lines.append(f"state: {rec.state}   labels: {lbl_text}")
        lines.append(f"url: {rec.url}")
        lines.append(f"read through: {rec.route}")
        for failed_route, failed_err in rec.failed_routes:
            lines.append(f"  failed route {failed_route}: {failed_err}")
        lines.append("--- body (verbatim) ---")
        lines.append(rec.body if rec.body else "(empty body)")
        total_c = len(rec.comments)
        for idx, c in enumerate(rec.comments, 1):
            lines.append(
                f"--- comment {idx} of {total_c} by {c.author} at {c.created_at} (verbatim) ---"
            )
            lines.append(c.body if c.body else "(empty comment)")
        lines.append(f"=== END ISSUE #{rec.number} ===")
        lines.append("")

    if pr is not None and pr.cross_repo_closing:
        refs = ", ".join(f"{r}#{n}" for r, n in pr.cross_repo_closing)
        lines.append(f"Cross-repository closing references: {refs}")
        lines.append("")

    if referenced_prs:
        sorted_prs = sorted(referenced_prs, key=lambda r: r.number)
        pr_list = ", ".join(f"#{r.number}" for r in sorted_prs)
        lines.append(f"Referenced pull requests (not requirement sources): {pr_list}")
        for pr_rec in sorted_prs:
            lines.append(f"  #{pr_rec.number} read through: {pr_rec.route}")
            for failed_route, failed_err in pr_rec.failed_routes:
                lines.append(f"    failed route {failed_route}: {failed_err}")
        lines.append("")

    for num, errors in unread.items():
        label = f"#{num}" if isinstance(num, int) else str(num)
        lines.append(f"REQUIREMENTS NOT READ: {label}")
        for route_name, err_text in errors:
            lines.append(f"  {route_name}: {err_text}")
        lines.append("")

    if not issues and not unread:
        lines.append(NO_LINKED_ISSUE_LINE)
        lines.append("")

    lines.append(
        "=== AUTHOR'S STATED INTENT (the author's claims, not requirements from an issue) ==="
    )
    if pr is not None:
        lines.append("--- pull request title and body (verbatim) ---")
        lines.append(pr.title)
        if pr.body:
            lines.append("")
            lines.append(pr.body)
    lines.append(f"--- commit messages {base}..{head} (verbatim, oldest first) ---")
    for c in commits:
        if c.raw_message:
            lines.append(f"{c.sha7} {c.raw_message}")
        else:
            lines.append(f"{c.sha7} {c.subject}")
            if c.body:
                lines.append(c.body)
    lines.append("=== END AUTHOR'S STATED INTENT ===")

    if unread:
        lines.append("")
        lines.append(OFFLINE_HINT)

    return "\n".join(lines) + "\n"


def render_json(
    *,
    repo: str,
    base: str,
    head: str,
    head_sha: str,
    branch: str,
    pr: PrInfo | None,
    candidates: dict[int, list[str]],
    issues: list[IssueRecord],
    referenced_prs: list[IssueRecord],
    unread: dict[int | str, list[tuple[str, str]]],
    commits: list[CommitEntry],
) -> str:
    payload: dict[str, Any] = {
        "repo": repo,
        "base": base,
        "head": head,
        "head_sha": head_sha,
        "branch": branch,
        "pull_request": (
            {
                "number": pr.number,
                "title": pr.title,
                "body": pr.body,
                "is_draft": pr.is_draft,
                "closing_issues": pr.closing_issues,
                "cross_repo_closing": [f"{r}#{n}" for r, n in pr.cross_repo_closing],
            }
            if pr is not None
            else None
        ),
        "issues": [
            {
                "repo": rec.repo or repo,
                "number": rec.number,
                "title": rec.title,
                "relations": (
                    ["closing"]
                    if rec.repo and rec.repo.lower() != repo.lower()
                    else candidates.get(rec.number, [])
                ),
                "state": rec.state,
                "labels": rec.labels,
                "url": rec.url,
                "route": rec.route,
                "failed_routes": [
                    {"route": r, "error": e} for r, e in rec.failed_routes
                ],
                "body": rec.body,
                "comments": [
                    {"author": c.author, "created_at": c.created_at, "body": c.body}
                    for c in rec.comments
                ],
            }
            for rec in issues
        ],
        "referenced_pull_requests": [
            r.number for r in sorted(referenced_prs, key=lambda r: r.number)
        ],
        "referenced_pull_request_routes": [
            {
                "number": r.number,
                "route": r.route,
                "failed_routes": [{"route": rn, "error": err} for rn, err in r.failed_routes],
            }
            for r in sorted(referenced_prs, key=lambda r: r.number)
        ],
        "unread": {
            str(num): [{"route": r, "error": e} for r, e in errs]
            for num, errs in unread.items()
        },
        "commits": [
            {
                "sha7": c.sha7,
                "subject": c.subject,
                "body": c.body,
                "message": c.raw_message if c.raw_message else (
                    f"{c.subject}\n\n{c.body}" if c.body else c.subject
                ),
            }
            for c in commits
        ],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Read linked GitHub issue requirements verbatim for senior review."
    )
    parser.add_argument("issues", nargs="*", metavar="ISSUE", help="Explicit issue numbers.")
    parser.add_argument("--base", default="master", help="Base ref for commit range (default: master).")
    parser.add_argument("--head", default="HEAD", help="Head ref for commit range (default: HEAD).")
    parser.add_argument("--pr", type=int, default=None, help="PR number (default: auto-detect).")
    parser.add_argument("--repo", default=None, help="Repository OWNER/NAME (default: origin remote).")
    parser.add_argument("--no-comments", action="store_true", help="Skip comment texts.")
    parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace", newline="")
    try:
        args = parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    requested: list[int] = []
    for raw in args.issues:
        cleaned = raw.lstrip("#")
        if not cleaned or not cleaned.isascii() or not cleaned.isdigit():
            print(f"error: invalid issue number: {raw!r}", file=sys.stderr)
            return 2
        try:
            requested.append(int(cleaned))
        except ValueError:
            print(f"error: invalid issue number: {raw!r}", file=sys.stderr)
            return 2

    repo = args.repo if args.repo is not None else detect_repo()
    if not _REPO_RE.fullmatch(repo) or ".." in repo.split("/"):
        print(f"error: invalid --repo value: {repo!r}", file=sys.stderr)
        return 2

    try:
        head_sha, branch, commits = get_git_context(args.base, args.head)
    except ValueError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2

    pr = fetch_pr_info(args.pr, repo)
    candidates = collect_candidates(
        requested=requested, branch=branch, pr=pr, commits=commits
    )

    issues: list[IssueRecord] = []
    referenced_prs: list[IssueRecord] = []
    unread: dict[int | str, list[tuple[str, str]]] = {}
    include_comments = not args.no_comments

    for number in candidates:
        errors: list[tuple[str, str]] = []
        record: IssueRecord | None = None
        for route_name, fetcher in (("gh", fetch_via_gh), ("rest", fetch_via_rest)):
            try:
                record = fetcher(number, repo, include_comments=include_comments)
                break
            except Exception as exc:
                errors.append((route_name, str(exc)))
        if record is None:
            unread[number] = errors
        elif record.is_pr:
            record.repo = repo
            record.failed_routes = errors
            referenced_prs.append(record)
        else:
            record.repo = repo
            record.failed_routes = errors
            issues.append(record)

    # Fetch cross-repository closing issues from their own repositories so
    # Case A never silently succeeds with an unread closing issue.
    if pr is not None:
        for ref_repo, ref_num in pr.cross_repo_closing:
            errors = []
            record = None
            for route_name, fetcher in (("gh", fetch_via_gh), ("rest", fetch_via_rest)):
                try:
                    record = fetcher(ref_num, ref_repo, include_comments=include_comments)
                    break
                except Exception as exc:
                    errors.append((route_name, str(exc)))
            if record is None:
                unread[f"{ref_repo}#{ref_num}"] = errors
            elif record.is_pr:
                record.repo = ref_repo
                record.failed_routes = errors
                referenced_prs.append(record)
            else:
                record.repo = ref_repo
                record.failed_routes = errors
                issues.append(record)

    renderer = render_json if args.format == "json" else render_text
    output = renderer(
        repo=repo,
        base=args.base,
        head=args.head,
        head_sha=head_sha,
        branch=branch,
        pr=pr,
        candidates=candidates,
        issues=issues,
        referenced_prs=referenced_prs,
        unread=unread,
        commits=commits,
    )
    sys.stdout.write(output)
    return 3 if unread else 0


if __name__ == "__main__":
    raise SystemExit(main())
