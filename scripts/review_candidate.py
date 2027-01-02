"""Bind manual testing to the reviewed tree and the locally exercised frozen build.

Since #1352 (WP1, D2/D6/D8) the build proof is content-bound: the receipt
records the head SHA (audit) plus a content digest over everything that goes
into the frozen exe (``src/``, ``installer/``, ``pyproject.toml``, ``uv.lock``,
``installer/ogp.spec``). ``candidate()`` compares the input digest instead of
the commit SHA, so a scripts/docs-only commit reuses the existing proof and an
app-code-free PR (D8) reuses it too, with the owner's manual-test waiver
recorded in the PR.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from scripts.review_history import History, needs_visual
from scripts.review_lessons import ROOT, Record, changed, commit, digest, git, require

#: Everything that goes into the frozen exe; a change to any of these
#: invalidates the build proof (#1352, D2).
BUNDLE_INPUTS = (
    "src/",
    "installer/",
    "pyproject.toml",
    "uv.lock",
    "installer/ogp.spec",
)


def input_digest(_base: str, head: str) -> str:
    """Content digest over every bundled input at ``head`` (#1352, D2).

    Hashes the sorted (mode, path, blob-sha) pairs for EVERY file under
    ``BUNDLE_INPUTS`` at the head commit — not the diff from base. This makes
    the digest an absolute content identity: two different source trees always
    produce different digests, regardless of what the base is. The ``_base``
    parameter is kept for API compatibility but does not affect the result.

    An app-code-free PR is detected separately by ``bundled_inputs_changed``.
    """
    entries = []
    listing = git("ls-tree", "-r", "-z", head, "--", *BUNDLE_INPUTS)
    for entry in listing.split("\0"):
        if not entry:
            continue
        info, path = entry.split("\t", 1)
        parts = info.split()
        if len(parts) >= 3 and parts[1] == "blob":
            entries.append(f"{parts[0]}\0{path}\0{parts[2]}")
    return digest("\n".join(sorted(entries)))


def bundled_inputs_changed(base: str, head: str) -> bool:
    """True when any bundled exe input differs between base and head (#1352, D8)."""
    paths = changed(base, head)
    return any(
        p.startswith(prefix) or p == prefix.rstrip("/")
        for p in paths
        for prefix in BUNDLE_INPUTS
    )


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


def freeze(head: str, base: str = "origin/master") -> Record:
    """Produce the only build eligible for handoff, even if an old dist is present.

    The receipt records the head SHA (audit) and the input digest over the
    bundled inputs (#1352, D2), so a later scripts-only commit can reuse it.
    """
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
    proof = {
        "head": head,
        "build": build_id(exe),
        "input_digest": input_digest(base, head),
    }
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
    current_input = input_digest(base, head)
    app_code_free = not bundled_inputs_changed(base, head)
    identity = {
        "pr": number,
        "base": base,
        "head": head,
        "review": history.previous,
        "build": build_id(exe),
        "input_digest": current_input,
    }
    proof = receipt_path("review-build.json")
    if proof.exists():
        saved = json.loads(proof.read_text(encoding="utf-8"))
        # #1352 D2/D6: the proof is content-bound. The input_digest is an
        # absolute content hash of every bundled input at the head commit.
        # Same digest → identical bundled inputs → the existing build is
        # reused even when the head SHA moved (scripts/docs-only commit).
        # Different digest → bundled inputs changed → fresh freeze required.
        saved_input = saved.get("input_digest")
        if saved_input is not None:
            require(
                saved_input == current_input,
                "bundled inputs changed since freeze: run freeze on the reviewed head",
            )
            require(
                saved.get("build") == identity["build"],
                "stale manual build: run freeze on the reviewed head",
            )
        else:
            # Legacy receipt without input_digest: fall back to SHA comparison.
            require(
                saved.get("head") == head and saved.get("build") == identity["build"],
                "stale manual build: run freeze on the reviewed head",
            )
    else:
        require(False, "no build proof: run freeze on the reviewed head")
    token = digest(json.dumps(identity, sort_keys=True))
    receipt = receipt_path("manual-candidate.json")
    if confirmation is None:
        receipt.unlink(missing_ok=True)
        # #1352 D8: an app-code-free PR reuses the existing frozen build; the
        # owner may waive manual app testing with the rationale recorded in the
        # PR. The exercise still runs to prove the bundle is alive.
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
        "app_code_free": app_code_free,
    }
