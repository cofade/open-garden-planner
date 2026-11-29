"""``scripts/run_render_tier.py`` (#1052): the phase commands, the software rule, the lock."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
import scripts.run_render_tier as runner
import yaml

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.guard
def test_the_ci_tier_is_the_render3d_matrix_plus_the_workspace_file() -> None:
    job = yaml.safe_load((REPO / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"]["render3d"]
    expected = [name for row in job["strategy"]["matrix"]["include"] for name in row["files"].split()]
    files = runner.ci_files()
    assert files == [*expected, runner.WORKSPACE_FILE]
    assert len(files) == len(set(files))
    for name in files:
        assert (REPO / name.split("::", 1)[0]).is_file(), name


@pytest.mark.guard
def test_the_full_tier_adds_every_render_file_and_no_test_twice() -> None:
    ci, full = runner.ci_files(), runner.full_files()
    assert [name for name in full if name in ci] == [name for name in ci if "::" not in name]
    on_disk = {p.relative_to(REPO).as_posix() for p in REPO.glob("tests/**/test_*_render.py")}
    assert on_disk <= set(full)
    # a render-tier file without the suffix is there too
    assert "tests/integration/test_plant_forge_flower_budget.py" in full
    assert "tests/integration/test_quick3d_lifecycle.py" in full
    # the living garden's node ID gives way to its whole file
    assert not [name for name in full if "::" in name], full
    assert len(full) == len(set(full))


@pytest.mark.parametrize("tier", ["ci", "full"])
def test_the_phase_commands(tier: str) -> None:
    files = ["a.py", "b.py"]
    planned = runner.phases(files, 3, tier, python="py")
    head = ["py", "-m", "pytest", "a.py", "b.py", "-v"]
    expected = [
        ("A parallel", [*head, "-n", "3", "--dist", "loadfile",
                        "-m", "not perf and not soak and not render_alone"]),
        ("B alone", [*head, "-n", "0", "-m", "render_alone and not perf and not soak"]),
        ("C perf", [*head, "-n", "0", "-m", "perf"]),
    ]
    if tier == "full":
        expected.append(("D soak", [*head, "-n", "0", "-m", "soak"]))
    assert planned == expected


def test_one_worker_runs_phase_a_without_workers() -> None:
    (_name, command), *_rest = runner.phases(["a.py"], 1, "ci", python="py")
    assert command[-4:] == ["-n", "0", "-m", "not perf and not soak and not render_alone"]
    assert "--dist" not in command


@pytest.mark.guard
@pytest.mark.parametrize("name", runner.SOFTWARE_VARIABLES)
def test_a_software_rasteriser_gets_one_worker(name: str, capsys: pytest.CaptureFixture[str],
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    assert runner.software_reason({}) is None
    assert runner.software_reason({name: "0"}) is None
    assert name in (runner.software_reason({name: "1"}) or "")
    for variable in runner.SOFTWARE_VARIABLES:
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setenv(name, "1")
    assert runner.main(["--workers", "4", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "1 worker, not 4" in out and name in out
    assert "--dist loadfile" not in out and " -n 4 " not in out


def test_a_dry_run_prints_the_phases_and_takes_no_lock(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    for variable in runner.SOFTWARE_VARIABLES:
        monkeypatch.delenv(variable, raising=False)
    monkeypatch.setattr(runner, "child_env", lambda environ: dict(environ, OGP_RENDER3D="1"))
    monkeypatch.setattr(runner, "lock_path", lambda: tmp_path / "never.lock")
    monkeypatch.setattr(runner, "run_phases", lambda *_a: pytest.fail("a dry run ran a phase"))
    assert runner.main(["--tier", "full", "--dry-run"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [line.split(":", 1)[0] for line in lines] == ["A parallel", "B alone", "C perf", "D soak"]
    assert all("OGP_RENDER3D=1 " in line for line in lines)
    slugs = ["a-parallel", "b-alone", "c-perf", "d-soak"]
    assert all(f" OGP_RENDER3D_PHASE={slug} " in line for line, slug in zip(lines, slugs, strict=True))
    assert "-n 3 --dist loadfile" in lines[0]
    assert not (tmp_path / "never.lock").exists()


#: A child that takes the runner's lock, says so, and holds it until killed.
_HOLDER = (
    "import os, sys, time\n"
    "from pathlib import Path\n"
    "sys.path.insert(0, sys.argv[2])\n"
    "import scripts.run_render_tier as runner\n"
    "assert runner.acquire_lock(Path(sys.argv[1])) is None\n"
    "print('held', os.getpid(), flush=True)\n"
    "time.sleep(120)\n"
)


def _hold(lock: Path) -> tuple[subprocess.Popen[str], int]:
    """The holder and the process ID it wrote (a venv's launcher may sit between the two)."""
    holder = subprocess.Popen([sys.executable, "-c", _HOLDER, str(lock), str(REPO)],
                              stdout=subprocess.PIPE, text=True)
    assert holder.stdout is not None
    said, pid = holder.stdout.readline().split()
    assert said == "held"
    return holder, int(pid)


def test_the_lock_is_one_file_in_the_users_home() -> None:
    """Not under the temp directory: two shells with different ``TEMP`` see one lock."""
    assert runner.lock_path() == Path.home() / runner.LOCK_NAME


def test_a_live_lock_exits_with_code_2(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                       monkeypatch: pytest.MonkeyPatch) -> None:
    lock = tmp_path / runner.LOCK_NAME
    holder, pid = _hold(lock)
    try:
        monkeypatch.setattr(runner, "lock_path", lambda: lock)
        monkeypatch.setattr(runner, "run_phases", lambda *_a: pytest.fail("ran beside a live run"))
        assert runner.main([]) == runner.LOCKED == 2
        assert f"render tier already runs (pid {pid}); lock file {lock}" in capsys.readouterr().out
        assert runner.acquire_lock(lock) == pid, "still held, by the same run"
    finally:
        holder.kill()
        holder.wait()
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGTERM)


def test_the_os_releases_the_lock_of_a_run_that_died(tmp_path: Path) -> None:
    """No stale-lock logic: the file stays, and the dead holder's lock is gone with it."""
    lock = tmp_path / runner.LOCK_NAME
    holder, pid = _hold(lock)
    holder.kill()
    holder.wait()
    with contextlib.suppress(OSError):   # the interpreter behind a venv launcher, too
        os.kill(pid, signal.SIGTERM)
    assert lock.exists()
    for _attempt in range(100):   # the OS drops the lock as the process is torn down
        if runner.acquire_lock(lock) is None:
            break
        time.sleep(0.1)
    else:
        pytest.fail("the dead run's lock was never released")
    try:
        assert lock.read_text(encoding="ascii") == str(os.getpid())
    finally:
        runner.release_lock(lock)
    assert lock.exists(), "release leaves the file in place"
    assert runner.acquire_lock(lock) is None, "and a released lock can be taken again"
    runner.release_lock(lock)


def test_two_takes_in_one_process_do_not_both_win(tmp_path: Path) -> None:
    lock = tmp_path / runner.LOCK_NAME
    assert runner.acquire_lock(lock) is None
    try:
        assert runner.acquire_lock(lock) == os.getpid()
    finally:
        runner.release_lock(lock)


def _junit(folder: Path, name: str, cases: list[str]) -> Path:
    """A JUnit report with one ``testcase`` per entry: "passed", "failed" or "skipped"."""
    body = []
    for index, outcome in enumerate(cases):
        inner = {"passed": "", "failed": "<failure message='x'/>",
                 "skipped": "<skipped message='y'/>"}[outcome]
        body.append(f"<testcase classname='t' name='t{index}'>{inner}</testcase>")
    failures, skipped = cases.count("failed"), cases.count("skipped")
    totals = f"tests='{len(cases)}' failures='{failures}' errors='0' skipped='{skipped}'"
    path = folder / name
    path.write_text(f"<testsuites><testsuite name='pytest' {totals}>{''.join(body)}</testsuite>"
                    "</testsuites>", encoding="utf-8")
    return path


def test_tests_that_ran_are_read_from_the_junit_report(tmp_path: Path) -> None:
    assert runner.executed(_junit(tmp_path, "a.xml", ["passed", "failed", "skipped"])) == 2
    assert runner.executed(_junit(tmp_path, "b.xml", ["skipped", "skipped"])) == 0
    assert runner.executed(tmp_path / "missing.xml") == 0
    (tmp_path / "broken.xml").write_text("<testsuites", encoding="utf-8")
    assert runner.executed(tmp_path / "broken.xml") == 0
    # an error counts as a test that ran and failed (pytest's ``tests`` includes it)
    (tmp_path / "error.xml").write_text(
        "<testsuites><testsuite name='pytest' tests='1' errors='1' failures='0' skipped='0'>"
        "<testcase classname='t' name='t0'><error message='boom'/></testcase></testsuite>"
        "</testsuites>", encoding="utf-8")
    assert runner.executed(tmp_path / "error.xml") == 1


def test_a_setup_only_run_counts_no_test(tmp_path: Path) -> None:
    """``PYTEST_ADDOPTS=--setup-only`` exits 0 with ``tests="0"`` and still writes a teardown
    ``testcase``: counting elements would have passed a phase that ran nothing."""
    report = tmp_path / "setup-only.xml"
    report.write_text(
        "<testsuites><testsuite name='pytest' tests='0' errors='0' failures='0' skipped='0'>"
        "<testcase classname='tests.t' name='test_a'/></testsuite></testsuites>", encoding="utf-8")
    assert runner.executed(report) == 0
    assert not runner.passed(0, runner.executed(report))


def test_a_phase_passes_only_with_exit_0_and_a_test_that_ran() -> None:
    assert runner.passed(0, 1)
    assert not runner.passed(5, 0), "no test collected is a failure"
    assert not runner.passed(0, 0), "every test skipped is a failure"
    assert not runner.passed(1, 10)
    assert not runner.passed(2, 3), "interrupted"


def _fake_phases(monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
                 outcomes: dict[str, tuple[int, list[str]]]) -> list[dict[str, str]]:
    """``subprocess.run`` answers each phase with an exit code and a JUnit report."""
    seen: list[dict[str, str]] = []

    def fake_run(command: list[str], **options: object) -> subprocess.CompletedProcess[str]:
        env = dict(options["env"])  # type: ignore[call-overload]
        seen.append(env)
        junit = Path(next(arg for arg in command if arg.startswith("--junitxml=")).split("=", 1)[1])
        code, cases = outcomes[env["OGP_RENDER3D_PHASE"]]
        if cases:
            _junit(junit.parent, junit.name, cases)
        return subprocess.CompletedProcess(command, code)

    monkeypatch.setattr(runner.subprocess, "run", fake_run)
    monkeypatch.setattr(runner, "lock_path", lambda: tmp_path / "run.lock")
    monkeypatch.setattr(runner, "child_env", lambda environ: dict(environ, OGP_RENDER3D="1"))
    return seen


def test_an_empty_or_all_skipped_phase_fails_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                     capsys: pytest.CaptureFixture[str]) -> None:
    outcomes = {"a-parallel": (0, ["passed"]), "b-alone": (0, ["passed"]), "c-perf": (0, ["passed"])}
    _fake_phases(monkeypatch, tmp_path, outcomes)
    assert runner.main(["--workers", "2"]) == 0
    assert "FAILED" not in capsys.readouterr().out
    outcomes["b-alone"] = (5, [])
    assert runner.main(["--workers", "2"]) == 1
    assert "B alone" in capsys.readouterr().out
    outcomes["b-alone"] = (0, ["skipped", "skipped"])
    assert runner.main(["--workers", "2"]) == 1, "a tier that skipped itself must not pass"
    outcomes["b-alone"] = (0, ["passed"])
    outcomes["c-perf"] = (1, ["failed"])
    assert runner.main(["--workers", "2"]) == 1


def test_each_phase_has_its_own_environment_and_report(tmp_path: Path,
                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OGP_RENDER3D", raising=False)
    outcomes = {slug: (0, ["passed"]) for slug in ("a-parallel", "b-alone", "c-perf", "d-soak")}
    seen = _fake_phases(monkeypatch, tmp_path, outcomes)
    assert runner.main(["--workers", "2"]) == 0
    assert [env["OGP_RENDER3D_PHASE"] for env in seen] == ["a-parallel", "b-alone", "c-perf"]
    assert all(env["OGP_RENDER3D"] == "1" for env in seen)
    seen.clear()
    assert runner.main(["--tier", "full", "--workers", "2"]) == 0
    assert [env["OGP_RENDER3D_PHASE"] for env in seen][-1] == "d-soak", "only the full tier soaks"


@pytest.mark.parametrize(("platform", "environ", "workers"), [
    ("linux", {}, 1),                                  # the render helper's own default
    ("linux", {"LIBGL_ALWAYS_SOFTWARE": "0"}, 3),      # a Linux box with a real GPU says so
    ("win32", {}, 3),
    ("win32", {"QSG_RHI_PREFER_SOFTWARE_RENDERER": "1"}, 1),
])
def test_the_worker_count_follows_the_rasteriser_the_drivers_use(
        platform: str, environ: dict[str, str], workers: int) -> None:
    env = runner.child_env(environ, platform)
    assert env["OGP_RENDER3D"] == "1"
    chosen = 1 if runner.software_reason(env) else runner.DEFAULT_WORKERS
    assert chosen == workers, (platform, environ, env)


def test_an_artifact_report_lands_in_its_phase_folder(tmp_path: Path,
                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.integration import quick3d_render_support as support

    monkeypatch.setenv("OGP_RENDER3D_ARTIFACTS", str(tmp_path))
    monkeypatch.delenv("PYTEST_XDIST_WORKER", raising=False)
    monkeypatch.delenv("OGP_RENDER3D_PHASE", raising=False)
    assert support.artifact_path("r.json") == tmp_path / "main" / "r.json", "CI's serial layout"
    paths = set()
    for phase in ("b-alone", "c-perf", "d-soak"):
        monkeypatch.setenv("OGP_RENDER3D_PHASE", phase)
        paths.add(support.artifact_path("workspace-render-measured.json"))
    assert len(paths) == 3, "three phases, three files"
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw1")
    monkeypatch.setenv("OGP_RENDER3D_PHASE", "a-parallel")
    assert support.artifact_path("r.json") == tmp_path / "a-parallel" / "gw1" / "r.json"


def test_every_phase_shares_one_qt_cache_folder_and_a_named_one_is_kept(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """#1053: one cache folder for the run, the same in every phase."""
    monkeypatch.delenv(runner.CACHE_DIR_VARIABLE, raising=False)
    outcomes = {slug: (0, ["passed"]) for slug in ("a-parallel", "b-alone", "c-perf")}
    seen = _fake_phases(monkeypatch, tmp_path, outcomes)
    assert runner.main(["--workers", "2"]) == 0
    folders = {env[runner.CACHE_DIR_VARIABLE] for env in seen}
    assert len(folders) == 1 and Path(folders.pop()).name == "qt-cache"
    seen.clear()
    monkeypatch.setenv(runner.CACHE_DIR_VARIABLE, str(tmp_path / "mine"))
    assert runner.main(["--workers", "2"]) == 0
    assert {env[runner.CACHE_DIR_VARIABLE] for env in seen} == {str(tmp_path / "mine")}


@pytest.mark.skipif(sys.platform != "win32", reason="the link is made on Windows only")
def test_the_qt_cache_location_links_to_a_folder_per_worker(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """``share_qt_cache``: unset, nothing is made (CI); set, the location is a junction into
    ``<dir>/<worker>`` that outlives the profile's removal; and a process without workers
    (phases B, C, D) continues the folder phase A's first worker wrote."""
    import shutil

    from tests.integration import quick3d_render_support as support

    monkeypatch.delenv(support.CACHE_DIR_VARIABLE, raising=False)
    support.share_qt_cache(tmp_path / "unset" / "cache")
    assert not (tmp_path / "unset").exists(), "without the variable nothing is made"
    shared = tmp_path / "shared"
    monkeypatch.setenv(support.CACHE_DIR_VARIABLE, str(shared))
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw0")
    phase_a = tmp_path / "profile-a" / "python" / "cache"
    support.share_qt_cache(phase_a)
    (phase_a / "written.bin").write_bytes(b"x")
    assert (shared / "gw0" / "written.bin").read_bytes() == b"x"
    shutil.rmtree(tmp_path / "profile-a")   # what the session profile's exit does
    assert (shared / "gw0" / "written.bin").is_file(), "removing the profile kept the cache"
    monkeypatch.delenv("PYTEST_XDIST_WORKER")
    phase_b = tmp_path / "profile-b" / "python" / "cache"
    support.share_qt_cache(phase_b)
    assert (phase_b / "written.bin").read_bytes() == b"x", "phase B starts from phase A's cache"
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw1")
    other = tmp_path / "profile-c" / "python" / "cache"
    support.share_qt_cache(other)
    assert not (other / "written.bin").exists(), "another worker writes a folder of its own"
