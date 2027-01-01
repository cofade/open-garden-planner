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


def scope(history: History, base: str, head: str) -> Record:
    start = commit(base)
    require(git("merge-base", start, head).strip() == start, "update branch to current base")
    result: Record = {}
    for role in ("3d", "senior"):
        last = history.last.get(role, {})
        source = last.get("head", start)
        paths = changed(source, head)
        if (
            role == "3d"
            and not history.visual
            and not needs_visual(changed(start, head), start, head)
        ):
            decision = "no automatic visual trigger: inspect indirect effects before excluding"
        elif not last or last["base"] != start or git("merge-base", source, head).strip() != source:
            decision = "full: initial, changed base or unrelated history"
            paths = changed(start, head)
        elif history.covered.get(role) == head:
            decision = "verified: reuse evidence on unchanged requirements"
        elif not paths:
            decision = "recheck: no valid pass for this revision"
        elif role == "3d" and not needs_visual(paths, source, head) and role in history.covered:
            decision = "inspect cumulative delta: independent nonvisual proof required for carry"
        else:
            decision = "review: test fixes, sibling paths and regressions, expand if uncertain"
        result[role] = {"source": source, "paths": paths, "decision": decision}
    result["finalization"] = "direct senior assessment required before owner handoff"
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
    with subprocess.Popen(
        [str(exe)], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
    ) as child:
        try:
            child.wait(timeout=8)
        except subprocess.TimeoutExpired:
            child.terminate()
            child.wait(timeout=30)
        else:
            raise ValueError("frozen process exited during smoke")
    subprocess.run(
        [str(exe), "--selftest"],
        check=True,
        timeout=360,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def candidate(
    history: History, number: int, base: str, head: str, exe: Path, confirmation: str | None
) -> Record:
    require(
        commit("HEAD") == head and not git("status", "--porcelain"), "need clean candidate checkout"
    )
    history.verify(head, base, final=True)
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
