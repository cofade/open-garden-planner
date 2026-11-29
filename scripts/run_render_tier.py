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
render-tier file. A lock file in the temp directory stops a second ``run_render_tier.py`` from
using the GPU at the same time (exit code 2); a bare ``OGP_RENDER3D=1 pytest`` does not look at
it. A software rasteriser (``QSG_RHI_PREFER_SOFTWARE_RENDERER=1``
or ``LIBGL_ALWAYS_SOFTWARE=1``) gets one worker: it shares the CPU with the workers, and CI's
Render 3D job runs it at ``-n 0`` (ADR-058).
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
from collections.abc import Sequence
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
CI_WORKFLOW = REPO / ".github" / "workflows" / "ci.yml"
WORKSPACE_FILE = "tests/integration/test_view3d_workspace_render.py"
SUPPORT = "tests.integration.quick3d_render_support"
LOCK_NAME = "ogp-render-tier.lock"
#: The exit code when another run holds the lock.
LOCKED = 2
#: pytest's exit code when the selection is empty: a phase with nothing to run passed.
NO_TESTS_COLLECTED = 5
SOFTWARE_VARIABLES = ("QSG_RHI_PREFER_SOFTWARE_RENDERER", "LIBGL_ALWAYS_SOFTWARE")
DEFAULT_WORKERS = 3
#: A lock file this young with no readable process ID is a run that is still writing it.
YOUNG_LOCK_S = 10.0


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


def software_reason(environ: dict[str, str]) -> str | None:
    """Why this run gets one worker, or None."""
    for name in SOFTWARE_VARIABLES:
        if environ.get(name) == "1":
            return f"{name}=1: a software rasteriser shares the CPU with the workers"
    return None


def phases(files: Sequence[str], workers: int, tier: str,
           python: str = sys.executable) -> list[tuple[str, list[str]]]:
    """(phase, command) for each phase of the tier."""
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


def lock_path() -> Path:
    return Path(tempfile.gettempdir()) / LOCK_NAME


def pid_alive(pid: int) -> bool:
    """Whether a process with this ID runs. Windows: ``os.kill(pid, 0)`` would SEND
    ``CTRL_C_EVENT`` (signal 0) there, so the process is opened and asked instead."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.OpenProcess.argtypes = (ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong)
        kernel32.GetExitCodeProcess.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong))
        kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
        query_limited_information, still_active = 0x1000, 259
        handle = kernel32.OpenProcess(query_limited_information, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == still_active
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def acquire_lock(path: Path) -> int | None:
    """Create the lock file with this process's ID. None: the lock is ours. Otherwise the
    ID of the run that holds it (0: a run that is still writing its ID).

    A lock left by a process that is gone is deleted, and the creation is tried once more."""
    for _attempt in range(2):
        try:
            handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                text = path.read_text(encoding="utf-8").strip()
                age = time.time() - path.stat().st_mtime
            except OSError:
                continue   # gone between the two calls: try again
            if not text.isdigit():
                if age < YOUNG_LOCK_S:
                    return 0
            elif pid_alive(int(text)):
                return int(text)
            _remove_if_still(path, text)
            continue
        with os.fdopen(handle, "w", encoding="utf-8") as lock:
            lock.write(str(os.getpid()))
        return None
    return 0


def _remove_if_still(path: Path, stale: str) -> None:
    """Delete a stale lock only if it still holds what was read: another run that found the
    same stale lock may already have replaced it with its own. (Three runs starting in the
    same instant can still race in the moment the file is set aside; one dev box, accepted.)"""
    moved = path.with_name(f"{path.name}.{os.getpid()}.stale")
    try:
        os.replace(path, moved)
    except OSError:
        return
    try:
        held = moved.read_text(encoding="utf-8").strip()
    except OSError:
        held = None
    if held == stale:
        moved.unlink(missing_ok=True)
    else:   # a live run's lock, or one that cannot be read: put it back
        with contextlib.suppress(OSError):
            os.replace(moved, path)


def release_lock(path: Path) -> None:
    """Delete the lock file if it is still this process's."""
    try:
        if path.read_text(encoding="utf-8").strip() == str(os.getpid()):
            path.unlink()
    except OSError:
        pass


def run_phases(planned: list[tuple[str, list[str]]], env: dict[str, str]
               ) -> list[tuple[str, float, int]]:
    """Run each phase (all of them, also after a failure); (phase, seconds, exit code)."""
    rows = []
    for name, command in planned:
        print(f"\n=== {name}: {subprocess.list2cmdline(command)}", flush=True)
        started = time.perf_counter()
        code = subprocess.run(command, cwd=REPO, env=env, check=False).returncode
        rows.append((name, time.perf_counter() - started, code))
    return rows


def passed(code: int) -> bool:
    return code in (0, NO_TESTS_COLLECTED)


def report(rows: list[tuple[str, float, int]]) -> str:
    lines = ["", f"{'phase':<12} {'wall time':>10} {'exit':>5}"]
    for name, seconds, code in rows:
        verdict = "" if passed(code) else "  FAILED"
        lines.append(f"{name:<12} {seconds:>9.1f}s {code:>5}{verdict}")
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
    env = dict(os.environ, OGP_RENDER3D="1")
    workers = arguments.workers
    reason = software_reason(env)
    if reason and workers > 1:
        print(f"1 worker, not {workers}: {reason}")
        workers = 1
    files = ci_files() if arguments.tier == "ci" else full_files()
    planned = phases(files, workers, arguments.tier)
    if arguments.dry_run:
        for name, command in planned:
            print(f"{name}: OGP_RENDER3D=1 {subprocess.list2cmdline(command)}")
        return 0
    path = lock_path()
    holder = acquire_lock(path)
    if holder is not None:
        print(f"render tier already runs (pid {holder}); lock file {path}")
        return LOCKED
    try:
        rows = run_phases(planned, env)
    finally:
        release_lock(path)
    print(report(rows))
    return 0 if all(passed(code) for _name, _seconds, code in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
