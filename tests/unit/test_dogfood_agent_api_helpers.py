"""The pure helpers of ``scripts/dogfood_agent_api.py``'s toolset passes (#826).

The live run itself needs the built exe and is run by hand; these pin the parts
that decide what it prints (redaction) and what it calls a pass.
"""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
from scripts import dogfood_agent_api as harness

from open_garden_planner.agent_api.registry import TOOLSETS

_SECRET = "s3cr3t-token-value-0123456789"


def test_redact_removes_every_secret_and_any_url_token() -> None:
    text = (f"ConnectError('http://127.0.0.1:1/mcp?token={_SECRET}&toolsets=core') "
            f"and again {_SECRET}; other ?token=abcdefgh123")
    clean = harness.redact(text, [_SECRET, "", "short"])
    assert _SECRET not in clean
    assert "abcdefgh123" not in clean
    assert "toolsets=core" in clean  # only the token's value goes
    assert clean.count(harness.REDACTED) == 3


def test_redact_ignores_short_and_empty_secrets() -> None:
    assert harness.redact("a b c plan", ["", "a", "plan"]) == "a b c plan"


def test_redact_keeps_the_restore_report_readable() -> None:
    """``token=restored`` is the restore line, not a URL: it must stay as it is."""
    line = "enabled=True writes=False port=8765 token=restored"
    assert harness.redact(line, []) == line


def test_redacting_stream_counts_and_never_passes_a_secret_on() -> None:
    target = io.StringIO()
    stream = harness.RedactingStream(target)
    stream.secrets.add(_SECRET)
    stream.write("clean line\n")
    stream.write(f"leaky {_SECRET}\n")
    assert _SECRET not in target.getvalue()
    assert "clean line" in target.getvalue()
    assert stream.leaks == 1


def test_undo_delta() -> None:
    assert harness.undo_delta({"undo_depth": 2}, {"undo_depth": 3}) == 1
    assert harness.undo_delta({"undo_depth": 3}, {"undo_depth": 3}) == 0
    assert harness.undo_delta(None, {"undo_depth": 3}) is None
    assert harness.undo_delta({"undo_depth": "2"}, {"undo_depth": 3}) is None


def test_near_and_the_flip_helpers() -> None:
    assert harness.near(30.0000001, 30, 1e-3)
    assert not harness.near(None, 30)
    assert not harness.near(31, 30, 1e-3)
    assert harness.other_zoom(1.0) == 0.5
    assert harness.other_zoom(0.5) == 1.5
    assert harness.other_zoom(None) == 0.5
    assert harness.other_mode("plan") == "3d"
    assert harness.other_mode("split") == "3d"
    assert harness.other_mode("3d") == "plan"  # never Split: it saves the splitter


def test_every_toolset_has_exactly_one_pass() -> None:
    assert set(harness.TOOLSET_ORDER) == set(TOOLSETS)
    assert len(harness.TOOLSET_ORDER) == len(set(harness.TOOLSET_ORDER))
    assert set(harness.PASSES) == set(TOOLSETS)


def test_summary_fails_a_failed_missing_or_empty_pass() -> None:
    good = [("a", True, "")]
    reports = dict.fromkeys(harness.TOOLSET_ORDER, good)
    lines, ok = harness.summarise_toolsets(reports)
    assert ok and len(lines) == len(harness.TOOLSET_ORDER)
    assert all("PASS" in line for line in lines)

    _, ok = harness.summarise_toolsets({**reports, "cad": [("a", True, ""), ("b", False, "x")]})
    assert not ok
    _, ok = harness.summarise_toolsets({**reports, "files": []})
    assert not ok
    missing = dict(reports)
    del missing["view"]
    lines, ok = harness.summarise_toolsets(missing)
    assert not ok and any(line.split()[0] == "view" and "FAIL" in line for line in lines)


def test_library_verdict() -> None:
    a = json.dumps({"lists": [1, 2]}, indent=2).encode()
    b = json.dumps({"lists": [1, 2]}).encode()
    c = json.dumps({"lists": [1]}).encode()
    assert harness.library_verdict(a, a) == "identical"
    assert harness.library_verdict(a, b) == "same-content"
    assert harness.library_verdict(a, c) == "changed"
    assert harness.library_verdict(None, None) == "identical"
    assert harness.library_verdict(None, a) == "changed"
    assert harness.library_verdict(b"{", b"}") == "changed"


def test_restore_library_files_puts_the_owner_bytes_back(tmp_path: Path) -> None:
    lists = tmp_path / "plant_lists.json"
    lists.write_bytes(b'{\n  "lists": []\n}')
    backup = harness.backup_library_files(tmp_path)
    assert backup["custom_plants.json"] is None

    lists.write_bytes(b'{"lists": []}')  # a rewrite in another format
    (tmp_path / "custom_plants.json").write_text("{}", encoding="utf-8")  # a new file
    lines, ok = harness.restore_library_files(tmp_path, backup)
    assert not ok  # a file the run created is a change
    assert lists.read_bytes() == b'{\n  "lists": []\n}'
    assert not (tmp_path / "custom_plants.json").exists()
    assert any("same-content" in line for line in lines)

    lines, ok = harness.restore_library_files(tmp_path, backup)
    assert ok and all("identical" in line for line in lines)


def test_expected_toolsets_cover_the_whole_surface_snapshot() -> None:
    """Every tool of the golden surface (writes on) is in exactly one toolset, so the
    live run's per-toolset listing check covers the whole surface."""
    snapshot = json.loads(
        (Path(__file__).resolve().parents[1] / "data" / "agent_api_surface.json")
        .read_text(encoding="utf-8"))
    names = {t["name"] for t in snapshot["configurations"]["writes_on"]["tools"]}
    per_set = harness.expected_toolsets()
    assert set(per_set) == set(TOOLSETS)
    union = set().union(*per_set.values())
    assert union == names
    assert sum(len(v) for v in per_set.values()) == len(names)  # no tool in two sets


class FakeStore:
    """The four ``QSettings`` calls the backup uses, on a dict (a fake registry)."""

    def __init__(self, values: dict[str, Any]) -> None:
        self.values = dict(values)
        self.synced = 0

    def contains(self, key: str) -> bool:
        return key in self.values

    def value(self, key: str) -> Any:
        return self.values.get(key)

    def setValue(self, key: str, value: Any) -> None:
        self.values[key] = value

    def remove(self, key: str) -> None:
        self.values.pop(key, None)

    def sync(self) -> None:
        self.synced += 1


_KEYS = ("agent_api/enabled", "agent_api/writes_enabled", "agent_api/port", "recent_files",
         "appearance/show_scale_bar", "UiState/splitter_workspace")


def _owner_store() -> FakeStore:
    from PyQt6.QtCore import QByteArray

    return FakeStore({"agent_api/enabled": "true", "agent_api/writes_enabled": "false",
                      "agent_api/port": 8765, "recent_files": ["C:/a.ogp", "C:/b.ogp"],
                      "UiState/splitter_workspace": QByteArray(b"\x00\xff\x01split"),
                      "agent_api/token": "never-touched-by-the-backup"})


def test_raw_values_survive_the_json_backup() -> None:
    from PyQt6.QtCore import QByteArray

    for value in ("true", 8765, 1.5, True, None, ["a", "b"], [], harness.MISSING,
                  QByteArray(b"\x00\xff")):
        assert harness.decode_raw(json.loads(json.dumps(harness.encode_raw(value)))) == value
    with pytest.raises(TypeError):
        harness.encode_raw({"a": 1})


def test_the_raw_keys_are_the_app_keys_and_never_the_token() -> None:
    from open_garden_planner.app.settings import AppSettings

    keys = harness.raw_setting_keys()
    assert keys == _KEYS
    assert AppSettings.KEY_AGENT_API_TOKEN not in keys
    workspace = (Path(harness.REPO) / "src" / "open_garden_planner" / "ui" / "view3d"
                 / "workspace.py").read_text(encoding="utf-8")
    assert '_SPLITTER_KEY: Final = "workspace"' in workspace  # SPLITTER_SETTINGS_KEY's source


def test_repair_puts_back_every_key_and_library_file(tmp_path: Path, monkeypatch) -> None:
    owner = _owner_store()
    library = tmp_path / "appdata"
    library.mkdir()
    (library / "plant_lists.json").write_bytes(b'{"owner": true}')
    backups = tmp_path / "ogp-dogfood" / "backup"
    harness.write_backup(backups, harness.capture_raw(owner, _KEYS),
                         harness.backup_library_files(library))

    # what a run killed mid-way leaves behind
    damaged = FakeStore(owner.values)
    damaged.values.update({"agent_api/writes_enabled": "true", "agent_api/port": 51234,
                           "recent_files": [], "appearance/show_scale_bar": "false",
                           "agent_api/token": "scratch"})
    damaged.values.pop("UiState/splitter_workspace")
    (library / "plant_lists.json").write_bytes(b'{"owner": true, "DOGFOOD-x": 1}')
    (library / "custom_plants.json").write_bytes(b"{}")

    monkeypatch.setenv("TEMP", str(tmp_path))
    monkeypatch.setattr(harness, "list_processes", lambda: [{"ProcessId": 1, "Name": "x"}])
    monkeypatch.setattr(harness, "_settings_store", lambda: damaged)
    monkeypatch.setattr(harness, "_library_dir", lambda: library)
    monkeypatch.setattr(harness, "_app_settings",
                        lambda: pytest.fail("repair with a backup reset the defaults"))
    monkeypatch.setattr("sys.argv", ["dogfood_agent_api.py", "--repair"])
    assert harness.main() == 0

    expected = dict(owner.values)
    expected["agent_api/token"] = "scratch"  # the stated exception: never on disk
    assert damaged.values == expected
    assert "appearance/show_scale_bar" not in damaged.values  # absent before: removed
    assert (library / "plant_lists.json").read_bytes() == b'{"owner": true}'
    assert not (library / "custom_plants.json").exists()
    assert not backups.exists()


def test_the_backup_never_holds_the_token(tmp_path: Path) -> None:
    owner = _owner_store()
    harness.write_backup(tmp_path / "b", harness.capture_raw(owner, _KEYS), {})
    assert "never-touched-by-the-backup" not in (tmp_path / "b" / "manifest.json").read_text()


def test_an_incomplete_backup_is_only_removed(tmp_path: Path) -> None:
    store = FakeStore({"k": "v"})
    (tmp_path / "b" / "library").mkdir(parents=True)
    lines, ok = harness.restore_backup(tmp_path / "b", store, tmp_path)
    assert ok and store.values == {"k": "v"} and not (tmp_path / "b").exists()


def test_a_failed_restore_keeps_the_backup(tmp_path: Path) -> None:
    folder = tmp_path / "b"
    folder.mkdir()
    (folder / "manifest.json").write_text('{"settings": {"k": {"t": "nope"}}}', encoding="utf-8")
    lines, ok = harness.restore_backup(folder, FakeStore({}), tmp_path)
    assert not ok and folder.exists() and "kept" in lines[-1]


def _refuse_any_launch(monkeypatch) -> None:
    monkeypatch.setattr(harness, "snapshot_settings", lambda: pytest.fail("touched settings"))
    monkeypatch.setattr(harness.subprocess, "Popen", lambda *_a, **_k: pytest.fail("launched"))
    monkeypatch.setattr(harness, "write_backup", lambda *_a: pytest.fail("wrote a backup"))


def test_a_run_refuses_to_start_while_a_backup_exists(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("TEMP", str(tmp_path))
    (tmp_path / "ogp-dogfood" / "backup").mkdir(parents=True)
    monkeypatch.setattr(harness, "list_processes", lambda: [{"ProcessId": 1, "Name": "x"}])
    _refuse_any_launch(monkeypatch)
    out = io.StringIO()
    stream = harness.RedactingStream(out)
    with contextlib.redirect_stdout(stream):
        assert harness._live_run(tmp_path / "missing.exe", [stream]) == 2
    assert "--repair" in out.getvalue()


@pytest.mark.parametrize("failure", ["raise", "exit", "garbage", "empty"])
def test_the_instance_check_fails_closed(failure: str, tmp_path: Path, monkeypatch) -> None:
    def run(*_a: Any, **_k: Any) -> Any:
        if failure == "raise":
            raise OSError("no powershell")
        stdout = {"exit": "", "garbage": "not json", "empty": "[]"}[failure]
        return subprocess.CompletedProcess([], 1 if failure == "exit" else 0, stdout, "")

    monkeypatch.setattr(harness.subprocess, "run", run)
    with pytest.raises(harness.InstanceCheckError):
        harness.list_processes()
    assert harness.instance_refusal() is not None

    monkeypatch.setenv("TEMP", str(tmp_path))
    _refuse_any_launch(monkeypatch)
    monkeypatch.setattr(harness, "_settings_store", lambda: pytest.fail("repair touched settings"))
    monkeypatch.setattr(harness, "_app_settings", lambda: pytest.fail("repair touched settings"))
    monkeypatch.setattr("sys.argv", ["dogfood_agent_api.py", "--repair"])
    assert harness.main() == 2
    out = io.StringIO()
    stream = harness.RedactingStream(out)
    with contextlib.redirect_stdout(stream):
        assert harness._live_run(tmp_path / "missing.exe", [stream]) == 2


def test_a_source_run_and_the_exe_are_both_seen() -> None:
    procs = [
        {"ProcessId": 10, "Name": "python.exe",
         "CommandLine": r"C:\venv\Scripts\python.exe -m open_garden_planner"},
        {"ProcessId": 11, "Name": "OpenGardenPlanner.exe", "CommandLine": None},
        {"ProcessId": 12, "Name": "python.exe",
         "CommandLine": r"python C:\repo\src\open_garden_planner\__main__.py plan.ogp"},
        {"ProcessId": 13, "Name": "python.exe",
         "CommandLine": r"python C:\open-garden-planner\scripts\dogfood_agent_api.py"},
        {"ProcessId": 14, "Name": "python.exe", "CommandLine": "python -m pytest tests/"},
        {"ProcessId": 15, "Name": "Code.exe",
         "CommandLine": r"Code.exe c:\Users\x\VSCode\open-garden-planner"},
        {"ProcessId": 99, "Name": "python.exe", "CommandLine": "python -m open_garden_planner"},
    ]
    assert harness.ogp_processes(procs, own_pid=99) == [10, 11, 12]


def test_the_exe_named_in_an_argument_is_not_a_running_app() -> None:
    """The final run refused itself: ``--exe ...\\OpenGardenPlanner.exe`` put the exe's
    name in this script's command line and in its parent shells'."""
    exe = r"C:\Users\x\VSCode\ogp-826b\dist\OpenGardenPlanner\OpenGardenPlanner.exe"
    procs = [
        {"ProcessId": 20, "Name": "python.exe",
         "CommandLine": rf"C:\venv\Scripts\python.exe scripts/dogfood_agent_api.py --exe {exe}"},
        {"ProcessId": 21, "Name": "bash.exe",
         "CommandLine": rf'bash -c "python scripts/dogfood_agent_api.py --exe {exe}"'},
        {"ProcessId": 22, "Name": "powershell.exe",
         "CommandLine": f'powershell -Command "Start-Process {exe} -Wait"'},
    ]
    assert harness.ogp_processes(procs, own_pid=1) == []


def test_a_quoted_exe_path_with_spaces_is_the_program() -> None:
    procs = [
        {"ProcessId": 30, "Name": "launcher",
         "CommandLine": r'"C:\Program Files\Open Garden Planner\OpenGardenPlanner.exe" '
                        r'"C:\My Plans\garden.ogp"'},
        {"ProcessId": 31, "Name": "notepad.exe",
         "CommandLine": r'"C:\Windows\notepad.exe" "C:\Program Files\Open Garden '
                        r'Planner\OpenGardenPlanner.exe"'},
    ]
    assert harness.ogp_processes(procs, own_pid=1) == [30]
    assert harness.command_tokens(procs[0]["CommandLine"]) == [
        r"C:\Program Files\Open Garden Planner\OpenGardenPlanner.exe", r"C:\My Plans\garden.ogp"]


@pytest.mark.parametrize(("cmd", "expected"), [
    (r'"C:\Program Files\Python311\python.exe" -m open_garden_planner', True),
    ("python -X utf8 -m open_garden_planner.app", True),
    ("pythonw.exe -mopen_garden_planner", True),
    ("py -3.11 -m open_garden_planner", True),
    ("python -m pytest tests -m open_garden_planner", False),  # an argument of pytest
    ("python scripts/x.py -m open_garden_planner", False),  # an argument of the script
    ("python -m open_garden_planner_tools", False),
    ('python -c "import runpy; runpy.run_module(\'open_garden_planner\')"', False),
    ("code.exe -m open_garden_planner", False),  # not an interpreter
    (r"python C:\x\open_garden_planner\__main__.py", True),
    (r"python run.py C:\x\open_garden_planner\__main__.py", False),
])
def test_a_source_run_is_judged_by_its_program(cmd: str, expected: bool) -> None:
    assert harness.is_source_run(harness.command_tokens(cmd)) is expected


def test_one_process_as_a_json_object_is_still_a_list(monkeypatch) -> None:
    one = json.dumps({"ProcessId": 4, "Name": "System", "CommandLine": None})
    monkeypatch.setattr(harness.sys, "platform", "win32")
    monkeypatch.setattr(harness.subprocess, "run",
                        lambda *_a, **_k: subprocess.CompletedProcess([], 0, one, ""))
    assert harness.list_processes() == [{"ProcessId": 4, "Name": "System", "CommandLine": None}]
    assert harness.instance_refusal() is None
