"""Bind manual testing to the reviewed tree and the locally exercised frozen build."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from scripts.review_history import History, needs_visual
from scripts.review_lessons import Record, changed, commit, digest, git, require


def scope(history: History, base: str, head: str, requirements: str | None = None) -> Record:
    start = commit(base)
    require(git("merge-base", start, head).strip() == start, "update branch to current base")
    result: Record = {}
    for role in ("3d", "senior"):
        # SR-011: only a clean verified round anchors the cumulative delta.
        # Blocked, changes or invalid history never narrows the review scope.
        anchor = history.clean.get(role)
        source = anchor["head"] if anchor else start
        if anchor and (
            anchor["base"] != start or git("merge-base", source, head).strip() != source
        ):
            source = start
        paths = changed(source, head)
        if (
            role == "3d"
            and not history.visual
            and not needs_visual(changed(start, head), start, head)
        ):
            decision = "no automatic visual trigger: inspect indirect effects before excluding"
        elif source == start:
            decision = "full: no clean anchor, changed base or unrelated history"
            paths = changed(start, head)
        elif history.covered.get(role) == head:
            # SR-011: verified reuse needs unchanged requirements as well as
            # unchanged Git identity; a changed or unbound requirements digest
            # escalates to the full delta on the same head.
            if (
                requirements is not None
                and anchor is not None
                and anchor.get("requirements") == requirements
            ):
                decision = "verified: reuse evidence on unchanged requirements"
            else:
                decision = "review: requirements changed or unbound since the clean anchor"
                source = start
                paths = changed(start, head)
        elif not paths:
            decision = "recheck: no valid pass for this revision"
        elif role == "3d" and not needs_visual(paths, source, head) and role in history.covered:
            decision = "inspect cumulative delta: independent nonvisual proof required for carry"
        else:
            decision = "review: test fixes, sibling paths and regressions, expand if uncertain"
        result[role] = {"source": source, "paths": paths, "decision": decision}
    result["finalization"] = "direct senior assessment required before owner handoff"
    result["requirements"] = requirements
    return result


def build_id(exe: Path) -> str:
    # The onedir build ships code, QML, shaders and resources beside the launcher.
    manifest = {}
    files = [exe, *(exe.parent / "_internal").rglob("*")]
    for path in files:
        if path.is_dir():
            continue
        with path.open("rb") as stream:
            manifest[path.relative_to(exe.parent).as_posix()] = hashlib.file_digest(
                stream, "sha256"
            ).hexdigest()
    return digest(json.dumps(manifest, sort_keys=True))


def receipt_path(name: str) -> Path:
    return Path(git("rev-parse", "--absolute-git-dir").strip()) / name


def freeze(head: str) -> Record:
    """Produce the only build eligible for handoff, even if an old dist is present."""
    from scripts.review_lessons import ROOT

    require(
        commit("HEAD") == head and not git("status", "--porcelain"), "need clean build checkout"
    )
    receipt = receipt_path("review-build.json")
    receipt.unlink(missing_ok=True)
    subprocess.run(
        [sys.executable, "-m", "installer.build_environment", "--strict"],
        cwd=ROOT,
        check=True,
        stdout=sys.stderr,
    )
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", "installer/ogp.spec", "--clean", "--noconfirm"],
        cwd=ROOT,
        check=True,
        stdout=sys.stderr,
        env={**os.environ, "PYINSTALLER_CONFIG_DIR": str(ROOT / "build/pyinstaller-cache")},
    )
    exe = ROOT / "dist/OpenGardenPlanner/OpenGardenPlanner.exe"
    proof = {"head": head, "build": build_id(exe)}
    require(
        commit("HEAD") == head and not git("status", "--porcelain"), "checkout changed during build"
    )
    receipt.write_text(json.dumps(proof), encoding="utf-8")
    return proof


def exercise(exe: Path) -> None:
    """Run both frozen checks through the canonical no-inherited-handle launch (#291).

    Start-Process uses ShellExecute, so the GUI-subsystem exe inherits no stdout
    handle; a subprocess pipe would hand it one and mask the #291 class of Agent
    API failure. The script text mirrors frozen-selftest.yml and release.yml.
    """
    from scripts.review_lessons import ROOT

    quoted = str(exe).replace("'", "''")
    script = receipt_path("review-exercise.ps1")
    script.write_text(
        "$ErrorActionPreference = 'Stop'\n"
        f"$exe = '{quoted}'\n"
        "$p = Start-Process -FilePath $exe -PassThru\n"
        "Start-Sleep -Seconds 8\n"
        "if ($p.HasExited) { exit $p.ExitCode } else { Stop-Process -Id $p.Id; exit 124 }\n",
        encoding="utf-8",
    )
    smoke = subprocess.run(["powershell", "-NoProfile", "-File", str(script)], cwd=ROOT)
    require(smoke.returncode == 124, f"frozen smoke exit {smoke.returncode}, expected 124")
    script.write_text(
        "$ErrorActionPreference = 'Stop'\n"
        f"$exe = '{quoted}'\n"
        "if (-not (Test-Path -LiteralPath $exe)) { exit 1 }\n"
        "$p = Start-Process -FilePath $exe -ArgumentList '--selftest' -Wait -PassThru\n"
        "exit $p.ExitCode\n",
        encoding="utf-8",
    )
    selftest = subprocess.run(
        ["powershell", "-NoProfile", "-File", str(script)],
        cwd=ROOT,
        timeout=360,
        env={**os.environ, "OGP_SELFTEST_LOG": str(receipt_path("review-selftest.log"))},
    )
    require(selftest.returncode == 0, f"frozen selftest exit {selftest.returncode}, expected 0")


def candidate(
    history: History,
    number: int,
    base: str,
    head: str,
    exe: Path,
    confirmation: str | None,
    requirements: str,
) -> Record:
    require(
        commit("HEAD") == head and not git("status", "--porcelain"), "need clean candidate checkout"
    )
    history.verify(head, base, final=True, requirements=requirements)
    identity = {
        "pr": number,
        "base": base,
        "head": head,
        "review": history.previous,
        "build": build_id(exe),
    }
    proof = receipt_path("review-build.json")
    require(
        proof.exists()
        and json.loads(proof.read_text(encoding="utf-8"))
        == {"head": head, "build": identity["build"]},
        "stale manual build: run freeze on the reviewed head",
    )
    token = digest(json.dumps(identity, sort_keys=True))
    receipt = receipt_path("manual-candidate.json")
    if confirmation is None:
        receipt.unlink(missing_ok=True)
        exercise(exe)
        require(build_id(exe) == identity["build"], "build changed during verification")
        receipt.write_text(json.dumps(identity), encoding="utf-8")
    else:
        require(
            receipt.exists()
            and json.loads(receipt.read_text(encoding="utf-8")) == identity
            and confirmation == token,
            "stale manual approval or build, repeat handoff",
        )
    return {
        **identity,
        "candidate": token,
        "stage": "handoff" if confirmation is None else "confirmed",
    }
