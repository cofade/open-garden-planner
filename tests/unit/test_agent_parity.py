"""The agent parity gates G1, G2, G3 and G6 and the exemption label check (#814, ADR-084).

Two kinds of test, both needed:

- the gates run on the REAL repository and pass, and they demonstrably scanned it
  (a gate that scans nothing passes, so the anti-vacuity tests assert plausible
  numbers of modules, command classes and counted sites);
- one planted violation per gate, in a copy of the package under ``tmp_path``,
  fails with the exact message - proof that each gate can fail at all.

The detector rules (receiver names, aliases, bindings, the store partition) are
also tested on small source strings, like ``test_import_boundaries.py`` does.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest
from scripts import agent_parity_sources as sources
from scripts.check_agent_parity import (
    BASELINE,
    EXEMPTIONS,
    LABEL,
    OBSERVED,
    _count,
    against_base,
    check,
    compare_with_base,
    main,
    run,
    update_baseline,
    validate_exemptions,
)

pytestmark = pytest.mark.guard

REPO = Path(__file__).resolve().parents[2]
PACKAGE = REPO / sources.PACKAGE
PKG = sources.PACKAGE


# ------------------------------------------------------------------- helpers


def project(tmp_path: Path) -> Path:
    """A copy of the package's Python source and the two gate files."""
    root = tmp_path / "repo"
    for path in sources.python_files(PACKAGE):
        target = root / sources.PACKAGE / path.relative_to(PACKAGE)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    (root / "quality").mkdir()
    for rel in (BASELINE, EXEMPTIONS):
        shutil.copyfile(REPO / rel, root / rel)
    return root


def plant(root: Path, rel: str, text: str) -> Path:
    path = root / sources.PACKAGE / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def baseline(root: Path) -> dict:
    return json.loads((root / BASELINE).read_text(encoding="utf-8"))


def write_baseline(root: Path, data: dict) -> None:
    (root / BASELINE).write_text(json.dumps(data, indent=2), encoding="utf-8")


def count(root: Path, section: str, key: str) -> int:
    return baseline(root)[section].get(key, 0)


def tree_of(modules: dict[str, str]) -> sources.Tree:
    """A Tree over source strings, with a minimal command hierarchy underneath."""
    texts = {
        "core/commands.py": (
            "class Command:\n    def execute(self): ...\n"
            "class CommandManager:\n    def execute(self, command): ...\n"
            "class CreateItemCommand(Command): ...\n"
        ),
        **modules,
    }
    return sources.Tree(
        Path("."), {rel: sources.module_facts(rel, text) for rel, text in texts.items()}
    )


def stack_counts(source: str) -> tuple[dict[str, dict[str, int]], list[str]]:
    counts, errors = _count(tree_of({"ui/probe.py": source}), [])
    return counts.sections, errors


def _state(root: Path) -> dict[Path, tuple[int, int]]:
    return {
        path: (path.stat().st_mtime_ns, path.stat().st_size)
        for path in root.rglob("*")
        if path.is_file()
    }


@pytest.fixture(scope="module")
def _shared(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict, set]:
    """One copy per worker: a first read of a freshly written file is slow on
    Windows (measured ~30 ms a file under real-time scanning), so 500 of them per
    test would cost minutes. ``copy`` restores it after every test."""
    root = project(tmp_path_factory.mktemp("parity"))
    return root, _state(root), {p for p in root.rglob("*") if p.is_dir()}


@pytest.fixture
def copy(_shared: tuple[Path, dict, set]) -> Iterator[Path]:
    """The shared copy, put back exactly as it was after the test.

    Every planted test asserts its complete error list, so a copy that did not
    pass unmodified would show there (and in the test right below).
    """
    root, state, directories = _shared
    yield root
    now = _state(root)
    for path in now.keys() - state.keys():
        path.unlink()
    for path in sorted((p for p in root.rglob("*") if p.is_dir()), reverse=True):
        if path not in directories:
            path.rmdir()
    for path, stamp in list(state.items()):
        if now.get(path) != stamp:
            shutil.copyfile(REPO / path.relative_to(root), path)
            state[path] = (path.stat().st_mtime_ns, path.stat().st_size)


def test_the_unmodified_copy_passes(copy: Path) -> None:
    assert check(copy) == []


# --------------------------------------------------------- the real repository


def test_the_real_repository_passes() -> None:
    assert check(REPO) == []


def test_the_scan_actually_covers_the_package() -> None:
    """Anti-vacuity: a mis-resolved root or a detector that stopped matching passes."""
    report = run(REPO)
    assert report.modules >= 400, f"only {report.modules} modules scanned"
    assert report.modules == len(list(sources.python_files(PACKAGE)))
    assert report.command_classes >= 67
    tree = sources.scan(REPO)
    defined_in = {rel for rel, _line in tree.command_classes().values()}
    assert set(sources.COMMAND_MODULES) <= defined_in
    sections = report.counts.sections
    assert sum(sections["G1_constructions"].values()) > 100
    assert sections["G1_stack_calls"].keys() == {
        "execute", "register_applied", "register_applied_with_membership",
    }
    assert sections["G3_constructions"]["ChangePropertyCommand"] > 10
    owners = {key.split(".")[0] for key in sections["G2_writes"]}
    assert {
        "ProjectManager", "AppSettings", "SeedInventoryStore", "PlantListStore",
        "PlantLibrary", "UiStateStore", "GuildLibrary",
    } <= owners
    assert "ProjectManager.mark_dirty" in sections["G2_writes"]
    assert any(key.endswith("=") for key in sections["G2_writes"]), "no settings setter seen"


def test_g6_scans_the_operations_directory_when_it_exists() -> None:
    """G6 scans ``ui/operations/``; the planted test below proves it fails there."""
    report = run(REPO)
    directory = PACKAGE / sources.OPERATIONS_DIR
    if directory.is_dir():
        assert report.operations_modules >= 1
        assert report.operations_modules == len(list(sources.python_files(directory)))
    else:
        assert report.operations_modules == 0


def test_the_baseline_states_the_truth() -> None:
    """The committed numbers equal the live counts (the gate also enforces this)."""
    data = json.loads((REPO / BASELINE).read_text(encoding="utf-8"))
    counts = run(REPO).counts.sections
    for section, values in counts.items():
        assert data[section] == values, section
    assert data["_comment"].startswith("Shrink-only")


def test_the_exemption_list_is_valid_and_empty() -> None:
    data = json.loads((REPO / EXEMPTIONS).read_text(encoding="utf-8"))
    assert data == []
    assert validate_exemptions(data) == []


@pytest.mark.parametrize("receiver", sorted(sources.MANAGER_RECEIVERS))
def test_every_manager_receiver_is_still_used(receiver: str) -> None:
    """A receiver name nobody uses any more is an unwatched open door: drop it."""
    tree = sources.scan(REPO)
    uses = [
        site
        for module in tree.modules.values()
        for site in module.calls
        if site.name in sources.STACK_METHODS and site.receiver == receiver and site.nargs >= 1
    ]
    assert uses, f"{receiver} is no longer a command-manager receiver; drop it"


@pytest.mark.parametrize("receiver", sorted(sources.FOREIGN_RECEIVERS))
def test_every_foreign_receiver_is_still_needed(receiver: str) -> None:
    tree = sources.scan(REPO)
    mutators = {name for surface in sources.SURFACES for name in surface.mutators}
    assert any(
        site.receiver == receiver and site.name in mutators
        for module in tree.modules.values()
        for site in module.calls
    ), f"{receiver} no longer calls a surface's method name; drop it from FOREIGN_RECEIVERS"


def test_the_store_detector_finds_every_known_store() -> None:
    """Positive control of the partition: each listed store module is flagged."""
    tree = sources.scan(REPO)
    flagged = {
        rel for rel, module in tree.modules.items() if module.persistence_refs and module.writes
    }
    assert set(sources.STORE_MODULES) <= flagged
    assert flagged == set(sources.STORE_MODULES) | set(sources.NOT_STORE_MODULES)


# ------------------------------------------------------------------ G1 rules


@pytest.mark.parametrize("receiver", sorted(sources.MANAGER_RECEIVERS))
def test_each_manager_receiver_counts_a_push(receiver: str) -> None:
    spelled = f"scene.{receiver}" if receiver.endswith("()") else f"self.{receiver}"
    sections, errors = stack_counts(f"def f(self, scene, cmd):\n    {spelled}.execute(cmd)\n")
    assert errors == []
    assert sections["G1_stack_calls"] == {"execute": 1}


def test_command_execute_without_argument_is_not_a_push() -> None:
    """``Command.execute()`` takes no argument; only ``manager.execute(cmd)`` is a push."""
    sections, errors = stack_counts("def f(cmd):\n    cmd.execute()\n")
    assert errors == [] and sections["G1_stack_calls"] == {}


def test_an_unknown_receiver_fails_closed() -> None:
    _sections, errors = stack_counts("def f(stack, cmd):\n    stack.execute(cmd)\n")
    assert errors == [
        f"{PKG}/ui/probe.py:2: G1: cannot tell whether stack.execute(...) pushes onto the "
        "undo stack. Fix: call the command manager under one of the names in "
        "MANAGER_RECEIVERS of scripts/agent_parity_sources.py, or list this receiver in "
        "NOT_MANAGER_RECEIVERS there with the reason it is not the command manager"
    ]


@pytest.mark.parametrize(
    ("label", "source", "expected"),
    [
        ("plain", "from x import CreateItemCommand\nCreateItemCommand(1)\n", 1),
        ("module attribute", "import x\nx.CreateItemCommand(1)\n", 1),
        ("import alias", "from x import CreateItemCommand as C\nC(1)\n", 1),
        ("assignment alias", "from x import CreateItemCommand\nMake = CreateItemCommand\nMake(1)\n", 1),
        # Known limit, asserted so the docstring cannot drift from it: a class
        # passed in as a value and called through a parameter is not seen.
        ("factory parameter (known limit)", "def f(cls):\n    return cls(1)\n", 0),
    ],
)
def test_construction_detector(label: str, source: str, expected: int) -> None:
    sections, _errors = stack_counts(source)
    assert sections["G1_constructions"].get("CreateItemCommand", 0) == expected, label


def test_the_helper_counts_under_any_spelling() -> None:
    sections, errors = stack_counts(
        "from x import register_applied_with_membership as reg\n"
        "import y\n"
        "reg(1, 2, 3, 4)\n"
        "y.register_applied_with_membership(1, 2, 3, 4)\n"
    )
    assert errors == []
    assert sections["G1_stack_calls"] == {"register_applied_with_membership": 2}


def test_an_indirect_subclass_defined_anywhere_is_a_command() -> None:
    tree = tree_of(
        {"ui/probe.py": "from x import CreateItemCommand\nclass Mine(CreateItemCommand): ...\n"}
    )
    assert set(tree.command_classes()) == {"CreateItemCommand", "Mine"}


# ------------------------------------------------------------- G1 planted


def test_planted_command_construction_fails_and_names_the_class(copy: Path) -> None:
    before = count(copy, "G1_constructions", "CreateItemCommand")
    plant(
        copy, "ui/planted.py",
        "from open_garden_planner.core.commands import CreateItemCommand\n\n"
        "def add(scene, item):\n    return CreateItemCommand(scene, item, 'x')\n",
    )
    errors = check(copy)
    assert len(errors) == 1, errors
    message = errors[0]
    assert (
        f"G1: CreateItemCommand is constructed {before + 1} times outside ui/operations/, "
        f"baseline {before}. Fix: build the command inside an operation in "
        f"{PKG}/ui/operations/ and call that operation from here (ADR-084); the baseline is "
        "never raised. Sites: "
    ) in message
    assert f"{PKG}/ui/planted.py:4" in message


def test_the_same_construction_inside_an_operation_is_not_counted(copy: Path) -> None:
    plant(copy, "ui/operations/__init__.py", "")
    plant(
        copy, "ui/operations/planted.py",
        "from open_garden_planner.core.commands import CreateItemCommand\n\n"
        "def add(ctx, item):\n    ctx.command_manager.execute(CreateItemCommand(ctx.scene, item, 'x'))\n",
    )
    assert check(copy) == []


def test_planted_stack_push_fails(copy: Path) -> None:
    before = count(copy, "G1_stack_calls", "execute")
    plant(copy, "ui/planted.py", "def push(view, cmd):\n    view.command_manager.execute(cmd)\n")
    errors = check(copy)
    assert len(errors) == 1, errors
    assert errors[0].startswith(f"{PKG}/") and (
        f"G1: execute is called {before + 1} times outside ui/operations/, baseline {before}. "
        f"Fix: push the command from an operation in {PKG}/ui/operations/"
    ) in errors[0]


def test_planted_command_class_outside_the_command_modules_fails(copy: Path) -> None:
    plant(
        copy, "ui/planted.py",
        "from open_garden_planner.core.commands import ChangePropertyCommand\n\n"
        "class SneakyCommand(ChangePropertyCommand):\n    pass\n\n"
        "def make(item):\n    return SneakyCommand(item, 'name', 1, 2)\n",
    )
    errors = check(copy)
    assert len(errors) == 1, errors
    assert (
        "G1: SneakyCommand is constructed 1 times outside ui/operations/, baseline 0."
    ) in errors[0]


# ---------------------------------------------------------------- G2 rules


@pytest.mark.parametrize(
    ("label", "source", "key"),
    [
        ("annotated parameter",
         "def f(pm2: ProjectManager):\n    pm2.set_location(None)\n", "ProjectManager.set_location"),
        ("global receiver name",
         "def f(self):\n    self._project_manager.mark_dirty()\n", "ProjectManager.mark_dirty"),
        ("getattr binding",
         "def f(w):\n    p = getattr(w, '_project_manager', None)\n    p.restore_dirty(True)\n",
         "ProjectManager.restore_dirty"),
        ("propagated binding",
         "class C:\n    def __init__(self, project_manager):\n        self._x = project_manager\n"
         "    def f(self):\n        self._x.set_plan_weather('sunny')\n",
         "ProjectManager.set_plan_weather"),
        ("accessor call", "def f(p):\n    get_seed_inventory().add(p)\n", "SeedInventoryStore.add"),
        ("bound accessor",
         "def f(p):\n    store = get_seed_inventory()\n    store.save()\n", "SeedInventoryStore.save"),
        ("settings setter", "def f():\n    get_settings().language = 'de'\n", "AppSettings.language="),
        ("bound settings setter",
         "def f():\n    s = get_settings()\n    s.show_labels = False\n", "AppSettings.show_labels="),
        ("settings method", "def f():\n    get_settings().clear_recent_files()\n",
         "AppSettings.clear_recent_files"),
    ],
)
def test_write_detector_counts(copy: Path, label: str, source: str, key: str) -> None:
    before = count(copy, "G2_writes", key)
    plant(copy, "ui/planted.py", source)
    errors = check(copy)
    assert len(errors) == 1, (label, errors)
    assert f"G2: {key} is written {before + 1} times outside ui/operations/, baseline {before}" in errors[0]


@pytest.mark.parametrize(
    ("label", "source"),
    [
        ("a command body is the undo path",
         "from open_garden_planner.core.commands import Command\n"
         "class C(Command):\n    def execute(self):\n        self._pm.set_location(None)\n"),
        ("a foreign object's own method",
         "class Sync:\n    def mark_dirty(self): ...\n    def f(self):\n        self.mark_dirty()\n"),
        ("the agent adapter",
         "def f(providers):\n    providers.set_succession_plan('a', {})\n"),
        # Known limit: a non-distinctive name (here `save`, which many classes
        # define) on a receiver no table explains is not counted.
        ("non-distinctive name, unknown receiver (known limit)",
         "def f(thing):\n    thing.save()\n"),
    ],
)
def test_write_detector_ignores(copy: Path, label: str, source: str) -> None:
    plant(copy, "ui/planted.py", source)
    assert check(copy) == [], label


def test_a_distinctive_write_on_an_unknown_receiver_fails_closed(copy: Path) -> None:
    plant(copy, "ui/planted.py", "def f(thing):\n    thing.set_task_status('t', 'done')\n")
    errors = check(copy)
    assert errors == [
        f"{PKG}/ui/planted.py:2: G2: cannot tell whether thing.set_task_status(...) writes "
        "ProjectManager. Fix: reach it through a name annotated or assigned as ProjectManager "
        "or one of project_manager, _project_manager, _pm, pm in this module, or add the "
        "receiver name to the ProjectManager entry of SURFACES in scripts/agent_parity_sources.py"
    ]


def test_planted_new_store_module_fails(copy: Path) -> None:
    plant(
        copy, "services/bookmarks.py",
        "import json\nfrom open_garden_planner.models.storage_paths import get_app_data_dir\n\n"
        "class BookmarkStore:\n    def save(self, data):\n"
        "        with open(get_app_data_dir() / 'b.json', 'w') as f:\n"
        "            json.dump(data, f)\n",
    )
    errors = check(copy)
    assert errors == [
        f"{PKG}/services/bookmarks.py:2: G2: this module reaches an app-wide location "
        "(get_app_data_dir) and writes (open at line 6), so it looks like a new app-wide store. "
        "Fix: add a SURFACES entry for its class and list the module in STORE_MODULES (its "
        "writes are then counted), or list it in NOT_STORE_MODULES with the reason it keeps no "
        "user data an action changes (scripts/agent_parity_sources.py)"
    ]


def test_planted_new_public_store_method_fails(copy: Path) -> None:
    path = copy / PKG / "models/seed_inventory.py"
    text = path.read_text(encoding="utf-8")
    anchor = "    def all(self)"
    assert anchor in text
    path.write_text(
        text.replace(anchor, "    def wipe(self) -> None:\n        self._packets = {}\n\n" + anchor),
        encoding="utf-8",
    )
    errors = check(copy)
    assert len(errors) == 1, errors
    assert "G2: SeedInventoryStore.wipe is a new public method; list it in the mutators" in errors[0]


# ------------------------------------------------------------------------ G3


def test_planted_property_command_counts_even_inside_an_operation(copy: Path) -> None:
    before = count(copy, "G3_constructions", "ChangePropertyCommand")
    plant(copy, "ui/operations/__init__.py", "")
    plant(
        copy, "ui/operations/planted.py",
        "from open_garden_planner.core.commands import ChangePropertyCommand\n\n"
        "def rename(ctx, item):\n    return ChangePropertyCommand(item, 'name', 'a', 'b')\n",
    )
    errors = check(copy)
    assert len(errors) == 1, errors
    assert (
        f"G3: ChangePropertyCommand is constructed {before + 1} times, baseline {before}. "
        "Fix: set the property through an existing operation; issue #816 moves every "
        "property change into one property table"
    ) in errors[0]


# ------------------------------------------------------------------------ G6


def test_planted_dialog_in_an_operation_fails(copy: Path) -> None:
    plant(copy, "ui/operations/__init__.py", "")
    plant(
        copy, "ui/operations/planted.py",
        "from PyQt6.QtWidgets import QMessageBox\n\n"
        "def ask(ctx):\n    box = QMessageBox()\n    return box.exec()\n",
    )
    report = run(copy)
    assert report.operations_modules == 2
    where = f"{PKG}/ui/operations/planted.py"
    assert report.errors == [
        f"{where}:1: G6: an operation references QMessageBox. Fix: an operation never opens a "
        "window; ask in the GUI handler and pass the answer as a parameter",
        f"{where}:4: G6: an operation references QMessageBox. Fix: an operation never opens a "
        "window; ask in the GUI handler and pass the answer as a parameter",
        f"{where}:5: G6: an operation calls exec(). Fix: an operation never runs a dialog or "
        "event loop; do that in the GUI handler",
    ]


@pytest.mark.parametrize("name", sorted(sources.DIALOG_NAMES))
def test_every_dialog_name_is_caught_as_a_module_attribute(name: str) -> None:
    facts = sources.module_facts("ui/operations/x.py", f"import w\nw.{name}.getText(1)\n")
    assert (2, name) in facts.dialog_refs


# ------------------------------------------------------------------ baseline


def test_a_raised_baseline_number_fails(copy: Path) -> None:
    data = baseline(copy)
    before = data["G1_constructions"]["CreateItemCommand"]
    data["G1_constructions"]["CreateItemCommand"] = before + 1
    write_baseline(copy, data)
    assert check(copy) == [
        f"{BASELINE}: G1: CreateItemCommand is constructed {before} times outside "
        f"ui/operations/, baseline {before + 1}; lower the baseline with --update-baseline"
    ]


def test_a_count_below_the_baseline_fails_until_lowered(copy: Path) -> None:
    report = run(copy)
    (section, key), sites = next(
        (k, v) for k, v in sorted(report.counts.sites.items()) if k[0] == "G1_constructions"
    )
    rel, line = sites[0].rsplit(":", 1)
    path = copy / rel
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    assert f"{key}(" in lines[int(line) - 1]
    lines[int(line) - 1] = lines[int(line) - 1].replace(f"{key}(", "dict(", 1)
    path.write_text("".join(lines), encoding="utf-8")
    before = count(copy, section, key)
    errors = check(copy)
    assert errors == [
        f"{BASELINE}: G1: {key} is constructed {before - 1} times outside ui/operations/, "
        f"baseline {before}; lower the baseline with --update-baseline"
    ]
    assert update_baseline(copy) == ([], True)
    assert count(copy, section, key) == before - 1
    assert check(copy) == []


def test_update_baseline_never_raises_a_number(copy: Path) -> None:
    original = (copy / BASELINE).read_text(encoding="utf-8")
    plant(copy, "ui/planted.py", "def f(view, cmd):\n    view.command_manager.execute(cmd)\n")
    problems, written = update_baseline(copy)
    assert not written and len(problems) == 1 and "G1: execute is called" in problems[0]
    assert (copy / BASELINE).read_text(encoding="utf-8") == original
    assert main(["--root", str(copy), "--update-baseline"]) == 1


def test_a_baseline_key_for_something_gone_fails(copy: Path) -> None:
    data = baseline(copy)
    data["G1_constructions"]["NoSuchCommand"] = 1
    write_baseline(copy, data)
    assert check(copy) == [
        f"{BASELINE}: G1_constructions.NoSuchCommand names nothing that exists any more; "
        "lower the baseline with --update-baseline"
    ]


def test_a_missing_baseline_fails_and_update_writes_it(copy: Path) -> None:
    (copy / BASELINE).unlink()
    assert check(copy) == [f"{BASELINE}: missing; create it with --update-baseline"]
    assert update_baseline(copy) == ([], True)
    assert check(copy) == []


# ------------------------------------------------------- live-preview list


def _live_preview_project(copy: Path, entry: dict) -> None:
    plant(
        copy, "ui/canvas/planted_handle.py",
        "from open_garden_planner.core.commands import ResizeItemCommand\n\n"
        "class Handle:\n    def release(self, item, old, new, apply):\n"
        "        cmd = ResizeItemCommand(item, old, new, apply)\n"
        "        self._command_manager.register_applied(cmd)\n",
    )
    data = baseline(copy)
    data["live_preview_exceptions"] = [entry]
    write_baseline(copy, data)


ENTRY = {
    "file": f"{PKG}/ui/canvas/planted_handle.py",
    "function": "Handle.release",
    "commands": ["ResizeItemCommand"],
    "reason": "the drag already resized the item; the command is registered at release",
}


def test_a_live_preview_exception_needs_an_operation_that_pushes_the_class(copy: Path) -> None:
    _live_preview_project(copy, ENTRY)
    errors = check(copy)
    assert errors[0] == (
        f"{BASELINE}: live_preview_exceptions[0]: ResizeItemCommand is pushed by no operation; "
        "an entry is allowed only for a command class that some operation also pushes (built "
        f"under {PKG}/ui/operations/ or observed in {OBSERVED})"
    )
    # The rejected entry exempts nothing: both sites are still counted.
    assert len(errors) == 3
    assert "G1: ResizeItemCommand is constructed" in errors[1]
    assert "G1: register_applied is called" in errors[2]


def test_a_live_preview_exception_holds_once_an_operation_pushes_it(copy: Path) -> None:
    _live_preview_project(copy, ENTRY)
    plant(copy, "ui/operations/__init__.py", "")
    plant(
        copy, "ui/operations/planted.py",
        "from open_garden_planner.core.commands import ResizeItemCommand\n\n"
        "def resize(ctx, item, old, new, apply):\n"
        "    ctx.command_manager.execute(ResizeItemCommand(item, old, new, apply))\n",
    )
    assert check(copy) == []


def test_observed_scenario_commands_also_validate_an_exception(copy: Path) -> None:
    _live_preview_project(copy, ENTRY)
    path = copy / OBSERVED
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"resize_object": ["ResizeItemCommand"]}), encoding="utf-8")
    assert check(copy) == []


def test_a_dead_live_preview_exception_fails(copy: Path) -> None:
    _live_preview_project(copy, {**ENTRY, "function": "Handle.press"})
    errors = check(copy)
    assert errors[0] == (
        f"{BASELINE}: live_preview_exceptions[0]: Handle.press in {PKG}/ui/canvas/"
        "planted_handle.py no longer constructs ResizeItemCommand; drop the dead exception"
    )


# ---------------------------------------------------------------- exemptions


def test_an_exemption_with_a_bad_category_fails(copy: Path) -> None:
    (copy / EXEMPTIONS).write_text(
        json.dumps([{"operation": "zoom_in", "category": "convenience", "reason": "view only"}]),
        encoding="utf-8",
    )
    assert check(copy) == [
        f"{EXEMPTIONS}: entry 0 (zoom_in): category 'convenience' is not allowed; the only "
        "categories are security, os_dialog, help, process"
    ]


@pytest.mark.parametrize(
    ("data", "fragment"),
    [
        ({}, "must be a JSON list"),
        ([{"operation": "x", "category": "help"}], "needs exactly the keys"),
        ([{"operation": "x", "category": "help", "reason": " "}], "give the reason in words"),
        ([{"operation": "", "category": "help", "reason": "r"}], "operation must name"),
        (
            [{"operation": "x", "category": "help", "reason": "r"}] * 2,
            "x is exempted twice",
        ),
    ],
)
def test_malformed_exemptions_fail(data: object, fragment: str) -> None:
    errors = validate_exemptions(data)
    assert len(errors) == 1 and fragment in errors[0]


def test_every_allowed_category_passes() -> None:
    entries = [
        {"operation": f"op_{c}", "category": c, "reason": "why"}
        for c in ("security", "os_dialog", "help", "process")
    ]
    assert validate_exemptions(entries) == []


# ------------------------------------------------------ against the base


EXEMPTION = {"operation": "show_about", "category": "help", "reason": "the About box"}


def test_a_new_exemption_without_the_label_fails() -> None:
    errors = compare_with_base("[]", json.dumps([EXEMPTION]), None, None, [], "origin/master")
    assert errors == [
        f"{EXEMPTIONS}: the exemption for 'show_about' is new against origin/master. Only the "
        f"owner approves an exemption, by applying the label {LABEL} to the pull request; "
        "agents never apply it"
    ]


def test_a_new_exemption_with_the_label_passes() -> None:
    assert compare_with_base("[]", json.dumps([EXEMPTION]), None, None, [LABEL], "b") == []


def test_a_changed_exemption_is_a_new_one() -> None:
    changed = {**EXEMPTION, "category": "process"}
    errors = compare_with_base(json.dumps([EXEMPTION]), json.dumps([changed]), None, None, [], "b")
    assert len(errors) == 1 and "'show_about' is new against b" in errors[0]


def test_a_removed_exemption_and_a_missing_base_file() -> None:
    assert compare_with_base(json.dumps([EXEMPTION]), "[]", None, None, [], "b") == []
    assert compare_with_base(None, "[]", None, None, [], "b") == []
    assert len(compare_with_base(None, json.dumps([EXEMPTION]), None, None, [], "b")) == 1


def test_a_baseline_number_raised_against_the_base_fails_whatever_the_labels() -> None:
    old = json.dumps({"G1_constructions": {"CreateItemCommand": 2}})
    new = json.dumps({"G1_constructions": {"CreateItemCommand": 3, "MoveItemsCommand": 1}})
    errors = compare_with_base("[]", "[]", old, new, [LABEL], "origin/master")
    assert errors == [
        f"{BASELINE}: G1_constructions.CreateItemCommand is 3 here and 2 on origin/master. A "
        "baseline number is never raised; build the change inside an operation",
        f"{BASELINE}: G1_constructions.MoveItemsCommand is 1 here and 0 on origin/master. A "
        "baseline number is never raised; build the change inside an operation",
    ]
    lowered = json.dumps({"G1_constructions": {"CreateItemCommand": 1}})
    assert compare_with_base("[]", "[]", old, lowered, [], "b") == []


def test_a_new_live_preview_exception_needs_the_label() -> None:
    old = json.dumps({"live_preview_exceptions": []})
    new = json.dumps({"live_preview_exceptions": [ENTRY]})
    errors = compare_with_base("[]", "[]", old, new, [], "b")
    assert len(errors) == 1 and "the live-preview exception for 'Handle.release' is new" in errors[0]
    assert compare_with_base("[]", "[]", old, new, [LABEL], "b") == []


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A git repository whose ``origin/master`` holds an empty exemption list."""
    root = tmp_path / "git"
    (root / "quality").mkdir(parents=True)
    (root / EXEMPTIONS).write_text("[]\n", encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "add", ".")
    _git(root, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
         "commit", "-q", "-m", "base")
    _git(root, "update-ref", "refs/remotes/origin/master", "HEAD")
    (root / EXEMPTIONS).write_text(json.dumps([EXEMPTION]), encoding="utf-8")
    return root


def _env(labels: object) -> dict[str, str]:
    return {
        "OGP_PR_EVENT": "pull_request",
        "OGP_PR_BASE_REF": "master",
        "OGP_PR_LABELS": json.dumps(labels),
    }


def test_against_the_real_git_base_without_and_with_the_label(repo: Path) -> None:
    errors, _note = against_base(repo, _env([]))
    assert len(errors) == 1 and "'show_about' is new against origin/master" in errors[0]
    errors, note = against_base(repo, _env(["enhancement", LABEL]))
    assert errors == [] and "origin/master" in note


def test_against_base_fails_closed(repo: Path) -> None:
    errors, _ = against_base(repo, {**_env([]), "OGP_PR_BASE_REF": "nope"})
    assert errors == ["origin/nope is not available; the CI step must fetch the base branch first"]
    errors, _ = against_base(repo, {**_env([]), "OGP_PR_LABELS": "not json"})
    assert len(errors) == 1 and errors[0].startswith("OGP_PR_LABELS must be")
    errors, _ = against_base(repo, {**_env([]), "OGP_PR_BASE_REF": ""})
    assert len(errors) == 1 and "OGP_PR_BASE_REF is empty" in errors[0]


def test_on_a_push_the_base_comparison_does_nothing(repo: Path) -> None:
    errors, note = against_base(repo, {"OGP_PR_EVENT": "push"})
    assert errors == [] and "not a pull request" in note


# ---------------------------------------------------------------- reporter


def test_main_reports_the_scan_and_fails_with_a_fix(copy: Path, capsys) -> None:
    assert main(["--root", str(copy)]) == 0
    out = capsys.readouterr().out
    assert "Agent parity: scanned " in out and "Agent parity gate passed." in out
    plant(copy, "ui/planted.py", "def f(view, cmd):\n    view.command_manager.execute(cmd)\n")
    assert main(["--root", str(copy)]) == 1
    out = capsys.readouterr().out
    assert "G1: execute is called" in out and "Agent parity gate failed: 1 problem(s)." in out
