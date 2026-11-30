"""Run the 3D render tier on a developer machine with a GPU, in phases (#1052).

    venv/Scripts/python.exe scripts/run_render_tier.py [--tier ci|full] [--workers N] [--dry-run]

The render tier (``OGP_RENDER3D=1``, ``docs/08-crosscutting-concepts`` §8.10.8) starts a
driver process per module that renders frames on a real Qt platform. Serially the GPU waits
for one driver at a time. This runner splits the tier by the ``render_alone`` mark
(``tests/unit/test_render_tier_declarations.py`` holds the exact lists):

- A (parallel): the unmarked tests on ``--workers`` workers with ``--dist loadfile``. A whole
  module goes to one worker, so its module-scoped driver starts once. ``worksteal`` (the
  ``addopts`` default) hands single tests to workers, and every worker that receives a test
  of a module starts that module's driver again.
- B (alone): the ``render_alone`` tests, one at a time.
- C (perf): the ``perf`` tests, one at a time.
- D (soak): the ``soak`` tests, one at a time; only for ``--tier full``.

``--tier ci`` is CI's Render 3D file list (the ``render3d`` matrix in ``ci.yml``) plus the
default workspace file. ``--tier full`` adds every ``tests/**/*_render.py`` and every other
render-tier file. A phase passes only with exit code 0 AND at least one test that ran (passed
or failed, read from its JUnit report): an empty or all-skipped phase is a failure, not a
pass. Each phase's child gets ``OGP_RENDER3D_PHASE`` (``a-parallel`` ...), so report files under
``OGP_RENDER3D_ARTIFACTS`` land in a folder per phase. ``OGP_RENDER3D_CACHE_DIR`` (unless the
caller set it) names one folder for the run: on Windows each phase-A worker keeps Qt's shader,
pipeline and QML caches in a folder of its own there, and phases B, C and D continue the
first worker's (``quick3d_render_support.share_qt_cache``; #1053: a cold cache cost the
render driver 67 s against 21 s warm).

The lock is an OS-held lock (``msvcrt.locking`` / ``fcntl.flock``) on one file in the user's
home (``lock_path``): a second ``run_render_tier.py`` exits with code 2, and the operating
system releases the lock when the holder dies, so no stale lock can be left. The scope is one
user profile: two accounts on one machine do not see each other's lock. Killing the runner
alone (SIGKILL, ``taskkill /F`` without ``/T``) releases the lock while its pytest children
and their drivers still render: stop the whole process tree. A bare
``OGP_RENDER3D=1 pytest`` does not look at it. A software rasteriser
(``QSG_RHI_PREFER_SOFTWARE_RENDERER=1``, or ``LIBGL_ALWAYS_SOFTWARE=1``, which the render
helper sets by default on Linux) gets one worker: it shares the CPU with the workers, and
CI's Render 3D job runs it at ``-n 0`` (ADR-058).
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import os
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ElementTree
from collections.abc import Mapping, Sequence
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
CI_WORKFLOW = REPO / ".github" / "workflows" / "ci.yml"
WORKSPACE_FILE = "tests/integration/test_view3d_workspace_render.py"
SUPPORT = "tests.integration.quick3d_render_support"
LOCK_NAME = ".ogp-render-tier.lock"
#: ``quick3d_render_support.share_qt_cache``: later phases continue phase A's warm Qt cache (#1053).
CACHE_DIR_VARIABLE = "OGP_RENDER3D_CACHE_DIR"
#: The exit code when another run holds the lock.
LOCKED = 2
SOFTWARE_VARIABLES = ("QSG_RHI_PREFER_SOFTWARE_RENDERER", "LIBGL_ALWAYS_SOFTWARE")
#: Measured (#1053, RTX 4070): phase A took 681 / 417 / 276 / 272 s at 1 / 2 / 3 / 4 workers;
#: its floor is one module, so a fourth worker only adds a process on the GPU. Provisional:
#: one run per count on a shared machine; an idle-machine re-measure is owed (#1052).
DEFAULT_WORKERS = 3
#: The byte the lock holds on Windows: past the process ID written at the start of the file,
#: so another run can still read who holds it.
_LOCK_OFFSET = 1 << 20


def ci_files(workflow: Path = CI_WORKFLOW) -> list[str]:
    """The ``files`` of every ``render3d`` matrix row, in order, plus the workspace file."""
    job = yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"]["render3d"]
    files: list[str] = []
    for row in job["strategy"]["matrix"]["include"]:
        files += str(row["files"]).split()
    files.append(WORKSPACE_FILE)
    return list(dict.fromkeys(files))


def is_render_tier(source: str) -> bool:
    """A file that imports ``render_tier`` or ``render_tier_skip_reason`` from the support
    module (the rule ``test_render_tier_declarations.render_tier_files`` applies)."""
    return any(isinstance(node, ast.ImportFrom) and node.module == SUPPORT
               and {"render_tier", "render_tier_skip_reason"} & {a.name for a in node.names}
               for node in ast.walk(ast.parse(source)))


def full_files(repo: Path = REPO, workflow: Path = CI_WORKFLOW) -> list[str]:
    """``ci_files`` plus every ``tests/**/*_render.py`` and every other render-tier file.

    A node ID (``file::test``) whose file is now listed whole is dropped: pytest would
    otherwise collect that test twice."""
    files = ci_files(workflow)
    for path in sorted(repo.glob("tests/**/test_*.py")):
        name = path.relative_to(repo).as_posix()
        if path.name.endswith("_render.py") or is_render_tier(path.read_text(encoding="utf-8")):
            files.append(name)
    whole = {name for name in files if "::" not in name}
    files = [name for name in files if "::" not in name or name.split("::", 1)[0] not in whole]
    return list(dict.fromkeys(files))


def child_env(environ: Mapping[str, str], platform: str = sys.platform) -> dict[str, str]:
    """The environment of every phase: the render tier on, and the software default that
    ``quick3d_render_support.render_env`` gives every driver on Linux applied here first, so
    the worker count is chosen for the rasteriser the drivers will really use."""
    env = dict(environ, OGP_RENDER3D="1")
    if platform.startswith("linux"):
        env.setdefault("LIBGL_ALWAYS_SOFTWARE", "1")
    return env


def software_reason(environ: Mapping[str, str]) -> str | None:
    """Why this run gets one worker, or None."""
    for name in SOFTWARE_VARIABLES:
        if environ.get(name) == "1":
            return f"{name}=1: a software rasteriser shares the CPU with the workers"
    return None


def phases(files: Sequence[str], workers: int, tier: str,
           python: str = sys.executable) -> list[tuple[str, list[str]]]:
    """(phase, command) for each phase the tier schedules."""
    base = [python, "-m", "pytest", *files, "-v"]
    spread = ["-n", str(workers), "--dist", "loadfile"] if workers > 1 else ["-n", "0"]
    planned = [
        ("A parallel", [*base, *spread, "-m", "not perf and not soak and not render_alone"]),
        ("B alone", [*base, "-n", "0", "-m", "render_alone and not perf and not soak"]),
        ("C perf", [*base, "-n", "0", "-m", "perf"]),
    ]
    if tier == "full":
        planned.append(("D soak", [*base, "-n", "0", "-m", "soak"]))
    return planned


def phase_slug(name: str) -> str:
    """``"A parallel"`` -> ``"a-parallel"``: the phase's folder and report name."""
    return name.lower().replace(" ", "-")


def lock_path() -> Path:
    """One path per user, whatever the shell's temp directory is."""
    return Path.home() / LOCK_NAME


_HELD: dict[Path, int] = {}


def acquire_lock(path: Path) -> int | None:
    """Take the OS lock on ``path``. None: it is ours and stays held until ``release_lock``
    or the process ends. Otherwise the process ID the holder wrote (0 when unreadable)."""
    handle = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        if sys.platform == "win32":
            import msvcrt

            os.lseek(handle, _LOCK_OFFSET, os.SEEK_SET)
            msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        try:
            os.lseek(handle, 0, os.SEEK_SET)
            text = os.read(handle, 32).decode("ascii", "replace").strip()
        except OSError:
            text = ""
        os.close(handle)
        return int(text) if text.isdigit() else 0
    os.ftruncate(handle, 0)
    os.lseek(handle, 0, os.SEEK_SET)
    os.write(handle, str(os.getpid()).encode("ascii"))
    _HELD[path] = handle
    return None


def release_lock(path: Path) -> None:
    """Give the lock back. The file stays: it holds nothing once no process locks it."""
    handle = _HELD.pop(path, None)
    if handle is None:
        return
    if sys.platform == "win32":
        import msvcrt

        with contextlib.suppress(OSError):
            os.lseek(handle, _LOCK_OFFSET, os.SEEK_SET)
            msvcrt.locking(handle, msvcrt.LK_UNLCK, 1)
    os.close(handle)   # on POSIX closing drops the flock


def executed(report: Path) -> int:
    """Tests that ran in a JUnit report: each suite's ``tests`` minus its ``skipped`` (pytest's
    ``tests`` already counts failures and errors, which ran and failed); 0 when there is
    none. From the totals, not from ``<testcase>`` elements: ``--setup-only`` exits 0 with
    ``tests="0"`` and still writes a teardown case."""
    try:
        root = ElementTree.parse(report).getroot()  # our own pytest JUnit report
    except (OSError, ElementTree.ParseError):
        return 0
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    ran = 0
    for suite in suites:
        try:
            ran += int(suite.get("tests", "0")) - int(suite.get("skipped", "0"))
        except ValueError:
            return 0
    return max(ran, 0)


Row = tuple[str, float, int, int]


def run_phases(planned: list[tuple[str, list[str]]], env: Mapping[str, str],
               reports: Path) -> list[Row]:
    """Run each phase (all of them, also after a failure): (phase, seconds, exit code, tests
    that ran)."""
    rows = []
    for name, command in planned:
        slug = phase_slug(name)
        junit = reports / f"{slug}.xml"
        junit.unlink(missing_ok=True)
        full = [*command, f"--junitxml={junit}"]
        print(f"\n=== {name}: {subprocess.list2cmdline(full)}", flush=True)
        started = time.perf_counter()
        code = subprocess.run(full, cwd=REPO, env=dict(env, OGP_RENDER3D_PHASE=slug),
                              check=False).returncode
        rows.append((name, time.perf_counter() - started, code, executed(junit)))
    return rows


def passed(code: int, ran: int) -> bool:
    """Exit code 0 and at least one test that ran: an empty or all-skipped phase is not a
    pass (a tier that skipped itself, a marker expression that selects nothing)."""
    return code == 0 and ran >= 1


def report(rows: list[Row]) -> str:
    lines = ["", f"{'phase':<12} {'wall time':>10} {'exit':>5} {'ran':>5}"]
    for name, seconds, code, ran in rows:
        verdict = "" if passed(code, ran) else "  FAILED"
        lines.append(f"{name:<12} {seconds:>9.1f}s {code:>5} {ran:>5}{verdict}")
    lines.append(f"{'total':<12} {sum(row[1] for row in rows):>9.1f}s")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--tier", choices=("ci", "full"), default="ci")
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    parser.add_argument("--dry-run", action="store_true",
                        help="print the commands; run nothing and take no lock")
    arguments = parser.parse_args(argv)
    if arguments.workers < 1:
        parser.error("--workers must be 1 or more")
    env = child_env(os.environ)
    workers = arguments.workers
    reason = software_reason(env)
    if reason and workers > 1:
        print(f"1 worker, not {workers}: {reason}")
        workers = 1
    files = ci_files() if arguments.tier == "ci" else full_files()
    planned = phases(files, workers, arguments.tier)
    if arguments.dry_run:
        for name, command in planned:
            print(f"{name}: OGP_RENDER3D=1 OGP_RENDER3D_PHASE={phase_slug(name)} "
                  f"{subprocess.list2cmdline(command)}")
        return 0
    path = lock_path()
    holder = acquire_lock(path)
    if holder is not None:
        print(f"render tier already runs (pid {holder}); lock file {path}")
        return LOCKED
    try:
        # a driver that outlived its test may still hold a cache file: keep the report
        with tempfile.TemporaryDirectory(prefix="ogp-render-tier-",
                                         ignore_cleanup_errors=True) as folder:
            # one Qt cache for the run, a folder per worker under it (the support module
            # adds the worker); a folder the caller named is kept
            env.setdefault(CACHE_DIR_VARIABLE, str(Path(folder) / "qt-cache"))
            rows = run_phases(planned, env, Path(folder))
    finally:
        release_lock(path)
    print(report(rows))
    return 0 if all(passed(code, ran) for _name, _seconds, code, ran in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
