"""``scripts/run_render_tier.py`` (#1052): the phase commands, the software rule, the lock."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
import scripts.run_render_tier as runner
import yaml

REPO = Path(__file__).resolve().parents[2]


def test_the_ci_tier_is_the_render3d_matrix_plus_the_workspace_file() -> None:
    job = yaml.safe_load((REPO / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"]["render3d"]
    expected = [name for row in job["strategy"]["matrix"]["include"] for name in row["files"].split()]
    files = runner.ci_files()
    assert files == [*expected, runner.WORKSPACE_FILE]
    assert len(files) == len(set(files))
    for name in files:
        assert (REPO / name.split("::", 1)[0]).is_file(), name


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
    monkeypatch.setattr(runner, "lock_path", lambda: tmp_path / "never.lock")
    monkeypatch.setattr(runner, "run_phases", lambda *_a: pytest.fail("a dry run ran a phase"))
    assert runner.main(["--tier", "full", "--dry-run"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [line.split(":", 1)[0] for line in lines] == ["A parallel", "B alone", "C perf", "D soak"]
    assert all("OGP_RENDER3D=1 " in line for line in lines)
    assert "-n 3 --dist loadfile" in lines[0]
    assert not (tmp_path / "never.lock").exists()


def test_a_stale_lock_is_removed_and_taken(tmp_path: Path) -> None:
    lock = tmp_path / runner.LOCK_NAME
    finished = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"],
                              capture_output=True, text=True, check=True)
    gone = int(finished.stdout)
    assert not runner.pid_alive(gone)
    lock.write_text(str(gone), encoding="utf-8")
    assert runner.acquire_lock(lock) is None
    assert lock.read_text(encoding="utf-8") == str(os.getpid())
    runner.release_lock(lock)
    assert not lock.exists()


def test_a_lock_without_an_id_is_young_or_stale(tmp_path: Path) -> None:
    lock = tmp_path / runner.LOCK_NAME
    lock.write_text("", encoding="utf-8")
    assert runner.acquire_lock(lock) == 0, "a run that is still writing its ID holds it"
    old = lock.stat().st_mtime - 2 * runner.YOUNG_LOCK_S
    os.utime(lock, (old, old))
    assert runner.acquire_lock(lock) is None
    runner.release_lock(lock)


def test_a_live_lock_exits_with_code_2(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                       monkeypatch: pytest.MonkeyPatch) -> None:
    lock = tmp_path / runner.LOCK_NAME
    holder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        lock.write_text(str(holder.pid), encoding="utf-8")
        monkeypatch.setattr(runner, "lock_path", lambda: lock)
        monkeypatch.setattr(runner, "run_phases", lambda *_a: pytest.fail("ran beside a live run"))
        assert runner.main([]) == runner.LOCKED == 2
        assert f"render tier already runs (pid {holder.pid})" in capsys.readouterr().out
        assert lock.read_text(encoding="utf-8") == str(holder.pid), "the other run's lock stays"
    finally:
        holder.kill()
        holder.wait()


def test_release_leaves_another_runs_lock(tmp_path: Path) -> None:
    lock = tmp_path / runner.LOCK_NAME
    lock.write_text("999999", encoding="utf-8")
    runner.release_lock(lock)
    assert lock.exists()


def test_exit_code_5_counts_as_passed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                      capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(runner, "lock_path", lambda: tmp_path / "run.lock")
    codes = {"A parallel": 0, "B alone": 5, "C perf": 5}
    monkeypatch.setattr(runner, "run_phases", lambda planned, _env: [
        (name, 1.5, codes[name]) for name, _command in planned])
    assert runner.main(["--workers", "2"]) == 0
    table = capsys.readouterr().out
    assert "B alone" in table and "FAILED" not in table
    assert not (tmp_path / "run.lock").exists(), "the lock goes with the run"
    codes["C perf"] = 1
    assert runner.main(["--workers", "2"]) == 1
    assert "C perf" in capsys.readouterr().out
    codes["C perf"] = 2   # pytest's "interrupted" is a failure, not "no tests"
    assert runner.main(["--workers", "2"]) == 1


def test_a_phase_runs_with_the_render_tier_switched_on(monkeypatch: pytest.MonkeyPatch,
                                                       tmp_path: Path) -> None:
    seen: list[dict[str, str]] = []

    def fake_run(command: list[str], **options: object) -> subprocess.CompletedProcess[str]:
        seen.append(dict(options["env"]))  # type: ignore[arg-type]
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.delenv("OGP_RENDER3D", raising=False)
    monkeypatch.setattr(runner.subprocess, "run", fake_run)
    rows = runner.run_phases(runner.phases(["a.py"], 2, "full"), dict(os.environ, OGP_RENDER3D="1"))
    assert [code for _n, _s, code in rows] == [0, 0, 0, 0]
    assert all(env["OGP_RENDER3D"] == "1" for env in seen) and len(seen) == 4
    monkeypatch.setattr(runner, "lock_path", lambda: tmp_path / "run.lock")
    seen.clear()
    assert runner.main(["--workers", "2"]) == 0
    assert len(seen) == 3 and all(env["OGP_RENDER3D"] == "1" for env in seen)


def test_a_stale_lock_another_run_already_replaced_is_left_alone(tmp_path: Path) -> None:
    """Two runs read the same dead process ID; the first replaced the lock with its own. The
    second must not delete that fresh lock (review round 1)."""
    lock = tmp_path / runner.LOCK_NAME
    lock.write_text("123456", encoding="utf-8")   # what a run finds now
    runner._remove_if_still(lock, "999999")       # what it read before: stale, but gone
    assert lock.read_text(encoding="utf-8") == "123456"
    runner._remove_if_still(lock, "123456")
    assert not lock.exists()
    assert not list(tmp_path.iterdir()), "no moved-aside file is left"
