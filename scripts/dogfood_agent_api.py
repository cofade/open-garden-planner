"""Dogfood harness: drive the live Agent API from OUTSIDE the app process.

Why this exists
---------------
``tests/integration/test_agent_api_*.py`` start a real ``AgentApiServer`` but
inside the test process, with providers the test supplies. That covers the
transport and the domain logic, and it cannot cover three things:

* the **frozen exe** (PyInstaller hidden imports, resources, the windowed-exe
  ``sys.stdout is None`` condition of #291),
* the **real** provider wiring in ``application.py``,
* a **real MCP client's** own quirks.

This script launches the built exe, connects with the same ``mcp``
streamable-HTTP client a real harness uses, and drives the tools end to end.
The ``--emit-sample`` content-copy shortcut needs no exe, settings or server.

What it drives (#826): the succession tools in depth, then one end-to-end pass
per toolset (core, cad, garden, library, settings, view, files), each on its own
session so one failure never hides the rest. A plan write must be exactly one
undo step and its undo must restore the earlier read exactly; a library write is
cleaned up by deleting what the pass created (``DOGFOOD-`` names); a setting is
flipped, read back and set back; files and the 3D photo go into a temp folder.
It first checks that ``?toolsets=<name>`` lists, for each toolset, exactly the
tools this checkout's registry declares, which also proves the exe is current.

    venv/Scripts/python.exe scripts/dogfood_agent_api.py            # drive the tools
    venv/Scripts/python.exe scripts/dogfood_agent_api.py --repair   # undo a killed run

It requires no credentials and no network: the token is generated locally and
the server is loopback-only.

MUTATION TESTING IT (read this before trusting a "PASS")
--------------------------------------------------------
This script exercises the **built exe**, so it is only sensitive to source you
have actually rebuilt. Mutating ``src/`` and re-running it proves nothing: the
four mutations tried that way all "survived" purely because the exe still held
the old code. Verified: with a PyInstaller rebuild, mutating the stored dates is
caught immediately by the ``stored dates match`` check.

To mutation-test it, rebuild between mutations:

    # mutate src/...
    venv/Scripts/python.exe -m PyInstaller installer/ogp.spec --noconfirm
    venv/Scripts/python.exe scripts/dogfood_agent_api.py   # expect DOGFOOD: FAIL
    # restore src/... and rebuild before the next one

SAFETY
------
It temporarily enables Agent API writes and points the app at a scratch
``.ogp`` in a temp directory, and the passes change a few more things of the
owner's. What it changes, and how each is put back:

* **Settings keys** (``raw_setting_keys()``): the Agent API enabled/writes/port
  switches, the recent-plans list (the files pass empties it), the setting the
  settings pass flips (``show_scale_bar``) and the workspace splitter key. The
  view pass never enters Split, so the app has no reason to write the splitter;
  the key is backed up anyway. Each is captured in its STORED form (present or
  absent) and written back that way, so the registry key hashes the same.
* **The Agent API token**: regenerated for the run, put back from memory.
* **Library files** (``plant_lists.json``, ``custom_plants.json``): the library
  pass deletes what it creates (``DOGFOOD-`` names); the bytes are put back too.

Before the exe starts, everything except the token is written to an on-disk
backup in the script's own per-user folder, ``%LOCALAPPDATA%/ogp-dogfood/backup``
(not ``%TEMP%``, which Storage Sense may empty; ``--repair`` still reads a backup
an earlier version left in ``%TEMP%/ogp-dogfood/backup``). As the run goes, it
journals the values it stores itself (``run_values.json``). A run removes the
backup only after it has read the settings and files back and found them
restored. ``restore_settings()``
never raises: an earlier version raised *inside* restore (the token is a
read-only property), which left ``writes_enabled`` on and a scratch port.

It refuses to start (and ``--repair`` refuses to run) while Open Garden Planner
is running, and when the running processes cannot be listed (fail closed): a
running app could write the same settings and files. A process counts by the
PROGRAM it runs, never by an argument: the exe (image name or first token), an
installed ``open-garden-planner`` script, or Python running the app's entry module
(``-m open_garden_planner``, also with combined flags such as ``-um`` or under a
debugpy launcher) or its ``__main__.py``. The gap: Windows gives no command line
for a process this user cannot read, such as an elevated one, so an elevated
SOURCE run is not seen (an elevated exe still is, by its image name). It also refuses while a backup exists, so a second
run never backs up a damaged state over the owner's.

A hard kill (Ctrl-C at the wrong moment, machine shutdown) skips the restore
and leaves the backup. Run this with ``--repair``: it puts back every backed-up
settings key and library file and removes the backup. A backup can be old by
then, so ``--repair`` first compares: a library file or key that differs from the
backup in a way the run cannot explain (the last value the run journalled for the
key, its scratch plans in the recent list, the plant lists it journalled by exact
name) is the owner's newer work, and ``--repair`` names it and refuses unless
``--force``. A legacy backup (an earlier version's, without the journal) ALWAYS
needs ``--force``: nothing in it tells the run's changes from the owner's. Before it overwrites
anything it copies the live keys and files to ``ogp-dogfood/replaced-<time>/``
and prints where. Without a backup, ``--repair`` resets the documented defaults
and reports ``DOGFOOD-`` lists an older run left; ``--remove-dogfood-lists``
deletes them (the file is copied aside first). **The one exception is
the token**: it is a secret and is never written to disk, so after a hard kill
the app keeps the run's scratch token; regenerate it in Preferences (and give
the new one to your MCP clients).

Every line it prints goes through ``redact()``: the write token rides the
connect URL, so neither it nor the owner's own token may reach the output. The
app itself is launched with this script's own handles (the windowed-exe stdout
condition of #291 is part of what runs), so whatever the exe writes to them is
NOT redacted; today it writes nothing there.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import datetime
import io
import json
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import traceback
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TextIO

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

DEFAULT_EXE = REPO / "dist" / "OpenGardenPlanner" / "OpenGardenPlanner.exe"

# This harness deliberately drives the developer's REAL app and settings (see
# SAFETY above). The #587 probe guard would otherwise refuse it in a tooling
# shell; the override is explicit and local to this script.
os.environ.setdefault("OGP_ALLOW_PRODUCTION_SETTINGS", "1")


# --------------------------------------------------------------------------- #
# settings snapshot / restore
# --------------------------------------------------------------------------- #

def _app_settings() -> tuple[Any, Any]:
    from PyQt6.QtWidgets import QApplication

    from open_garden_planner.app.settings import AppSettings

    app = QApplication.instance() or QApplication([])
    return AppSettings(), app


def raw_setting_keys() -> tuple[str, ...]:
    """Every non-secret settings key a run changes, read and restored in its stored form.

    The Agent API switches and port (the run turns writes on and points the app at a
    scratch port), the recent-plans list (opening the scratch plan adds to it; the
    files pass empties it), the setting the settings pass flips, and the workspace
    splitter (the app keeps the Split position when Split is left). The token is NOT
    here: it is a secret and never goes to disk (see SAFETY).
    """
    from open_garden_planner.app.settings import AppSettings

    return (
        AppSettings.KEY_AGENT_API_ENABLED,
        AppSettings.KEY_AGENT_API_WRITES_ENABLED,
        AppSettings.KEY_AGENT_API_PORT,
        AppSettings.KEY_RECENT_FILES,
        AppSettings.KEY_SHOW_SCALE_BAR,
        SPLITTER_SETTINGS_KEY,
    )


#: ``UiStateStore.save_splitter("workspace", ...)`` (``ui/view3d/workspace.py``).
SPLITTER_SETTINGS_KEY = "UiState/splitter_workspace"


def capture_raw(store: Any, keys: Iterable[str]) -> dict[str, Any]:
    """``{key: stored value}`` for every key; ``MISSING`` when the key is absent."""
    return {k: (store.value(k) if store.contains(k) else MISSING) for k in keys}


def apply_raw(store: Any, captured: dict[str, Any]) -> None:
    """Write each captured value back as it was stored; remove a key that was absent."""
    for key, value in captured.items():
        if value is MISSING:
            store.remove(key)
        else:
            store.setValue(key, value)


class _Missing:
    def __repr__(self) -> str:
        return "MISSING"


#: A key that did not exist (distinct from a stored ``None``/empty value).
MISSING: Any = _Missing()


def encode_raw(value: Any) -> dict[str, Any]:
    """A JSON form of one stored settings value; raises ``TypeError`` for any other type."""
    if value is MISSING:
        return {"t": "missing"}
    if value is None:
        return {"t": "none"}
    if isinstance(value, bool):
        return {"t": "bool", "v": value}
    if isinstance(value, (int, float, str)):
        return {"t": type(value).__name__, "v": value}
    if isinstance(value, list) and all(isinstance(x, str) for x in value):
        return {"t": "list", "v": list(value)}
    if type(value).__name__ == "QByteArray":
        import base64

        return {"t": "bytes", "v": base64.b64encode(bytes(value.data())).decode("ascii")}
    raise TypeError(f"cannot back up a stored {type(value).__name__}")


def decode_raw(data: dict[str, Any]) -> Any:
    """The inverse of :func:`encode_raw`."""
    kind = data.get("t")
    if kind == "missing":
        return MISSING
    if kind == "none":
        return None
    if kind in ("bool", "int", "float", "str", "list"):
        return data["v"]
    if kind == "bytes":
        import base64

        from PyQt6.QtCore import QByteArray

        return QByteArray(base64.b64decode(data["v"]))
    raise ValueError(f"unknown backed-up value kind {kind!r}")


class _SettingsStore:
    """The ``QSettings`` behind an ``AppSettings``, kept alive with its owner (a bare
    ``s._settings`` is deleted with ``s``) and its ``QApplication``."""

    def __init__(self) -> None:
        self._owner, self._app = _app_settings()
        self._qs = self._owner._settings

    def contains(self, key: str) -> bool:
        return bool(self._qs.contains(key))

    def value(self, key: str) -> Any:
        return self._qs.value(key)

    def setValue(self, key: str, value: Any) -> None:
        self._qs.setValue(key, value)

    def remove(self, key: str) -> None:
        self._qs.remove(key)

    def sync(self) -> None:
        self._qs.sync()


def _settings_store() -> Any:
    """The app's own settings store (the ``QSettings`` behind ``AppSettings``)."""
    return _SettingsStore()


def snapshot_settings() -> dict:
    s, _app = _app_settings()
    return {
        "enabled": s.agent_api_enabled,
        "writes": s.agent_api_writes_enabled,
        "port": s.agent_api_port,
        "token": s._settings.value(s.KEY_AGENT_API_TOKEN, "", type=str),
        # Opening the scratch plan goes through add_recent_file, which persists
        # to QSettings. Un-snapshotted, every run pushes a real plan out of the
        # developer's 10-slot MRU list. Kept as list[str] for the restore check.
        "recent": list(s.recent_files),
        # Every changed key in its STORED form (present or not): writing a
        # value back through a property can leave an explicit value where there
        # was none, which a registry hash sees.
        "raw": capture_raw(s._settings, raw_setting_keys()),
    }


def apply_settings(port: int) -> str:
    s, _app = _app_settings()
    s.agent_api_enabled = True
    s.agent_api_writes_enabled = True
    s.agent_api_port = port
    token = s.regenerate_agent_api_token()
    s.sync()
    return token


def restore_settings(before: dict) -> list[str]:
    """Put every touched setting back. NEVER raises; returns what it restored."""
    problems: list[str] = []
    try:
        s, _app = _app_settings()
        # `agent_api_token` is a READ-ONLY property (no setter). Write the key
        # directly, and REMOVE it when there was none, so the first-run
        # auto-generation is restored rather than pinned to a scratch token.
        if before["token"]:
            s._settings.setValue(s.KEY_AGENT_API_TOKEN, before["token"])
        else:
            s._settings.remove(s.KEY_AGENT_API_TOKEN)
        apply_raw(s._settings, before.get("raw") or {})
        s.sync()
        problems.append(
            f"enabled={s.agent_api_enabled} writes={s.agent_api_writes_enabled} "
            f"port={s.agent_api_port} token="
            f"{'restored' if before['token'] else 'removed (regenerates)'}"
        )
    except Exception:
        problems.append("restore FAILED: " + traceback.format_exc(limit=2))
    return problems


# --------------------------------------------------------------------------- #
# app + client
# --------------------------------------------------------------------------- #

# --------------------------------------------------------------------------- #
# secrets: every line this script prints goes through redact()
# --------------------------------------------------------------------------- #

REDACTED = "<redacted>"
#: A ``token`` query parameter (``?token=`` or ``&token=``), not the word in prose.
_TOKEN_IN_URL = re.compile(r"([?&]token=)[^&\s'\"]+", re.IGNORECASE)


def redact(text: str, secrets: Iterable[str]) -> str:
    """``text`` with every secret and every ``token`` URL query value replaced.

    The write token rides the connect URL, so an httpx exception repr or a
    traceback can carry it; the owner's own token is known to this script too.
    Secrets shorter than 8 characters are ignored: replacing a common short
    string would mangle the output without protecting anything real.
    """
    for secret in sorted({s for s in secrets if s and len(s) >= 8}, key=len, reverse=True):
        text = text.replace(secret, REDACTED)
    return _TOKEN_IN_URL.sub(r"\1" + REDACTED, text)


class RedactingStream(io.TextIOBase):
    """A text stream that redacts the registered secrets before writing on."""

    def __init__(self, target: TextIO) -> None:
        self._target = target
        self.secrets: set[str] = set()
        self.leaks = 0  # writes that needed a redaction (reported, never shown)

    def write(self, s: str) -> int:
        clean = redact(s, self.secrets)
        if clean != s:
            self.leaks += 1
        self._target.write(clean)
        return len(s)

    def flush(self) -> None:
        self._target.flush()


class InstanceCheckError(RuntimeError):
    """The running processes could not be listed; the run must not go on (fail closed)."""


EXE_NAME = "OpenGardenPlanner.exe"
#: The installed console/GUI scripts of a pip install (``[project.scripts]``).
_ENTRY_SCRIPTS = frozenset({"open-garden-planner", "open-garden-planner-gui"})
#: The modules that START the app; any other ``open_garden_planner.<x>`` (a dev tool,
#: a probe) is not the app.
APP_MODULES = frozenset({"open_garden_planner", "open_garden_planner.__main__",
                         "open_garden_planner.main"})
_PYTHON = re.compile(r"^(python[\d.]*w?|pyw?)(\.exe)?$", re.IGNORECASE)
_TOKEN = re.compile(r'"([^"]*)"|(\S+)')
#: Interpreter short options that take a value (``-W ignore``, ``-Xutf8``).
_SHORT_WITH_VALUE = frozenset("WX")
#: Interpreter long options that take the next token as their value.
_LONG_WITH_VALUE = frozenset({"--check-hash-based-pycs"})


def command_tokens(cmd: str) -> list[str]:
    """A Windows command line split into tokens; a "quoted path with spaces" is one."""
    return [m.group(1) if m.group(1) is not None else m.group(2) for m in _TOKEN.finditer(cmd)]


def _basename(path: str) -> str:
    return re.split(r"[\\/]", path)[-1]


def _stem(path: str) -> str:
    name = _basename(path).lower()
    return name[:-4] if name.endswith(".exe") else name


def _interpreter_program(tokens: list[str]) -> tuple[str, str, int] | None:
    """What a Python interpreter runs: ``("module", name, next_index)``,
    ``("script", path, next_index)``, ``("command", "", 0)``, or None when nothing.

    Reads only the interpreter's own options, including combined short flags
    (``-um``, ``-Bm``, ``-umopen_garden_planner``) and options with a value.
    """
    i = 1
    while i < len(tokens):
        tok = tokens[i]
        if tok == "--":
            i += 1
            break
        if tok.startswith("--"):
            i += 2 if tok in _LONG_WITH_VALUE else 1
            continue
        if tok.startswith("-") and len(tok) > 1:
            cluster = tok[1:]
            for j, ch in enumerate(cluster):
                rest = cluster[j + 1:]
                if ch == "m":
                    if rest:
                        return ("module", rest, i + 1)
                    return ("module", tokens[i + 1] if i + 1 < len(tokens) else "", i + 2)
                if ch == "c":
                    return ("command", "", 0)
                if ch in _SHORT_WITH_VALUE:
                    i += 0 if rest else 1  # the value is the rest, or the next token
                    break
            i += 1
            continue
        return ("script", tok, i + 1)
    if i < len(tokens):
        return ("script", tokens[i], i + 1)
    return None


def _debugger_target(tokens: list[str], start: int) -> str | None:
    """The module a debugpy launcher starts (``... -m open_garden_planner`` later in
    its arguments), or None."""
    for k in range(start, len(tokens) - 1):
        if tokens[k] in ("-m", "--module"):
            return tokens[k + 1]
    return None


def is_source_run(tokens: list[str]) -> bool:
    """A Python interpreter whose PROGRAM is the app: one of :data:`APP_MODULES` run
    with ``-m``, or ``open_garden_planner/__main__.py`` as the script, also when a
    debugpy launcher (``-m debugpy`` or a ``debugpy`` script) starts it. Anything
    after the module or script is an argument of it and does not count
    (``python -m pytest ... -m open_garden_planner`` is not the app)."""
    if not tokens or not _PYTHON.match(_basename(tokens[0])):
        return False
    program = _interpreter_program(tokens)
    if program is None:
        return False
    kind, target, nxt = program
    if kind == "module":
        if target in APP_MODULES:
            return True
        if target == "debugpy" or target.startswith("debugpy."):
            return (_debugger_target(tokens, nxt) or "") in APP_MODULES
        return False
    if kind == "script":
        if re.search(r"open_garden_planner[\\/]__main__\.py$", target, re.IGNORECASE):
            return True
        if "debugpy" in target.replace("\\", "/").lower().split("/"):
            return (_debugger_target(tokens, nxt) or "") in APP_MODULES
    return False


def ogp_processes(processes: Iterable[dict[str, Any]], own_pid: int) -> list[int]:
    """PIDs of Open Garden Planner processes, judged by the PROGRAM being run, never by
    an argument: the built exe by image name or as the command line's first token,
    an installed ``open-garden-planner`` script, or a source run (:func:`is_source_run`).
    ``own_pid`` (this script) is never one.

    The gap: Windows reports no command line for a process this user cannot read,
    such as one started elevated. The exe is still seen by its image name; an
    elevated SOURCE run (a ``python.exe`` like any other) is not.
    """
    found: list[int] = []
    for proc in processes:
        pid = proc.get("ProcessId")
        if pid == own_pid:
            continue
        name = str(proc.get("Name") or "")
        tokens = command_tokens(str(proc.get("CommandLine") or ""))
        program = _basename(tokens[0]) if tokens else ""
        if (name.lower() == EXE_NAME.lower() or program.lower() == EXE_NAME.lower()
                or _stem(name) in _ENTRY_SCRIPTS or (tokens and _stem(program) in _ENTRY_SCRIPTS)
                or is_source_run(tokens)):
            found.append(int(pid) if isinstance(pid, int) else -1)
    return found


def list_processes() -> list[dict[str, Any]]:
    """Every process with its name and command line; raises InstanceCheckError if the
    list cannot be read or is implausible (empty)."""
    try:
        if sys.platform == "win32":
            run = subprocess.run(  # nosec B603 B607
                ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                 "Get-CimInstance Win32_Process | "
                 "Select-Object ProcessId,Name,CommandLine | ConvertTo-Json -Compress"],
                capture_output=True, text=True, errors="replace", timeout=60, check=False,
            )
            if run.returncode != 0:
                raise InstanceCheckError(f"process query exited {run.returncode}")
            data = json.loads(run.stdout or "null")
            procs = [data] if isinstance(data, dict) else data
        else:
            run = subprocess.run(  # nosec B603 B607
                ["ps", "-eo", "pid=,comm=,args="],
                capture_output=True, text=True, errors="replace", timeout=60, check=False,
            )
            if run.returncode != 0:
                raise InstanceCheckError(f"ps exited {run.returncode}")
            procs = []
            for line in run.stdout.splitlines():
                parts = line.split(None, 2)
                if len(parts) >= 2 and parts[0].isdigit():
                    procs.append({"ProcessId": int(parts[0]), "Name": parts[1],
                                  "CommandLine": parts[2] if len(parts) > 2 else ""})
    except InstanceCheckError:
        raise
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise InstanceCheckError(f"{type(exc).__name__}") from exc
    if not isinstance(procs, list) or not procs or not all(isinstance(p, dict) for p in procs):
        raise InstanceCheckError("the process list was empty or unreadable")
    return procs


def instance_refusal() -> str | None:
    """Why this run must not start, or None. Fails CLOSED: a process list that cannot
    be read is a refusal, never a silent go-ahead."""
    try:
        running = ogp_processes(list_processes(), os.getpid())
    except InstanceCheckError as exc:
        return (f"cannot tell whether Open Garden Planner is running ({exc}); refusing "
                "rather than risk overwriting a running app's settings or library")
    if running:
        return (f"Open Garden Planner is running ({len(running)} process(es), the exe or "
                "`python -m open_garden_planner`). Close it first: this run restores the "
                "library files and settings after it stops its own app.")
    return None


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def empty_plan(path: Path) -> None:
    """An EMPTY .ogp - the bed is created through the agent itself.

    A hand-written bed item does not match the real save schema; an earlier
    version of this harness did exactly that and the agent correctly refused to
    find the bed. Creating it with ``create_object`` removes the invented format.
    """
    doc = {
        "version": "1.4",
        "meta": {"name": "dogfood", "created": "2026-10-01", "modified": "2026-10-01"},
        "settings": {"units": "cm", "grid_size": 50, "snap_enabled": True},
        "canvas": {"width": 1000, "height": 800, "background_color": "#ffffff"},
        "layers": [],
        "objects": [],
        "location": {
            "latitude": 52.52,
            "longitude": 13.405,
            "elevation_m": 34,
            "frost_dates": {
                "last_spring_frost": "04-15",
                "first_fall_frost": "10-15",
                "hardiness_zone": "7a",
            },
        },
        "constraints": [],
        "crop_rotation": {"records": []},
        "succession_plans": {},
        "soil_tests": {},
    }
    path.write_text(json.dumps(doc, indent=2), encoding="utf-8")


def wait_for_port(port: int, proc: subprocess.Popen, timeout: float = 120) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"app exited early with code {proc.returncode}")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return
        except OSError:
            time.sleep(0.5)
    raise RuntimeError(f"server never bound on port {port}")


def _unwrap(call) -> object:
    data = call.structuredContent
    if isinstance(data, dict) and set(data.keys()) == {"result"}:
        return data["result"]
    return data


async def emit_sample(port: int, token: str, out_dir: Path) -> dict:
    """Copy the maintained F5 example; no schema or crop fixture lives here (#379)."""
    del port, token  # retained CLI-helper signature; no live server is needed
    import shutil

    from open_garden_planner.services.example_library import BUNDLED_EXAMPLES

    out_dir.mkdir(parents=True, exist_ok=True)
    source = BUNDLED_EXAMPLES / "raised-bed.ogp"
    target = out_dir / "us-d3.2-succession-sample.ogp"
    png = target.with_suffix(".png")
    shutil.copyfile(source, target)
    shutil.copyfile(source.with_suffix(".png"), png)
    return {"errors": [], "ogp": str(target), "png": str(png),
            "source": str(source), "note": "Illustrative 2027 succession; adapt dates to your site."}


async def drive(port: int, token: str) -> dict:
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client as http_client

    out: dict = {"errors": []}
    url = f"http://127.0.0.1:{port}/mcp?token={token}"
    async with http_client(url) as (r, w, _), ClientSession(r, w) as session:
            await session.initialize()

            # --- create the bed through the agent's own write path
            c = await session.call_tool(
                "create_object",
                {"object_type": "RAISED_BED", "x": 0, "y": 0, "width": 200,
                 "height": 100, "name": "Dogfood Bed"},
            )
            out["create_error"] = c.isError
            out["create_text"] = (c.content[0].text if c.content else "")[:300]
            bed_id = (_unwrap(c) or {}).get("item_id")
            if not bed_id:
                out["errors"].append(
                    f"create_object produced no item_id: {out['create_text']}"
                )
                return out
            out["bed_id"] = bed_id

            tools = await session.list_tools()
            out["tools"] = sorted(t.name for t in tools.tools)
            prompts = await session.list_prompts()
            out["prompts"] = sorted(p.name for p in prompts.prompts)

            # --- reads
            c = await session.call_tool("get_succession_plan", {"bed_id": bed_id})
            out["plan_before"] = _unwrap(c)
            out["plan_before_error"] = c.isError
            out["plan_before_text"] = (c.content[0].text if c.content else "")[:400]

            c = await session.call_tool("find_succession_gaps", {"bed_id": bed_id})
            out["gaps"] = _unwrap(c)
            out["gaps_error"] = c.isError
            out["gaps_text"] = (c.content[0].text if c.content else "")[:300]

            first = out["gaps"][0] if out["gaps"] else None
            out["suggestions"] = []
            if first:
                # Window length, used to check fits_window consistency.
                out["suggest_gap_days"] = (
                    datetime.date.fromisoformat(first["end_date"])
                    - datetime.date.fromisoformat(first["start_date"])
                ).days + 1
            if first:
                c = await session.call_tool(
                    "suggest_succession",
                    {"bed_id": bed_id, "gap_start": first["start_date"],
                     "gap_end": first["end_date"],
                     "candidates": ["Garlic", "Tomato", "Lettuce", "Radish"]},
                )
                out["suggestions"] = _unwrap(c) or []
                out["suggest_error"] = c.isError

            # --- write, READ IT BACK, undo, then delete
            # The read-back matters: `not isError` alone would pass for a tool
            # that returns success while writing nothing, or writing the wrong
            # dates, or to the wrong key. An independent review of this script
            # flagged exactly that hole.
            c = await session.call_tool("get_history", {})
            out["hist_before"] = _unwrap(c)

            entries = ([{"species_key": "allium sativum", "common_name": "Garlic",
                         "start_date": first["start_date"], "end_date": first["end_date"]}]
                       if first else [])
            # No explicit `year`: the write must resolve its year by the SAME rule
            # the reads do (today's year), or a hardcoded 2026 makes this check
            # silently vacuous from 2027 onward - the gaps would be 2027 windows
            # and the write a 2026 plan, so "the written window is no longer a
            # gap" would pass while testing nothing.
            c = await session.call_tool(
                "set_succession_plan", {"bed_id": bed_id, "entries": entries}
            )
            out["write_error"] = c.isError
            out["write_text"] = (c.content[0].text if c.content else "")[:300]
            out["write_result"] = _unwrap(c)
            out["want_entry"] = entries[0] if entries else {}
            out["filled_window"] = {
                "start_date": first["start_date"], "end_date": first["end_date"],
            } if first else {}

            # Read the plan back and confirm it is what we asked for.
            c = await session.call_tool("get_succession_plan", {"bed_id": bed_id})
            out["plan_after_write"] = _unwrap(c)
            c = await session.call_tool("find_succession_gaps", {"bed_id": bed_id})
            out["gaps_after_write"] = _unwrap(c)

            c = await session.call_tool("get_history", {})
            out["hist_after"] = _unwrap(c)

            # One `undo` must restore the pre-write state exactly.
            c = await session.call_tool("undo", {})
            out["undo_error"] = c.isError
            c = await session.call_tool("get_succession_plan", {"bed_id": bed_id})
            out["plan_after_undo"] = _unwrap(c)
            c = await session.call_tool("find_succession_gaps", {"bed_id": bed_id})
            out["gaps_after_undo"] = _unwrap(c)

            # Re-write, then delete.
            c = await session.call_tool(
                "set_succession_plan", {"bed_id": bed_id, "entries": entries}
            )
            out["rewrite_error"] = c.isError
            # Read back before deleting: if the rewrite AND the delete were both
            # no-ops, `has_plan False again` would still pass.
            c = await session.call_tool("get_succession_plan", {"bed_id": bed_id})
            out["plan_after_rewrite"] = _unwrap(c)
            c = await session.call_tool("set_succession_plan",
                                        {"bed_id": bed_id, "entries": []})
            out["delete_error"] = c.isError
            c = await session.call_tool("get_succession_plan", {"bed_id": bed_id})
            out["plan_after_delete"] = _unwrap(c)

            # --- refusals
            c = await session.call_tool(
                "set_succession_plan",
                {"bed_id": "22222222-2222-4222-8222-222222222222", "entries": entries})
            out["unknown_bed_error"] = c.isError
            out["unknown_bed_text"] = (c.content[0].text if c.content else "")[:200]

            # Dates derived from the season we are actually in, so this stays
            # meaningful in any year.
            y = out["gaps"][0]["start_date"][:4] if out["gaps"] else "2026"
            c = await session.call_tool(
                "set_succession_plan",
                {"bed_id": bed_id, "entries": [
                    {"species_key": "allium sativum", "start_date": f"{y}-06-01",
                     "end_date": f"{y}-07-15"},
                    {"species_key": "lactuca sativa", "start_date": f"{y}-07-01",
                     "end_date": f"{y}-08-01"}]})
            out["overlap_error"] = c.isError
            out["overlap_text"] = (c.content[0].text if c.content else "")[:200]

            # A refusal must leave BOTH the plan and the undo stack untouched -
            # the documented promise, and invisible to an `isError` check alone.
            # Capture the baseline HERE: by now the stack holds
            # create + write + write + delete, so comparing against the depth
            # after the FIRST write compares the wrong two moments.
            c = await session.call_tool("get_history", {})
            out["hist_before_refusals"] = _unwrap(c)
            c = await session.call_tool("get_succession_plan", {"bed_id": bed_id})
            out["plan_after_refusals"] = _unwrap(c)
            c = await session.call_tool("get_history", {})
            out["hist_after_refusals"] = _unwrap(c)

            # --- prompt, fetched TWICE: once with a plan present (so the brief
            # must carry slots and candidates) and once after the delete (so the
            # empty-plan branch is exercised too).
            # NOTE: session.get_prompt, not call_tool.
            for tag in ("with_plan", "no_plan"):
                try:
                    pr = await session.get_prompt(
                        "plan-succession", {"bed_id": bed_id})
                    msgs = getattr(pr, "messages", None) or []
                    out["prompt_" + tag] = (
                        getattr(msgs[0].content, "text", "") if msgs else "")
                except Exception as exc:
                    out["prompt_" + tag] = ""
                    out["errors"].append(f"get_prompt ({tag}) raised {exc!r}")
            out["prompt_text"] = out["prompt_with_plan"]
    return out


# --------------------------------------------------------------------------- #
# one end-to-end pass per toolset (#826): create -> change -> read back -> undo
# --------------------------------------------------------------------------- #

#: The order the passes run in. ``files`` runs last: it saves the plan under a
#: new name and empties the recent-plans list (restored after the app stops).
TOOLSET_ORDER: tuple[str, ...] = ("core", "cad", "garden", "library", "settings", "view", "files")

#: The library pass names everything it creates with this prefix, and sweeps
#: lists that carry it, so a run never leaves anything in the owner's library.
DOGFOOD_PREFIX = "DOGFOOD-"

#: The adjustable setting the settings pass flips and sets back (a View-menu switch).
SETTINGS_PASS_KEY = "show_scale_bar"  # nosec B105  (a setting name)

#: How long the 3D engine may take to start before ``save_3d_photo`` (seconds).
VIEW3D_READY_TIMEOUT = 180.0


def undo_delta(before: object, after: object) -> int | None:
    """``after.undo_depth - before.undo_depth`` of two ``get_history`` results, or None."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        return None
    b, a = before.get("undo_depth"), after.get("undo_depth")
    if not isinstance(b, int) or not isinstance(a, int):
        return None
    return a - b


def near(a: object, b: object, tol: float = 1e-6) -> bool:
    """Two numbers within ``tol`` (absolute, and relative for large values)."""
    if not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
        return False
    return math.isclose(float(a), float(b), rel_tol=tol, abs_tol=tol)


def other_zoom(current: object) -> float:
    """A zoom factor clearly different from ``current`` and inside the 0.01-50 range."""
    z = float(current) if isinstance(current, (int, float)) else 1.0
    return 0.5 if abs(z - 0.5) > 0.05 else 1.5


def other_mode(current: object) -> str:
    """The workspace mode the view pass switches to: ``3d``, or ``plan`` if already 3D.

    Never ``split``: leaving Split makes the app keep its splitter position in the
    settings (``UiStateStore.save_splitter``), which the pass has no reason to touch.
    """
    return "plan" if current == "3d" else "3d"


def summarise_toolsets(reports: dict[str, list[tuple[str, bool, str]]]) -> tuple[list[str], bool]:
    """One ``PASS``/``FAIL`` line per toolset in ``TOOLSET_ORDER``; a missing or empty
    pass is a FAIL (a pass that checked nothing proves nothing)."""
    lines: list[str] = []
    ok = True
    for name in TOOLSET_ORDER:
        checks = reports.get(name) or []
        passed = bool(checks) and all(c[1] for c in checks)
        failed = sum(1 for c in checks if not c[1])
        ok = ok and passed
        lines.append(f"  {name:<9} {'PASS' if passed else 'FAIL'}  "
                     f"({len(checks) - failed}/{len(checks)} checks)")
    return lines, ok


@dataclass
class CallResult:
    """One tool call as the client saw it, with a short trace for defect reports."""

    name: str
    args: dict[str, Any]
    error: bool
    data: Any
    text: str

    def where(self) -> str:
        args = json.dumps(self.args, default=str)[:160]
        return f"{self.name}({args}) -> {'ERROR' if self.error else 'ok'}: {self.text[:240]}"


@dataclass
class PassReport:
    """The checks of one toolset pass, printed after the app has stopped."""

    toolset: str
    checks: list[tuple[str, bool, str]] = field(default_factory=list)

    def check(self, label: str, cond: object, detail: str = "") -> bool:
        self.checks.append((label, bool(cond), detail))
        return bool(cond)


class Agent:
    """A thin wrapper over the MCP session: every call returns a :class:`CallResult`."""

    def __init__(self, session: Any) -> None:
        self._session = session

    async def call(self, name: str, args: dict[str, Any] | None = None) -> CallResult:
        args = dict(args or {})
        c = await self._session.call_tool(name, args)
        text = c.content[0].text if c.content and hasattr(c.content[0], "text") else ""
        return CallResult(name, args, bool(c.isError), _unwrap(c), text)

    async def history(self) -> Any:
        return (await self.call("get_history")).data


@dataclass
class PassContext:
    tmp: Path
    run_id: str
    listed: dict[str, set[str]]  # toolset -> tool names listed with ?toolsets=<name>
    #: Records a value the run is about to store under a settings key, in the
    #: backup's journal, so ``--repair`` can tell the run's values from the owner's.
    note: Callable[[str, Any], None] = lambda _key, _value: None


def _check_one_step(r: PassReport, label: str, before: Any, after: Any) -> None:
    d = undo_delta(before, after)
    r.check(f"{label} is exactly ONE undo step", d == 1,
            f"undo_depth {(before or {}).get('undo_depth')} -> {(after or {}).get('undo_depth')}")


def _check_no_step(r: PassReport, label: str, before: Any, after: Any) -> None:
    d = undo_delta(before, after)
    r.check(f"{label} added no undo step", d == 0,
            f"undo_depth {(before or {}).get('undo_depth')} -> {(after or {}).get('undo_depth')}")


def _check_listed(r: PassReport, ctx: PassContext, toolset: str, names: Iterable[str]) -> None:
    listed = ctx.listed.get(toolset, set())
    missing = sorted(set(names) - listed)
    r.check(f"?toolsets={toolset} lists the tools this pass drives", not missing,
            f"not listed: {missing}")


async def pass_core(a: Agent, r: PassReport, ctx: PassContext) -> None:
    """Exercise object edits and the two-part surroundings property with undo."""
    _check_listed(r, ctx, "core", ("create_object", "get_object", "move_object",
                                   "set_object_properties", "get_history", "undo",
                                   "get_surroundings", "set_surroundings"))
    h0 = await a.history()
    c = await a.call("create_object", {"object_type": "RAISED_BED", "x": 400, "y": 0,
                                       "width": 120, "height": 80,
                                       "name": DOGFOOD_PREFIX + "core"})
    item = (c.data or {}).get("item_id") if isinstance(c.data, dict) else None
    if not r.check("create_object accepted", not c.error and item, c.where()):
        return
    h1 = await a.history()
    _check_one_step(r, "create_object", h0, h1)
    o1 = (await a.call("get_object", {"item_id": item})).data or {}
    r.check("created object reads back with its name", o1.get("name") == DOGFOOD_PREFIX + "core",
            repr(o1.get("name")))

    g1 = (await a.call("get_geometry", {"item_id": item})).data or {}
    c = await a.call("move_object", {"item_id": item, "dx": 50, "dy": 25})
    r.check("move_object accepted", not c.error, c.where())
    h2 = await a.history()
    _check_one_step(r, "move_object", h1, h2)
    g2 = (await a.call("get_geometry", {"item_id": item})).data or {}
    r.check("the move reads back (+50, +25 cm)",
            near((g2.get("center_x_cm") or 0) - (g1.get("center_x_cm") or 0), 50, 1e-3)
            and near((g2.get("center_y_cm") or 0) - (g1.get("center_y_cm") or 0), 25, 1e-3),
            f"{(g1.get('center_x_cm'), g1.get('center_y_cm'))} -> "
            f"{(g2.get('center_x_cm'), g2.get('center_y_cm'))}")
    o2 = (await a.call("get_object", {"item_id": item})).data or {}

    c = await a.call("set_object_properties", {"item_ids": [item],
                                               "properties": {"name": DOGFOOD_PREFIX + "renamed"}})
    r.check("set_object_properties accepted", not c.error, c.where())
    h3 = await a.history()
    _check_one_step(r, "set_object_properties", h2, h3)
    o3 = (await a.call("get_object", {"item_id": item})).data or {}
    r.check("the new name reads back", o3.get("name") == DOGFOOD_PREFIX + "renamed",
            repr(o3.get("name")))

    c = await a.call("undo")
    r.check("undo (rename) accepted", not c.error, c.where())
    r.check("undo restores the object exactly as before the rename",
            (await a.call("get_object", {"item_id": item})).data == o2)
    c = await a.call("undo")
    r.check("undo (move) accepted", not c.error, c.where())
    r.check("undo restores the geometry exactly as before the move",
            (await a.call("get_geometry", {"item_id": item})).data == g1)
    c = await a.call("undo")
    r.check("undo (create) accepted", not c.error, c.where())
    gone = await a.call("get_object", {"item_id": item})
    r.check("undo removes the created object", gone.data is None or gone.error, gone.where())
    original = await a.call("get_surroundings")
    pair = {"kind": "paved", "elevation_cm": 900}
    if original.data == pair:
        pair["kind"] = "gravel"
    changed = await a.call("set_surroundings", pair)
    r.check("set_surroundings accepted", not changed.error, changed.where())
    _check_one_step(r, "set_surroundings", h0, await a.history())
    refused = await a.call("set_surroundings", {**pair, "elevation_cm": -1})
    r.check("invalid elevation refused", refused.error)
    r.check("both surroundings values read back", (await a.call("get_surroundings")).data == pair)
    if not changed.error:
        await a.call("undo")
    r.check("one undo restores the surroundings", not original.error and
            (await a.call("get_surroundings")).data == original.data)
    r.check("history is back at its start depth", undo_delta(h0, await a.history()) == 0)


async def pass_cad(a: Agent, r: PassReport, ctx: PassContext) -> None:
    """create_construction_line; resize_object + rotate_object on a bed; read back; undo."""
    _check_listed(r, ctx, "cad", ("create_construction_line", "get_geometry",
                                  "resize_object", "rotate_object"))
    h0 = await a.history()
    c = await a.call("create_construction_line", {"x1": 0, "y1": 300, "x2": 300, "y2": 300})
    line = (c.data or {}).get("item_id") if isinstance(c.data, dict) else None
    if r.check("create_construction_line accepted", not c.error and line, c.where()):
        h1 = await a.history()
        _check_one_step(r, "create_construction_line", h0, h1)
        gl = (await a.call("get_geometry", {"item_id": line})).data or {}
        r.check("create_construction_line reports 300 cm",
                near(c.data.get("length_cm"), 300, 1e-3), str(c.data.get("length_cm")))
        ends = sorted((round(float(e.get("x_cm", 0)), 3), round(float(e.get("y_cm", 0)), 3))
                      for e in gl.get("endpoints") or [])
        r.check("get_geometry reads the line's endpoints back",
                ends == [(0.0, 300.0), (300.0, 300.0)], str(ends))
        c = await a.call("undo")
        r.check("undo (line) accepted", not c.error, c.where())
        gone = await a.call("get_object", {"item_id": line})
        r.check("undo removes the line", gone.data is None or gone.error, gone.where())

    h0 = await a.history()
    c = await a.call("create_object", {"object_type": "RAISED_BED", "x": 400, "y": 300,
                                       "width": 100, "height": 60,
                                       "name": DOGFOOD_PREFIX + "cad"})
    bed = (c.data or {}).get("item_id") if isinstance(c.data, dict) else None
    if not r.check("create_object (cad subject) accepted", not c.error and bed, c.where()):
        return
    h1 = await a.history()
    g1 = (await a.call("get_geometry", {"item_id": bed})).data or {}
    c = await a.call("resize_object", {"item_id": bed, "width": 180, "height": 90})
    r.check("resize_object accepted", not c.error, c.where())
    h2 = await a.history()
    _check_one_step(r, "resize_object", h1, h2)
    g2 = (await a.call("get_geometry", {"item_id": bed})).data or {}
    r.check("the new size reads back (180 x 90 cm)",
            near(g2.get("width_cm"), 180, 1e-3) and near(g2.get("height_cm"), 90, 1e-3),
            f"{g2.get('width_cm')} x {g2.get('height_cm')}")
    c = await a.call("rotate_object", {"item_id": bed, "angle": 30})
    r.check("rotate_object accepted", not c.error, c.where())
    h3 = await a.history()
    _check_one_step(r, "rotate_object", h2, h3)
    g3 = (await a.call("get_geometry", {"item_id": bed})).data or {}
    r.check("the rotation reads back (30 deg)", near(g3.get("rotation_deg"), 30, 1e-3),
            str(g3.get("rotation_deg")))
    c = await a.call("undo")
    r.check("undo (rotate) accepted", not c.error, c.where())
    r.check("undo restores the geometry exactly as before the rotation",
            (await a.call("get_geometry", {"item_id": bed})).data == g2)
    c = await a.call("undo")
    r.check("undo (resize) accepted", not c.error, c.where())
    r.check("undo restores the geometry exactly as before the resize",
            (await a.call("get_geometry", {"item_id": bed})).data == g1)
    c = await a.call("undo")
    r.check("undo (create) accepted", not c.error, c.where())
    r.check("history is back at its start depth", undo_delta(h0, await a.history()) == 0)


async def pass_garden(a: Agent, r: PassReport, ctx: PassContext) -> None:
    """add_journal_note -> edit_journal_note -> list_journal_notes -> undo x2.

    The succession tools (set_succession_plan, undo) have their own pass above.
    """
    _check_listed(r, ctx, "garden", ("add_journal_note", "edit_journal_note",
                                     "list_journal_notes", "get_succession_plan",
                                     "set_succession_plan"))
    text1 = DOGFOOD_PREFIX + "note " + ctx.run_id
    text2 = DOGFOOD_PREFIX + "edited " + ctx.run_id
    notes0 = (await a.call("list_journal_notes")).data
    h0 = await a.history()
    c = await a.call("add_journal_note", {"x": 150, "y": 150, "text": text1})
    if not r.check("add_journal_note accepted", not c.error, c.where()):
        return
    h1 = await a.history()
    _check_one_step(r, "add_journal_note", h0, h1)
    notes1 = ((await a.call("list_journal_notes")).data or {}).get("notes") or []
    mine = [n for n in notes1 if n.get("text") == text1]
    if not r.check("the note reads back", len(mine) == 1, f"{len(mine)} matching notes"):
        return
    note_id = mine[0].get("note_id")
    r.check("the note sits where it was pinned",
            near(mine[0].get("x"), 150, 1e-3) and near(mine[0].get("y"), 150, 1e-3),
            f"({mine[0].get('x')}, {mine[0].get('y')})")
    c = await a.call("edit_journal_note", {"note_id": note_id, "text": text2})
    r.check("edit_journal_note accepted", not c.error, c.where())
    h2 = await a.history()
    _check_one_step(r, "edit_journal_note", h1, h2)
    notes2 = ((await a.call("list_journal_notes")).data or {}).get("notes") or []
    r.check("the edited text reads back",
            [n.get("text") for n in notes2 if n.get("note_id") == note_id] == [text2])
    c = await a.call("undo")
    r.check("undo (edit) accepted", not c.error, c.where())
    notes3 = ((await a.call("list_journal_notes")).data or {}).get("notes") or []
    r.check("undo restores the original text",
            [n.get("text") for n in notes3 if n.get("note_id") == note_id] == [text1])
    c = await a.call("undo")
    r.check("undo (add) accepted", not c.error, c.where())
    r.check("undo removes the note: the journal reads as before",
            (await a.call("list_journal_notes")).data == notes0)
    r.check("history is back at its start depth", undo_delta(h0, await a.history()) == 0)


async def _sweep_dogfood_lists(a: Agent, ctx: PassContext) -> int:
    """Delete every plant list whose name starts with ``DOGFOOD_PREFIX``; return how many.

    Each name is journalled before its delete, so ``--repair`` knows exactly which
    lists the run removed."""
    lists = ((await a.call("list_plant_lists")).data or {}).get("lists") or []
    swept = 0
    for pl in lists:
        name = str(pl.get("name", ""))
        if name.startswith(DOGFOOD_PREFIX) and pl.get("list_id"):
            ctx.note(LIST_NAMES_KEY, name)
            if not (await a.call("delete_plant_list", {"list_id": pl["list_id"]})).error:
                swept += 1
    return swept


async def pass_library(a: Agent, r: PassReport, ctx: PassContext) -> None:
    """create_plant_list -> add entry -> rename -> read back -> delete (app data, no undo)."""
    _check_listed(r, ctx, "library", ("create_plant_list", "add_plant_list_entry",
                                      "rename_plant_list", "list_plant_lists",
                                      "delete_plant_list"))
    swept = await _sweep_dogfood_lists(a, ctx)
    r.check("no DOGFOOD- list was left by an earlier run", swept == 0,
            f"{swept} swept now. An earlier run left them: if one is still there, delete "
            f"the {DOGFOOD_PREFIX}... list in Plant Lists, or close the app and run "
            f"--repair --remove-dogfood-lists")
    lists0 = (await a.call("list_plant_lists")).data
    h0 = await a.history()
    name1 = DOGFOOD_PREFIX + ctx.run_id
    name2 = DOGFOOD_PREFIX + ctx.run_id + "-renamed"
    list_id = None
    for name in (name1, name2):  # the exact identities this run creates
        ctx.note(LIST_NAMES_KEY, name)
    try:
        c = await a.call("create_plant_list", {"name": name1, "description": "dogfood run"})
        list_id = (c.data or {}).get("list_id") if isinstance(c.data, dict) else None
        if not r.check("create_plant_list accepted", not c.error and list_id, c.where()):
            return
        r.check("create_plant_list says it is not an undo step",
                (c.data or {}).get("undoable") is False, str((c.data or {}).get("undoable")))
        c = await a.call("add_plant_list_entry", {"list_id": list_id, "species_key": "Tomato",
                                                  "note": DOGFOOD_PREFIX + "entry"})
        r.check("add_plant_list_entry accepted", not c.error, c.where())
        c = await a.call("rename_plant_list", {"list_id": list_id, "name": name2})
        r.check("rename_plant_list accepted", not c.error, c.where())
        lists1 = ((await a.call("list_plant_lists")).data or {}).get("lists") or []
        mine = [pl for pl in lists1 if pl.get("list_id") == list_id]
        if r.check("the list reads back", len(mine) == 1, f"{len(mine)} lists with that id"):
            entries = mine[0].get("entries") or []
            r.check("the new name reads back", mine[0].get("name") == name2)
            r.check("exactly one entry, with its note", len(entries) == 1
                    and entries[0].get("note") == DOGFOOD_PREFIX + "entry",
                    f"{len(entries)} entries")
            r.check("the entry resolved 'Tomato' to a species",
                    bool(entries and entries[0].get("species_key")),
                    str(entries[0].get("species_key") if entries else None))
        _check_no_step(r, "the library writes", h0, await a.history())
        c = await a.call("delete_plant_list", {"list_id": list_id})
        if r.check("delete_plant_list accepted", not c.error, c.where()):
            list_id = None
    finally:
        if list_id:  # a failure above: never leave the list behind
            await a.call("delete_plant_list", {"list_id": list_id})
        await _sweep_dogfood_lists(a, ctx)
    r.check("the plant lists read exactly as before the pass",
            (await a.call("list_plant_lists")).data == lists0)


def _setting(settings: Any, key: str) -> dict[str, Any] | None:
    for entry in (settings or {}).get("settings") or []:
        if entry.get("key") == key:
            return dict(entry)
    return None


def _stored_bool(value: bool) -> str:
    """How ``QSettings`` keeps a bool in the registry (and reads it back)."""
    return "true" if value else "false"


async def pass_settings(a: Agent, r: PassReport, ctx: PassContext) -> None:
    """Flip one adjustable switch, read it back (settings and view), set it back.

    Setting values are never printed. The raw registry key is also snapshotted
    and restored by ``snapshot_settings``/``restore_settings``.
    """
    _check_listed(r, ctx, "settings", ("get_app_settings", "set_app_setting"))
    s0 = (await a.call("get_app_settings")).data
    keys = [str(e.get("key", "")) for e in (s0 or {}).get("settings") or []]
    r.check("get_app_settings lists settings", bool(keys), f"{len(keys)} keys")
    r.check("no Agent API, token or API-key setting is listed",
            not [k for k in keys if "agent_api" in k or "token" in k or "api_key" in k])
    entry = _setting(s0, SETTINGS_PASS_KEY)
    if not r.check(f"{SETTINGS_PASS_KEY} is adjustable", entry and entry.get("type") == "bool"):
        return
    v0 = bool(entry["value"]) if entry else False
    h0 = await a.history()
    restored = False
    try:
        from open_garden_planner.app.settings import AppSettings

        c = await a.call("set_app_setting", {"key": SETTINGS_PASS_KEY, "value": not v0})
        if r.check("set_app_setting accepted", not c.error, c.where()):
            ctx.note(AppSettings.KEY_SHOW_SCALE_BAR, _stored_bool(not v0))
        r.check("the result names the previous value",
                (c.data or {}).get("previous_value") == v0 if isinstance(c.data, dict) else False)
        e1 = _setting((await a.call("get_app_settings")).data, SETTINGS_PASS_KEY) or {}
        r.check("the new value reads back (get_app_settings)", e1.get("value") == (not v0))
        vs = (await a.call("get_view_state")).data or {}
        r.check("it takes effect at once (get_view_state toggles)",
                (vs.get("toggles") or {}).get(SETTINGS_PASS_KEY) == (not v0))
        c = await a.call("set_app_setting", {"key": SETTINGS_PASS_KEY, "value": v0})
        restored = r.check("set_app_setting back to the old value accepted", not c.error, c.where())
        if restored:
            ctx.note(AppSettings.KEY_SHOW_SCALE_BAR, _stored_bool(v0))
        e2 = _setting((await a.call("get_app_settings")).data, SETTINGS_PASS_KEY) or {}
        r.check("the old value reads back", e2.get("value") == v0)
        c = await a.call("set_app_setting", {"key": "dogfood_no_such_setting", "value": True})
        r.check("an unknown key is refused", c.error, c.where())
        _check_no_step(r, "the settings writes", h0, await a.history())
    finally:
        if not restored and not (await a.call(
                "set_app_setting", {"key": SETTINGS_PASS_KEY, "value": v0})).error:
            from open_garden_planner.app.settings import AppSettings

            ctx.note(AppSettings.KEY_SHOW_SCALE_BAR, _stored_bool(v0))


async def _wait_3d_ready(a: Agent, timeout: float) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    state: dict[str, Any] = {}
    while time.monotonic() < deadline:
        state = (await a.call("get_3d_state")).data or {}
        if state.get("engine_state") == "running" and state.get("picture_ready"):
            return state
        await asyncio.sleep(1.0)
    return state


async def _photo(a: Agent, r: PassReport, ctx: PassContext, st: dict[str, Any]) -> None:
    """One window-size ``save_3d_photo`` into the temp folder, read back from disk."""
    if not r.check("the 3D engine runs and a picture is ready",
                   st.get("engine_state") == "running" and st.get("picture_ready"),
                   f"engine_state={st.get('engine_state')} blocker={st.get('blocker')}"):
        return
    photo = ctx.tmp / "view" / "dogfood-photo.png"
    photo.parent.mkdir(parents=True, exist_ok=True)
    c = await a.call("save_3d_photo", {"file_path": str(photo), "size": "window"})
    r.check("save_3d_photo accepted", not c.error, c.where())
    data = photo.read_bytes() if photo.is_file() else b""
    r.check("the photo is a PNG on disk", data[:8] == b"\x89PNG\r\n\x1a\n", f"{len(data)} bytes")
    d = c.data if isinstance(c.data, dict) else {}
    r.check("the photo has a size", (d.get("width_px") or 0) > 0 and (d.get("height_px") or 0) > 0,
            f"{d.get('width_px')} x {d.get('height_px')}")


async def pass_view(a: Agent, r: PassReport, ctx: PassContext) -> None:
    """Zoom, switch to 3D, save one small photo, switch back, restore the zoom."""
    _check_listed(r, ctx, "view", ("get_view_state", "set_view_state", "set_workspace_mode",
                                   "get_3d_state", "save_3d_photo"))
    h0 = await a.history()
    v0 = (await a.call("get_view_state")).data or {}
    z0, centre0 = v0.get("zoom_factor"), v0.get("center") or {}
    z1 = other_zoom(z0)
    c = await a.call("set_view_state", {"zoom": z1})
    r.check("set_view_state (zoom) accepted", not c.error, c.where())
    v1 = (await a.call("get_view_state")).data or {}
    r.check("the zoom reads back", near(v1.get("zoom_factor"), z1, 1e-3),
            f"{v1.get('zoom_factor')} vs {z1}")

    m0 = ((await a.call("get_3d_state")).data or {}).get("mode")
    m1 = other_mode(m0)
    try:
        c = await a.call("set_workspace_mode", {"mode": m1})
        r.check(f"set_workspace_mode {m1} accepted", not c.error, c.where())
        st = (await _wait_3d_ready(a, VIEW3D_READY_TIMEOUT) if m1 == "3d"
              else (await a.call("get_3d_state")).data or {})
        r.check("the mode reads back", st.get("mode") == m1, str(st.get("mode")))
        if m1 == "3d":
            await _photo(a, r, ctx, st)
    finally:
        c = await a.call("set_workspace_mode", {"mode": m0 or "plan"})
        r.check(f"set_workspace_mode back to {m0} accepted", not c.error, c.where())
        st = (await _wait_3d_ready(a, VIEW3D_READY_TIMEOUT) if m0 == "3d"
              else (await a.call("get_3d_state")).data or {})
        r.check("the old mode reads back", st.get("mode") == m0, str(st.get("mode")))
        if m0 == "3d":
            await _photo(a, r, ctx, st)
        restore: dict[str, Any] = {"zoom": z0}
        if "x" in centre0 and "y" in centre0:
            restore.update(center_x=centre0["x"], center_y=centre0["y"])
        c = await a.call("set_view_state", restore)
        r.check("set_view_state (restore) accepted", not c.error, c.where())
        v2 = (await a.call("get_view_state")).data or {}
        r.check("the old zoom reads back", near(v2.get("zoom_factor"), z0, 1e-3),
                f"{v2.get('zoom_factor')} vs {z0}")
    _check_no_step(r, "the view changes", h0, await a.history())


async def pass_files(a: Agent, r: PassReport, ctx: PassContext) -> None:
    """Save, export (PNG, SVG, CSV, DXF) and save a template into a temp folder,
    read every file back, then empty the recent-plans list.

    Files are not undo steps; the temp folder is the run's own. The recent-plans
    list is the owner's: ``snapshot_settings`` took it before the app started and
    ``restore_settings`` puts it back after the app stops, as it always has.
    """
    _check_listed(r, ctx, "files", ("save_plan", "export_png", "export_svg", "export_csv",
                                    "export_dxf", "save_plan_as_template",
                                    "list_plan_templates", "list_recent_plans",
                                    "clear_recent_plans"))
    out = ctx.tmp / "files"
    out.mkdir(parents=True, exist_ok=True)
    h0 = await a.history()
    templates0 = (await a.call("list_plan_templates")).data

    saved = out / "dogfood-saved.ogp"
    c = await a.call("save_plan", {"file_path": str(saved)})
    r.check("save_plan accepted", not c.error, c.where())
    try:
        doc = json.loads(saved.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = {}
    r.check("the saved plan reads back with its location",
            bool((doc.get("location") or {}).get("latitude")), str(list(doc)[:12]))

    for tool, name, args, magic in (
        ("export_png", "dogfood.png", {"dpi": 72}, b"\x89PNG"),
        ("export_svg", "dogfood.svg", {}, b"<svg"),
        ("export_csv", "dogfood.csv", {"kind": "plant_list"}, b""),
        ("export_dxf", "dogfood.dxf", {}, b"SECTION"),
    ):
        path = out / name
        c = await a.call(tool, {"file_path": str(path), **args})
        r.check(f"{tool} accepted", not c.error, c.where())
        data = path.read_bytes() if path.is_file() else b""
        r.check(f"{tool} wrote a readable file", bool(data) and magic in data[:4096],
                f"{len(data)} bytes")

    template = out / "dogfood-template.ogp"
    c = await a.call("save_plan_as_template", {"file_path": str(template)})
    r.check("save_plan_as_template accepted", not c.error, c.where())
    try:
        tdoc = json.loads(template.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        tdoc = {}
    r.check("the template reads back without the personal location",
            bool(tdoc) and not (tdoc.get("location") or {}).get("latitude"),
            str(list(tdoc)[:12]))
    r.check("a template saved to a path leaves the templates folder alone",
            (await a.call("list_plan_templates")).data == templates0)

    plans = ((await a.call("list_recent_plans")).data or {}).get("plans") or []
    r.check("the saved plan heads the recent list",
            bool(plans) and Path(str(plans[0].get("file_path"))).name == saved.name)
    from open_garden_planner.app.settings import AppSettings

    c = await a.call("clear_recent_plans")
    if r.check("clear_recent_plans accepted", not c.error, c.where()):
        ctx.note(AppSettings.KEY_RECENT_FILES, [])
    r.check("clear_recent_plans reports what it cleared",
            ((c.data or {}).get("cleared_count") or 0) >= 1 if isinstance(c.data, dict) else False)
    after = ((await a.call("list_recent_plans")).data or {}).get("plans")
    r.check("the recent list reads back empty", after == [], f"{len(after or [])} plans")
    _check_no_step(r, "the file writes", h0, await a.history())


PASSES: dict[str, Callable[[Agent, PassReport, PassContext], Any]] = {
    "core": pass_core, "cad": pass_cad, "garden": pass_garden, "library": pass_library,
    "settings": pass_settings, "view": pass_view, "files": pass_files,
}


async def list_toolsets(port: int, token: str) -> dict[str, set[str]]:
    """Tool names per toolset as the live exe lists them with ``?toolsets=<name>``."""
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client as http_client

    listed: dict[str, set[str]] = {}
    for name in TOOLSET_ORDER:
        url = f"http://127.0.0.1:{port}/mcp?token={token}&toolsets={name}"
        async with http_client(url) as (rd, wr, _), ClientSession(rd, wr) as session:
            await session.initialize()
            listed[name] = {t.name for t in (await session.list_tools()).tools}
    return listed


def expected_toolsets() -> dict[str, set[str]]:
    """Tool names per toolset from THIS checkout's registry (writes on).

    Compared with what the exe lists, it also proves the exe was built from
    this source and not from a stale ``dist/``.
    """
    from open_garden_planner.agent_api.providers import stub_dispatcher
    from open_garden_planner.agent_api.server import build_server

    mcp = build_server(stub_dispatcher(), writes_enabled=True, write_token="dogfood-expected")  # nosec B106
    out: dict[str, set[str]] = {}
    for x in mcp.registrations:
        if x.kind == "tool" and x.toolset:
            out.setdefault(x.toolset, set()).add(x.name)
    return out


async def drive_toolsets(port: int, token: str, ctx: PassContext) -> dict[str, Any]:
    """Run every toolset pass on its own session; one pass failing never hides the rest."""
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client as http_client

    result: dict[str, Any] = {"reports": {}, "errors": []}
    try:
        ctx.listed = await list_toolsets(port, token)
    except Exception as exc:
        result["errors"].append(f"toolset listing raised {exc!r}")
    result["listed"] = {k: sorted(v) for k, v in ctx.listed.items()}
    url = f"http://127.0.0.1:{port}/mcp?token={token}"
    for name in TOOLSET_ORDER:
        report = PassReport(name)
        try:
            async with http_client(url) as (rd, wr, _), ClientSession(rd, wr) as session:
                await session.initialize()
                await PASSES[name](Agent(session), report, ctx)
        except Exception as exc:
            report.check("the pass ran to its end", False,
                         f"{type(exc).__name__}: {exc}"[:300])
        result["reports"][name] = report.checks
    return result


def report_toolsets(out: dict[str, Any], expected: dict[str, set[str]] | None) -> bool:
    """Print every toolset pass's checks and the summary; return whether all passed."""
    c = Checker()
    tr = out.get("toolsets") or {}
    for e in tr.get("errors") or []:
        print("  ERROR " + e)
        c.ok = False
    listed = {k: set(v) for k, v in (tr.get("listed") or {}).items()}
    print("\n=== toolset listing (?toolsets=<name>, live exe vs this checkout) ===")
    for name in TOOLSET_ORDER:
        want = (expected or {}).get(name, set())
        got = listed.get(name, set())
        c(f"{name}: {len(got)} tools listed, same as the registry",
          bool(got) and got == want,
          f"missing {sorted(want - got)[:8]} extra {sorted(got - want)[:8]}")
    reports: dict[str, list[tuple[str, bool, str]]] = tr.get("reports") or {}
    for name in TOOLSET_ORDER:
        print(f"\n=== toolset pass: {name} ===")
        checks = reports.get(name) or []
        if not checks:
            c("the pass ran", False, "no checks recorded")
        for label, ok, detail in checks:
            c(label, ok, detail)
    print("\n=== toolset summary ===")
    lines, all_ok = summarise_toolsets(reports)
    for line in lines:
        print(line)
    return c.ok and all_ok


# --------------------------------------------------------------------------- #
# the owner's library files: backed up before the app starts, checked after
# --------------------------------------------------------------------------- #

LIBRARY_FILES: tuple[str, ...] = ("plant_lists.json", "custom_plants.json")

#: The run's on-disk backup: ``manifest.json`` (the raw settings keys, which
#: library files existed and when it was written), ``library/<file>`` (their
#: bytes) and ``run_values.json`` (the values the run itself stored, appended as it
#: goes). It exists from before the app starts until a verified restore, so a hard
#: kill leaves it for ``--repair``, and its presence stops the next run from starting.
BACKUP_MANIFEST = "manifest.json"
RUN_VALUES = "run_values.json"


def dogfood_root() -> Path:
    """The script's own per-user folder; not ``%TEMP%``, which Storage Sense may empty."""
    base = os.environ.get("LOCALAPPDATA")
    return (Path(base) if base else Path.home() / ".local" / "state") / "ogp-dogfood"


def backup_dir() -> Path:
    return dogfood_root() / "backup"


def legacy_backup_dir() -> Path:
    """Where an earlier version of this script kept its backup (read by ``--repair``)."""
    return Path(os.environ.get("TEMP", ".")) / "ogp-dogfood" / "backup"


def existing_backups() -> list[Path]:
    return [d for d in (backup_dir(), legacy_backup_dir()) if d.exists()]


def backup_exists(folder: Path) -> bool:
    return folder.exists()


def write_backup(folder: Path, raw: dict[str, Any], library: dict[str, bytes | None]) -> None:
    """Write the backup; the manifest goes last, so a manifest means a whole backup.

    Raises (``TypeError`` for a value it cannot store, ``OSError``) rather than
    start a run it could not undo.
    """
    settings = {k: encode_raw(v) for k, v in raw.items()}  # before anything is written
    (folder / "library").mkdir(parents=True, exist_ok=True)
    for name, data in library.items():
        if data is not None:
            (folder / "library" / name).write_bytes(data)
    manifest = {"settings": settings, "written_at": time.time(),
                "library": {name: data is not None for name, data in library.items()}}
    tmp = folder / (BACKUP_MANIFEST + ".tmp")
    tmp.write_text(json.dumps(manifest), encoding="utf-8")
    tmp.replace(folder / BACKUP_MANIFEST)


def note_run_value(folder: Path, key: str, value: Any) -> None:
    """Append a value the run stores under ``key`` to the backup's journal."""
    path = folder / RUN_VALUES
    try:
        journal = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        journal = {}
    journal.setdefault(key, []).append(encode_raw(value))
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(journal), encoding="utf-8")
    tmp.replace(path)


def _is_scratch_path(path: object) -> bool:
    low = str(path).lower()
    return "ogp-dogfood" in low or "ogp-verify" in low


#: The journal entry for plant-list NAMES the run created or swept (not a settings key).
LIST_NAMES_KEY = "@plant_list_names"

#: The keys whose run value is journalled when the run stores it (the live run notes
#: the Agent API keys around ``apply_settings``).
RUN_SET_AGENT_KEYS: tuple[str, ...] = ("agent_api/enabled", "agent_api/writes_enabled",
                                       "agent_api/port")


def key_explanations() -> dict[str, str]:
    """How ``--repair`` tells the run's value of each backed-up key from the owner's.

    ``journal``: the value the run last stored is journalled. ``journal+scratch``: also
    the run's own scratch plans may appear in it. ``never``: the run does not change
    the key, so only the backed-up value is explained. A guard test checks this
    covers every key in :func:`raw_setting_keys` and that each journal key is noted.
    """
    from open_garden_planner.app.settings import AppSettings

    out = dict.fromkeys(RUN_SET_AGENT_KEYS, "journal")
    out[AppSettings.KEY_SHOW_SCALE_BAR] = "journal"
    out[AppSettings.KEY_RECENT_FILES] = "journal+scratch"
    out[SPLITTER_SETTINGS_KEY] = "never"
    return out


def run_explains_key(key: str, live: Any, backed_up: Any, run_values: list[Any]) -> bool:
    """Whether a key's live value is the owner's backed-up value or the one the run left.

    Only the LAST journalled value counts: it is the one the run stored last. The
    recent-plans list is also explained when every entry is either the owner's or one
    of the run's scratch plans (opening and saving them is how the run adds them).
    """
    if live == backed_up or (run_values and live == run_values[-1]):
        return True
    if key.endswith("recent_files") and isinstance(live, list):
        owner = set(backed_up) if isinstance(backed_up, list) else set()
        return all(x in owner or _is_scratch_path(x) for x in live)
    return False


def _strip_lists(data: Any, drop: Callable[[str], bool]) -> Any:
    if isinstance(data, dict) and isinstance(data.get("lists"), list):
        data = dict(data)
        data["lists"] = [pl for pl in data["lists"] if not (
            isinstance(pl, dict) and drop(str(pl.get("name", ""))))]
    return data


def _strip_dogfood_lists(data: Any) -> Any:
    """Without every ``DOGFOOD-`` list (the owner's explicit clean-up, not a rule)."""
    return _strip_lists(data, lambda n: n.startswith(DOGFOOD_PREFIX))


def run_explains_file(name: str, live: bytes | None, backed_up: bytes | None,
                      run_lists: Iterable[str] = ()) -> bool:
    """Whether a library file is the owner's backed-up content, give or take the
    plant lists the run journalled by exact name (created or swept; any formatting)."""
    if live == backed_up:
        return True
    if live is None or backed_up is None:
        return False
    try:
        a, b = json.loads(live), json.loads(backed_up)
    except ValueError:
        return False
    if name == "plant_lists.json":
        names = set(run_lists)
        a, b = _strip_lists(a, names.__contains__), _strip_lists(b, names.__contains__)
    return bool(a == b)


def backup_conflicts(folder: Path, store: Any, library_dir: Path) -> list[str]:
    """What changed since the backup that the run cannot explain: the owner's newer
    work, which a restore would overwrite. Names only, never values."""
    manifest = json.loads((folder / BACKUP_MANIFEST).read_text(encoding="utf-8"))
    try:
        journal = json.loads((folder / RUN_VALUES).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        journal = {}
    written_at = float(manifest.get("written_at") or 0)
    out: list[str] = []
    if "written_at" not in manifest:
        out.append("the backup is in the old format (no journal of the run's own values), "
                   "so the run's changes cannot be told from the owner's")
    run_lists = [str(decode_raw(v)) for v in journal.get(LIST_NAMES_KEY) or []]
    for key, enc in (manifest.get("settings") or {}).items():
        live = store.value(key) if store.contains(key) else MISSING
        run_values = [decode_raw(v) for v in journal.get(key) or []]
        if not run_explains_key(key, live, decode_raw(enc), run_values):
            out.append(f"settings key {key} differs from the backup and from what the run set")
    for name, existed in (manifest.get("library") or {}).items():
        path = library_dir / name
        live = path.read_bytes() if path.is_file() else None
        old = (folder / "library" / name).read_bytes() if existed else None
        newer = path.is_file() and path.stat().st_mtime > written_at
        if not run_explains_file(name, live, old, run_lists):
            out.append(f"library file {name} changed since the backup"
                       + (" (modified after it was written)" if newer else ""))
    return out


def save_replaced(root: Path, store: Any, keys: Iterable[str], library_dir: Path,
                  names: Iterable[str]) -> Path:
    """Copy what a restore is about to overwrite (live keys, live library files) to
    ``root/replaced-<timestamp>/`` and return that folder. The token is never copied."""
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    folder = root / f"replaced-{stamp}"
    n = 1
    while folder.exists():
        n += 1
        folder = root / f"replaced-{stamp}-{n}"
    (folder / "library").mkdir(parents=True)
    raw = {k: encode_raw(store.value(k) if store.contains(k) else MISSING) for k in keys}
    (folder / "settings.json").write_text(json.dumps(raw), encoding="utf-8")
    for name in names:
        if Path(name).name == name and (library_dir / name).is_file():
            shutil.copy2(library_dir / name, folder / "library" / name)
    return folder


def restore_backup(folder: Path, store: Any, library_dir: Path,
                   force: bool = False) -> tuple[list[str], bool]:
    """Put back every backed-up settings key and library file, then delete the backup.

    Refuses (changing nothing) when something changed since the backup that the run
    cannot explain, which is the owner's later work, unless ``force``. Before it
    overwrites anything it copies the live keys and files to a ``replaced-*`` folder
    in :func:`dogfood_root` (also for a legacy ``%TEMP%`` backup). A backup without a manifest was cut off while it was
    written, before any setting changed: it is only removed. The backup is kept when
    anything fails. NEVER raises.
    """
    lines: list[str] = []
    try:
        manifest_path = folder / BACKUP_MANIFEST
        if not manifest_path.is_file():
            shutil.rmtree(folder)
            return ["incomplete backup (written before anything changed): removed"], True
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        conflicts = backup_conflicts(folder, store, library_dir)
        for c in conflicts:
            lines.append(("overwriting: " if force else "newer than the backup: ") + c)
        if conflicts and not force:
            lines.append("REFUSED: the backup is older than the owner's work above, and "
                         "restoring it would overwrite that work. Check it, then run "
                         "--repair --force to restore the backup anyway (the current "
                         "state is copied aside first).")
            return lines, False
        settings = manifest.get("settings") or {}
        names = list((manifest.get("library") or {}).keys())
        if any(Path(n).name != n for n in names):
            raise ValueError("a library entry is not a plain file name")
        kept = save_replaced(dogfood_root(), store, settings.keys(), library_dir, names)
        lines.append(f"the state it replaces is copied to {kept}")
        raw = {k: decode_raw(v) for k, v in settings.items()}
        apply_raw(store, raw)
        store.sync()
        lines.append(f"settings: {len(raw)} keys put back")
        for name, existed in (manifest.get("library") or {}).items():
            target = library_dir / name
            if existed:
                target.write_bytes((folder / "library" / name).read_bytes())
            else:
                target.unlink(missing_ok=True)
            lines.append(f"library: {name} put back")
        shutil.rmtree(folder)
        lines.append("backup removed")
        return lines, True
    except Exception as exc:
        lines.append(f"restore FAILED ({type(exc).__name__}); the backup is kept in {folder}")
        return lines, False


def remove_dogfood_lists(library_dir: Path, root: Path) -> tuple[list[str], int]:
    """Delete every ``DOGFOOD-`` plant list from ``plant_lists.json`` (app closed),
    after copying the file to a ``replaced-*`` folder. Returns (lines, removed)."""
    path = library_dir / "plant_lists.json"
    if not path.is_file():
        return ["plant_lists.json: none"], 0
    data = json.loads(path.read_text(encoding="utf-8"))
    kept = _strip_dogfood_lists(data)
    removed = len(data.get("lists") or []) - len(kept.get("lists") or [])
    if not removed:
        return [f"plant_lists.json: no {DOGFOOD_PREFIX} list"], 0
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    copy = root / f"replaced-{stamp}-lists"
    copy.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, copy / path.name)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(kept, indent=2), encoding="utf-8")
    tmp.replace(path)
    return [f"plant_lists.json: removed {removed} {DOGFOOD_PREFIX} list(s); "
            f"the old file is copied to {copy}"], removed


def backup_library_files(folder: Path) -> dict[str, bytes | None]:
    """The bytes of each library file (None when it does not exist)."""
    return {n: ((folder / n).read_bytes() if (folder / n).is_file() else None)
            for n in LIBRARY_FILES}


def library_verdict(before: bytes | None, after: bytes | None) -> str:
    """``identical``, ``same-content`` (parsed JSON equal, bytes differ) or ``changed``."""
    if before == after:
        return "identical"
    if before is None or after is None:
        return "changed"
    try:
        same = json.loads(before) == json.loads(after)
    except ValueError:
        same = False
    return "same-content" if same else "changed"


def restore_library_files(folder: Path, backup: dict[str, bytes | None]) -> tuple[list[str], bool]:
    """Compare each library file with its backup and put the old bytes back.

    A ``changed`` verdict is a FAIL (the run's cleanup left something behind);
    ``same-content`` is a rewrite in today's format and passes. Either way the
    owner's exact bytes go back. NEVER raises.
    """
    lines: list[str] = []
    ok = True
    for name, old in backup.items():
        path = folder / name
        try:
            now = path.read_bytes() if path.is_file() else None
            verdict = library_verdict(old, now)
            ok = ok and verdict != "changed"
            if verdict != "identical":
                if old is None:
                    path.unlink(missing_ok=True)
                else:
                    path.write_bytes(old)
            lines.append(f"{name}: {verdict}"
                         + ("" if verdict == "identical" else " (owner's bytes put back)"))
        except OSError as exc:
            ok = False
            lines.append(f"{name}: restore FAILED ({type(exc).__name__})")
    return lines, ok


# --------------------------------------------------------------------------- #
# checks
# --------------------------------------------------------------------------- #

class Checker:
    def __init__(self) -> None:
        self.ok = True

    def __call__(self, label: str, cond: bool, detail: str = "") -> None:
        self.ok = self.ok and bool(cond)
        print(("  OK   " if cond else "  FAIL ") + label
              + (("  -- " + detail) if detail and not cond else ""))


def run_checks(out: dict) -> bool:
    c = Checker()
    if out["errors"]:
        for e in out["errors"]:
            print("  ERROR " + e)
        c.ok = False

    if True:
        print("\n=== transport sanity ===")
        c("create_object succeeded", not out.get("create_error"), str(out.get("create_text", "")))
        c("suggest_succession did not error", not out.get("suggest_error"))
        c("gaps call did not error", not out.get("gaps_error"), str(out.get("gaps_text", "")))

        print("\n=== surface ===")
        for t in ("get_succession_plan", "find_succession_gaps",
                  "suggest_succession", "set_succession_plan"):
            c(f"{t} registered", t in out.get("tools", []))
        c("plan-succession prompt registered", "plan-succession" in out.get("prompts", []))

        print("\n=== reads ===")
        p = out.get("plan_before") or {}
        c("get_succession_plan no error", not out.get("plan_before_error"),
          str(out.get("plan_before_text", "")))
        c("has_plan False on a fresh bed", p.get("has_plan") is False)
        c("coverage 'full' with a location", p.get("coverage") == "full", str(p.get("coverage")))
        c("four season segments", [s["segment"] for s in p.get("segments", [])] ==
          ["early_spring", "late_spring", "summer", "fall"],
          str([s.get("segment") for s in p.get("segments", [])]))

        print("\n=== gaps ===")
        gaps = out.get("gaps") or []
        c("four gaps", len(gaps) == 4, f"{len(gaps)} gaps (error={out.get('gaps_error')})")
        days: list = []
        for g in gaps:
            cur, end = datetime.date.fromisoformat(g["start_date"]), datetime.date.fromisoformat(g["end_date"])
            while cur <= end:
                days.append(cur)
                cur += datetime.timedelta(days=1)
        # The declared `days` must match the range it claims, otherwise the
        # disjointness assertion below could be reading a wrong field.
        bad = [g for g in gaps
               if g["days"] != (datetime.date.fromisoformat(g["end_date"])
                                - datetime.date.fromisoformat(g["start_date"])).days + 1]
        c("each gap's `days` matches its own range", not bad, str(bad)[:200])
        c("gap days never overlap", len(days) == len(set(days)),
          f"{len(days)} expanded days vs {len(set(days))} distinct")

        # GROUND TRUTH: empty_plan() authored last_spring_frost=04-15 and
        # first_fall_frost=10-15. Derive the expected season bounds here with
        # plain date arithmetic rather than the app's own helper, so a uniform
        # off-by-N in frost handling cannot pass (the write uses the same window,
        # so a shifted window would otherwise be self-consistent and invisible).
        if gaps:
            g0 = gaps[0]["start_date"]
            yr = int(g0[:4])
            last_frost = datetime.date(yr, 4, 15)
            fall_frost = datetime.date(yr, 10, 15)
            expect_first = (last_frost - datetime.timedelta(weeks=8)).isoformat()
            expect_last = (fall_frost + datetime.timedelta(weeks=2)).isoformat()
            c("first window starts 8 weeks before last frost",
              gaps[0]["start_date"] == expect_first,
              f"{gaps[0]['start_date']} != {expect_first}")
            c("last window ends 2 weeks after first fall frost",
              gaps[-1]["end_date"] == expect_last,
              f"{gaps[-1]['end_date']} != {expect_last}")
            # Disjoint clip: the first window stops a day short of the shared
            # boundary that late_spring starts on.
            expect_first_end = (last_frost - datetime.timedelta(weeks=2)
                                - datetime.timedelta(days=1)).isoformat()
            c("first window ends a day before the boundary (disjoint clip)",
              gaps[0]["end_date"] == expect_first_end,
              f"{gaps[0]['end_date']} != {expect_first_end}")
            c("windows carry the four segment labels in order",
              [g["segment"] for g in gaps] ==
              ["early_spring", "late_spring", "summer", "fall"],
              str([g.get("segment") for g in gaps]))

        print("\n=== suggestions ===")
        s = out.get("suggestions") or []
        c("suggestions returned", len(s) > 0, f"{len(s)} suggestions")
        if s:
            c("carries species_key", bool(s[0].get("species_key")))
            # `isinstance(False, bool)` is True, so a bare type check proves
            # nothing about the fit logic. Assert the CONSISTENCY instead: a
            # candidate fits iff its maturity is known and within the window.
            gap_days = out.get("suggest_gap_days") or 0
            consistent = True
            detail = ""
            for cand in s:
                m = cand.get("days_to_maturity")
                expect = isinstance(m, int) and gap_days and m <= gap_days
                if bool(cand.get("fits_window")) != bool(expect):
                    consistent = False
                    detail = (f"{cand.get('species_key')}: fits_window="
                             f"{cand.get('fits_window')!r} but maturity={m!r} "
                             f"in a {gap_days}-day window")
                    break
            c("fits_window agrees with maturity + window", consistent, detail)
            c("at least one confirmed fit", any(x.get("fits_window") for x in s))
            # Documented order: fits first, then shortest maturity, then key.
            keyed = [(not x.get("fits_window"),
                      x.get("days_to_maturity") if isinstance(x.get("days_to_maturity"), int)
                      else 10**6,
                      x.get("species_key") or "") for x in s]
            c("results follow the documented rank order", keyed == sorted(keyed),
              str([x.get("species_key") for x in s]))
            out["top_suggestion"] = s[0].get("name")
            print(f"       top: {s[0].get('name')} (family={s[0].get('family')}, "
                  f"{s[0].get('days_to_maturity')}d, fits={s[0].get('fits_window')}) "
                  f"of {len(s)} candidates in a {gap_days}-day window")

        print("\n=== write ===")
        c("write accepted", not out.get("write_error"), str(out.get("write_text", "")))
        wr = out.get("write_result") or {}
        c("WriteResult names the action", wr.get("action") == "set_succession_plan", str(wr)[:160])

        # THE read-back: acceptance alone would pass for a tool that returns
        # success while writing nothing, or writing the wrong dates.
        pw = out.get("plan_after_write") or {}
        ents = pw.get("entries") or []
        c("plan reads back as present", pw.get("has_plan") is True, str(pw.get("has_plan")))
        c("exactly one entry stored", len(ents) == 1, f"{len(ents)} entries")
        if ents:
            want = out.get("want_entry") or {}
            c("stored species_key matches", ents[0].get("species_key") == want.get("species_key"),
              f"{ents[0].get('species_key')!r} vs {want.get('species_key')!r}")
            c("stored dates match", (ents[0].get("start_date"), ents[0].get("end_date"))
              == (want.get("start_date"), want.get("end_date")),
              f"{(ents[0].get('start_date'), ents[0].get('end_date'))!r} vs "
                  f"{(want.get('start_date'), want.get('end_date'))!r}")

        filled = out.get("filled_window") or {}
        c("the written window is no longer a gap",
          not any(g["start_date"] == filled.get("start_date")
                  and g["end_date"] == filled.get("end_date")
                  for g in (out.get("gaps_after_write") or [])))

        b = out.get("hist_before") or {}
        a = out.get("hist_after") or {}
        delta = (a.get("undo_depth") or 0) - (b.get("undo_depth") or 0)
        c("exactly ONE undo step", delta == 1,
          f"before={b.get('undo_depth')} after={a.get('undo_depth')}")
        # NOT an English literal. Command descriptions are translated (the
        # "Commands" i18n context), so this reads "Folgepflanzung festlegen"
        # under a German UI. Assert the label exists, not what it says.
        label = (a.get("next_undo_text") or "").strip()
        c("undo step carries a label", bool(label), repr(a.get("next_undo_text")))

        print("\n=== undo ===")
        c("undo accepted", not out.get("undo_error"))
        pu = out.get("plan_after_undo") or {}
        c("undo removes the plan", pu.get("has_plan") is False, str(pu.get("has_plan")))
        c("undo restores the original gap set",
          len(out.get("gaps_after_undo") or []) == len(out.get("gaps") or []),
          f"{len(out.get('gaps_after_undo') or [])} vs {len(out.get('gaps') or [])}")

        print("\n=== delete ===")
        c("rewrite accepted", not out.get("rewrite_error"))
        rw = out.get("plan_after_rewrite") or {}
        c("rewrite reads back as present", rw.get("has_plan") is True, str(rw.get("has_plan")))
        c("delete accepted", not out.get("delete_error"))
        c("has_plan False again", (out.get("plan_after_delete") or {}).get("has_plan") is False)

        print("\n=== refusals ===")
        c("unknown bed refused", out.get("unknown_bed_error"), str(out.get("unknown_bed_text", "")))
        c("unknown bed says WHY", "no object with id" in (out.get("unknown_bed_text") or "").lower(),
          str(out.get("unknown_bed_text", "")))
        c("overlapping slots refused", out.get("overlap_error"), str(out.get("overlap_text", "")))
        c("overlap says WHY", "overlap" in (out.get("overlap_text") or "").lower(),
          str(out.get("overlap_text", "")))
        # The documented promise: a refusal leaves the plan AND the undo stack
        # untouched. An isError check cannot see a mutating refusal.
        pr = out.get("plan_after_refusals") or {}
        c("refusals left the plan deleted", pr.get("has_plan") is False, str(pr.get("has_plan")))
        ha = out.get("hist_after_refusals") or {}
        hb = out.get("hist_before_refusals") or {}
        c("refusals added no undo step",
          (ha.get("undo_depth") or 0) == (hb.get("undo_depth") or 0),
          f"{ha.get('undo_depth')} vs baseline {hb.get('undo_depth')}")

        print("\n=== prompt ===")
        # The empty-plan branch (fetched after the delete) must SAY there is no
        # plan; the with-plan branch must name a real ranked candidate.
        pn = out.get("prompt_no_plan") or ""
        c("empty-plan brief says so", "no succession plan" in pn.lower(), repr(pn[:100]))
        top = out.get("top_suggestion")
        pt = out.get("prompt_text") or ""
        if top:
            c("brief names the top ranked candidate", top in pt, repr(top))
        # A length test alone passes for any 41-char string. Require the CONTENT
        # a real brief must carry, which also proves the renderer received live
        # data rather than a stub.
        c("plan-succession renders", len(pt) > 200, repr(pt[:120]))
        c("prompt names the bed", out.get("bed_id", "\0") in pt, out.get("bed_id", ""))
        c("prompt carries the gap dates", bool(out.get("want_entry", {}).get("start_date") in pt),
          str(out.get("want_entry")))
        c("prompt tells the agent how to write back", "set_succession_plan" in pt)
    return c.ok


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", default=str(DEFAULT_EXE))
    ap.add_argument(
        "--emit-sample",
        action="store_true",
        help="Write a ready-to-open .ogp (bed + succession plan) and a PNG render "
             "of it, then print the paths. For the owner to look at, so they never "
             "have to make an MCP call themselves.",
    )
    ap.add_argument(
        "--repair",
        action="store_true",
        help="Put back the backup a hard-killed run left (settings keys and library "
             "files; not the token), or reset the documented defaults when there is none. "
             "Refuses when the owner's work is newer than the backup (see --force).",
    )
    ap.add_argument(
        "--force",
        action="store_true",
        help="With --repair: restore the backup even over newer work (copied aside first).",
    )
    ap.add_argument(
        "--remove-dogfood-lists",
        action="store_true",
        help="With --repair and no backup: delete DOGFOOD- plant lists an earlier run "
             "left (the file is copied aside first). The app must be closed.",
    )
    args = ap.parse_args()
    if (args.force or args.remove_dogfood_lists) and not args.repair:
        ap.error("--force and --remove-dogfood-lists only go with --repair")

    if args.repair:
        return repair(force=args.force, remove_lists=args.remove_dogfood_lists)

    if args.emit_sample:
        import tempfile

        folder = Path(os.environ.get("TEMP", tempfile.gettempdir())) / "ogp-dogfood"
        out = asyncio.run(emit_sample(0, "", folder))
        print(f"plan file : {out['ogp']}")
        print(f"render    : {out['png']}")
        print("EMIT: OK")
        return 0

    exe = Path(args.exe)
    if not exe.exists():
        print("FAIL: exe not built. Run:")
        print("  venv/Scripts/python.exe -m PyInstaller installer/ogp.spec --noconfirm")
        return 2

    # Everything printed from here on is redacted: the write token rides the
    # connect URL, so an exception repr or a traceback could carry it.
    stdout = RedactingStream(sys.stdout)
    stderr = RedactingStream(sys.stderr)
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        return _live_run(exe, [stdout, stderr])


def _library_dir() -> Path:
    from open_garden_planner.models.storage_paths import get_app_data_dir

    return Path(get_app_data_dir())


def repair(force: bool = False, remove_lists: bool = False) -> int:
    """Undo a hard-killed run: put the on-disk backup back, or reset the documented
    defaults when there is none. Refuses while Open Garden Planner runs."""
    refusal = instance_refusal()
    if refusal:
        print("REPAIR REFUSED: " + refusal)
        return 2
    backups = existing_backups()
    if backups:
        folder = backups[0]
        lines, ok = restore_backup(folder, _settings_store(), _library_dir(), force=force)
        for line in lines:
            print("repair: " + line)
        if ok:
            print("repair: the Agent API token is not backed up (a secret never goes to "
                  "disk); if a killed run left its scratch token, regenerate it in "
                  "Preferences")
        if ok and len(backups) > 1:
            print(f"repair: another backup remains in {backups[1]}; run --repair again")
        return 0 if ok else 1

    aside = save_replaced(dogfood_root(), _settings_store(),
                          (*RUN_SET_AGENT_KEYS, "recent_files"), _library_dir(), ())
    print(f"repair: the keys it resets are copied to {aside}")
    s, _app = _app_settings()
    print(f"no backup; resetting defaults (writes was {s.agent_api_writes_enabled})")
    s.agent_api_writes_enabled = False
    s.agent_api_port = 8765

    # Also drop scratch paths an earlier, less careful run left in the MRU
    # list. Only ever this harness's own temp dirs -- never a real plan.
    kept = [f for f in s.recent_files if not _is_scratch_path(f)]
    if len(kept) != len(s.recent_files):
        print(f"recent_files: removed {len(s.recent_files) - len(kept)} scratch entries")
        s.recent_files = kept
    s.sync()
    print(f"repaired: writes={s.agent_api_writes_enabled} port={s.agent_api_port} "
          f"(token left as-is)")
    lines, _n = (remove_dogfood_lists(_library_dir(), dogfood_root()) if remove_lists
                 else _count_dogfood_lists(_library_dir()))
    for line in lines:
        print("repair: " + line)
    return 0


def _count_dogfood_lists(library_dir: Path) -> tuple[list[str], int]:
    try:
        data = json.loads((library_dir / "plant_lists.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], 0
    n = len(data.get("lists") or []) - len(_strip_dogfood_lists(data).get("lists") or [])
    if not n:
        return [], 0
    return [f"plant_lists.json holds {n} {DOGFOOD_PREFIX} list(s) an earlier run left; "
            "run --repair --remove-dogfood-lists to delete them (copied aside first)"], n


async def drive_all(port: int, token: str, ctx: PassContext) -> dict[str, Any]:
    """The succession pass, then one pass per toolset; neither hides the other."""
    try:
        out = await drive(port, token)
    except Exception as exc:
        out = {"errors": [f"succession pass raised {type(exc).__name__}: {exc}"[:300]]}
    out["toolsets"] = await drive_toolsets(port, token, ctx)
    return out


def _live_run(exe: Path, streams: list[RedactingStream]) -> int:
    refusal = instance_refusal()
    if refusal:
        print("FAIL: " + refusal)
        return 2
    left = existing_backups()
    if left:
        print(f"FAIL: a backup from an earlier run is still in {left[0]}: that run did not "
              "finish its restore. Run this script with --repair first; a new run would "
              "back up the damaged state over the owner's.")
        return 2
    backups = backup_dir()

    tmp = Path(os.environ.get("TEMP", ".")) / "ogp-dogfood"
    tmp.mkdir(parents=True, exist_ok=True)
    plan = tmp / "dogfood.ogp"
    empty_plan(plan)
    run_id = uuid.uuid4().hex[:8]
    ctx = PassContext(tmp=tmp / f"run-{run_id}", run_id=run_id, listed={},
                      note=lambda key, value: note_run_value(backups, key, value))
    ctx.tmp.mkdir(parents=True, exist_ok=True)
    port = free_port()

    expected: dict[str, set[str]] | None = None
    try:
        expected = expected_toolsets()
    except Exception as exc:
        print(f"  ERROR could not build this checkout's registry: {type(exc).__name__}")

    library_dir = _library_dir()
    library_backup = backup_library_files(library_dir)
    before = snapshot_settings()
    try:
        write_backup(backups, before["raw"], library_backup)
    except Exception as exc:
        shutil.rmtree(backups, ignore_errors=True)  # nothing has changed yet
        print(f"FAIL: could not write the backup ({type(exc).__name__}); nothing was changed")
        return 2
    for st in streams:
        st.secrets.add(str(before.get("token") or ""))
    proc = None
    out: dict[str, Any] = {"errors": []}
    try:
        # Journalled before (what it is about to store) and after (as stored): the
        # last entry is what the run left, whatever the moment of a hard kill.
        for key, value in zip(RUN_SET_AGENT_KEYS, ("true", "true", port), strict=True):
            note_run_value(backups, key, value)
        token = apply_settings(port)
        for key, value in capture_raw(_settings_store(), RUN_SET_AGENT_KEYS).items():
            note_run_value(backups, key, value)
        for st in streams:
            st.secrets.add(token)
        # No redirection: the exe inherits this script's handles as it always
        # has (the windowed-exe stdout condition of #291 is part of what runs).
        proc = subprocess.Popen([str(exe), str(plan)])  # nosec B603
        wait_for_port(port, proc)
        out = asyncio.run(drive_all(port, token, ctx))
    except Exception as exc:
        out["errors"].append(f"harness error: {exc!r}")
        traceback.print_exc()
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()
        for line in restore_settings(before):
            print("settings: " + line)
        lib_lines, lib_ok = restore_library_files(library_dir, library_backup)
        for line in lib_lines:
            print("library: " + line)
        shutil.rmtree(ctx.tmp, ignore_errors=True)

    # Prove the restore rather than trust it: read the settings back.
    restore_ok = True
    try:
        again = snapshot_settings()
        for key, label in (("enabled", "enabled"), ("writes", "writes"), ("port", "port"),
                           ("token", "token"), ("recent", "recent plans"),
                           ("raw", "every changed settings key, as stored")):
            same = again.get(key) == before.get(key)
            restore_ok = restore_ok and same
            print(f"restore check: {label} {'restored' if same else 'DIFFERS'}")
    except Exception as exc:
        restore_ok = False
        print(f"restore check FAILED: {type(exc).__name__}")
    library_back = backup_library_files(library_dir) == library_backup
    if restore_ok and library_back:
        shutil.rmtree(backups, ignore_errors=True)
    else:
        print(f"restore check: the backup stays in {backups}; run with --repair")

    # Run the checks even when the harness errored: a partial result is more
    # informative than "FAIL" with no detail.
    ok = run_checks(out) and not out["errors"]
    toolsets_ok = report_toolsets(out, expected)
    print("\n=== restore ===")
    print(f"  {'OK   ' if restore_ok else 'FAIL '}settings, token and recent plans as before the run")
    print(f"  {'OK   ' if lib_ok else 'FAIL '}library files left unchanged by the run")
    leaks = sum(st.leaks for st in streams)
    print(f"  output writes that needed a secret redacted: {leaks}")
    ok = ok and toolsets_ok and restore_ok and lib_ok
    print("\nDOGFOOD: " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1

if __name__ == "__main__":
    sys.exit(main())
