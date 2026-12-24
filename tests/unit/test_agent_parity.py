"""The agent parity gates G1, G2, G3, G6 and G7 and the exemption label check (#814, #815,
ADR-084).

Two kinds of test, both needed:

- the gates run on the REAL repository and pass, and they demonstrably scanned it
  (a gate that scans nothing passes, so the anti-vacuity tests assert plausible
  numbers of modules, command classes and counted sites);
- one planted violation per gate, in a copy of the package under ``tmp_path``,
  fails with the exact message - proof that each gate can fail at all.

The detector rules (receiver names, aliases, bindings, the store partition) are
also tested on small source strings, like ``test_import_boundaries.py`` does.

Gate G7 (#815, ``scripts/agent_parity_gui_sources.py``) has the second half of the
file: the scanner's counts on small source strings (one test per counted form,
including a lambda slot, a ``functools.partial`` slot and a connection split over
two lines); the gate on a small project and on the real tree (a new undeclared site
of every baseline key fails, a count below the baseline fails until lowered, and
lowering refuses to raise a number); and the declarations (both, neither, an empty
reason, a non-literal value and an ``op=`` that names no operation each fail).
"""

from __future__ import annotations

import json
import shutil
import subprocess
import textwrap
from collections.abc import Iterator
from pathlib import Path

import pytest
from scripts import agent_parity_gui_sources as g7
from scripts import agent_parity_sources as sources
from scripts.check_agent_parity import (
    BASELINE,
    EXEMPTIONS,
    LABEL,
    OBSERVED,
    _count,
    _live_preview,
    against_base,
    check,
    compare_allow_lists,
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
    (root / OBSERVED).parent.mkdir(parents=True)
    # The observed scenario commands validate the live-preview exceptions.
    for rel in (BASELINE, EXEMPTIONS, OBSERVED):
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


_SHARED: list[tuple[Path, dict, set]] = []


def shared_copy(factory: pytest.TempPathFactory) -> tuple[Path, dict, set]:
    """One copy per worker process, shared by this module and
    ``test_agent_parity_tools.py``: a first read of a freshly written file is slow on
    Windows (measured ~30 ms a file under real-time scanning), so 500 of them per
    test would cost minutes. ``copy`` restores it after every test. (The session's
    ``tmp_path_factory`` keeps the folder for the whole session.)"""
    if not _SHARED:
        root = project(factory.mktemp("parity"))
        _SHARED.append((root, _state(root), {p for p in root.rglob("*") if p.is_dir()}))
    return _SHARED[0]


@pytest.fixture(scope="module")
def _shared(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict, set]:
    return shared_copy(tmp_path_factory)


@pytest.fixture
def copy(_shared: tuple[Path, dict, set]) -> Iterator[Path]:
    """The shared copy, put back exactly as it was after the test.

    Every planted test asserts its complete error list, so a copy that did not
    pass unmodified would show there (and in the test right below).
    """
    root, state, directories = _shared
    yield root
    restore(root, state, directories)


def restore(root: Path, state: dict[Path, tuple[int, int]], directories: set[Path]) -> None:
    """Put a copy made by ``project`` back as ``state`` recorded it."""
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
    # The construction sites of the whole package, inside ui/operations/ or not: the G1
    # count (outside only) shrinks by design as actions move into operations (64 after
    # package 2, #817-#820/#832), so it cannot carry the anti-vacuity bound.
    classes = set(tree.command_classes())
    every_site = sum(
        site.name in classes for module in tree.modules.values() for site in module.calls
    )
    assert every_site > 100, f"only {every_site} command construction sites found"
    # G1's own floor: 64 sites remain outside ui/operations/ after package 2. A detector
    # that stopped matching would report far fewer, and the baseline-equality test alone
    # would not notice once someone ran --update-baseline on the broken count. The floor
    # is lowered deliberately (here, with the count) as later packages move sites into
    # operations; it is never lowered to make a red scan pass. #826 group B measured 34;
    # #1257 removed the last outside MultiVertexMoveCommand (measured 31 afterward);
    # #1255 routed the Properties panel's Position fields through set_object_position,
    # and the panel's Size fields, the drill-down drag and the shape drawing tools
    # routed MoveItemsCommand/AlignItemsCommand/ResizeItemCommand (measured 27 after
    # the #1255/#1256/#1258 package: the two CreateItemCommand sites in
    # CanvasView.add_item/add_cancellable_item stay honestly counted for the
    # Text/Callout placement tools, which are an owner decision).
    g1_sites = sum(sections["G1_constructions"].values())
    assert g1_sites >= 27, f"only {g1_sites} G1 construction sites outside ui/operations/"
    # #1257 removed every outside register_applied_with_membership push; the routed
    # moves and creates removed four of the eight outside `execute` pushes, while
    # add_item, add_cancellable_item, the multi-selection drag commit and the
    # test-facing _update_plant_bed_relationships stay honestly counted (no trampoline).
    assert set(sections["G1_stack_calls"]) == {"execute", "register_applied"}
    assert sections["G1_stack_calls"]["execute"] == 4
    # execute_combined is a helper no @operation reaches, so its two command sites
    # are counted in G1_operation_sites again instead of being hidden behind
    # apply_object_move; only the journal delete helper also remains there.
    assert "ui/operations/objects.py::execute_combined::execute" in sections["G1_operation_sites"]
    assert "ui/operations/objects.py::execute_combined::CompoundCommand" in sections[
        "G1_operation_sites"
    ]
    # Since #816 the property table's one applicator is the only constructor (G3 is a
    # path rule): the scanner sees its sites there and counts none elsewhere.
    applicator = tree.modules["ui/object_property_apply.py"]
    assert sum(site.name == "ChangePropertyCommand" for site in applicator.calls) >= 3
    assert ("G3_constructions", "ChangePropertyCommand") not in report.counts.sites
    assert sections["G3_constructions"] == {}
    owners = {key.split(".")[0] for key in sections["G2_writes"]}
    # Lowered deliberately with the counts (#822): the plant-list store, the seed inventory
    # and the guild library are written from ui/operations/ only, so the scan counts nothing
    # outside it for them (their surfaces are still listed in SURFACES and STORE_MODULES,
    # which G2's partition check enforces). PlantLibrary keeps the plan load's
    # import_from_dict, so the scan still has to find it.
    assert {"ProjectManager", "AppSettings", "PlantLibrary", "UiStateStore"} <= owners
    assert owners.isdisjoint({"SeedInventoryStore", "PlantListStore", "GuildLibrary"})
    assert "PlantLibrary.import_from_dict" in sections["G2_writes"]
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


def test_the_exemption_list_is_valid_and_holds_only_the_geocoding_consent() -> None:
    """Two owner-approved exemptions (#1041, ADR-088): the user's consent to send an
    address to Google, and the GUI-only lookup click itself. Both have a GUI operation
    and, by design, no Agent API tool."""
    data = json.loads((REPO / EXEMPTIONS).read_text(encoding="utf-8"))
    assert [(e["operation"], e["category"]) for e in data] == [
        ("set_address_lookup_allowed", "security"),
        ("prepare_address_lookup", "security"),
    ]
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


def test_every_foreign_receiver_is_still_needed() -> None:
    """A loop, not a parametrisation: the list is empty since #813, and an empty
    parameter set would turn into a skip."""
    tree = sources.scan(REPO)
    mutators = {name for surface in sources.SURFACES for name in surface.mutators}
    for receiver in sorted(sources.FOREIGN_RECEIVERS):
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
        f"never raised. Sites ({before + 1}):\n    "
    ) in message
    assert f"\n    {PKG}/ui/planted.py:4" in message


def test_a_count_finding_leads_with_the_site_missing_from_the_base_and_caps_the_list() -> None:
    from scripts.check_agent_parity import SITE_CAP, _lead_site, _site_list

    old = [f"{PKG}/ui/a.py:{n}" for n in range(1, 30)]
    sites = [*old[:3], f"{PKG}/ui/b.py:7", *old[3:]]
    assert _lead_site(sites, old) == f"{PKG}/ui/b.py:7"
    # A line shift in a.py is no new site; a.py having one more site than the base is.
    assert _lead_site([*old, f"{PKG}/ui/a.py:99"], old) == f"{PKG}/ui/a.py:1"
    assert _lead_site(sites, None) == sites[-1]  # no git: the last site in scan order
    listed = _site_list(sites)
    assert listed.count("\n    ") == SITE_CAP + 1
    assert listed.endswith(f"\n    ... and {len(sites) - SITE_CAP} more")


def test_the_same_construction_inside_an_operation_is_not_counted(copy: Path) -> None:
    plant(copy, "ui/operations/__init__.py", "")
    plant(
        copy, "ui/operations/planted.py",
        "from open_garden_planner.core.commands import CreateItemCommand\n\n"
        "@operation()\n"
        "def add(ctx, item):\n    ctx.command_manager.execute(CreateItemCommand(ctx.scene, item, 'x'))\n",
    )
    # G4 is a different gate (a new operation needs a tool); this test is G1's rule.
    counts, errors = _count(sources.scan(copy), [])
    assert errors == []
    assert "ui/operations/planted.py::add::execute" not in counts.sections["G1_operation_sites"], (
        "an @operation's own construction must stay exempt"
    )


def _operation_counts(modules: dict[str, str]) -> tuple[dict[str, dict[str, int]], list[str]]:
    counts, errors = _count(tree_of(modules), [])
    return counts.sections, errors


def test_a_plain_helper_under_the_operations_directory_is_counted() -> None:
    """#1176 P1-9: the directory is not an exemption; an @operation is."""
    sections, errors = _operation_counts({
        "ui/operations/planted.py":
            "def sparkle(ctx, cmd):\n    ctx.command_manager.execute(cmd)\n",
    })
    assert errors == []
    assert sections["G1_operation_sites"] == {
        "ui/operations/planted.py::sparkle::execute": 1,
    }
    assert sections["G1_stack_calls"] == {}, "the site must not enter the outside count"


def test_a_helper_reached_by_an_operation_is_not_counted() -> None:
    sections, errors = _operation_counts({
        "ui/operations/planted.py":
            "@operation()\n"
            "def sparkle(ctx, cmd):\n    helper(ctx, cmd)\n\n"
            "def helper(ctx, cmd):\n    ctx.command_manager.execute(cmd)\n",
    })
    assert errors == [] and sections["G1_operation_sites"] == {}


def test_a_helper_reached_only_from_an_unreachable_helper_is_still_counted() -> None:
    sections, errors = _operation_counts({
        "ui/operations/planted.py":
            "def sparkle(ctx, cmd):\n    helper(ctx, cmd)\n\n"
            "def helper(ctx, cmd):\n    ctx.command_manager.execute(cmd)\n",
    })
    assert errors == []
    assert sections["G1_operation_sites"] == {
        "ui/operations/planted.py::helper::execute": 1,
    }, "reachability must start at @operation, not at any function"


def test_a_plain_helper_under_the_operations_directory_writing_a_store_is_counted() -> None:
    sections, errors = _operation_counts({
        "core/project.py":
            "class ProjectManager:\n    def set_location(self, location): ...\n",
        "ui/operations/planted.py":
            "def write(ctx):\n    ctx.project_manager.set_location({})\n",
    })
    assert errors == []
    assert sections["G2_operation_sites"] == {
        "ui/operations/planted.py::write::ProjectManager.set_location": 1,
    }


def test_the_named_live_edit_helper_is_recorded_in_the_baseline_and_curve_edit_is_routed() -> None:
    """Both old #1176-named live-edit helpers are routed now: #1257 routed curve edits,
    and #1255's panel resize route reaches register_live_edit_with_solve from
    resize_object (so neither is an unreached operation helper any more)."""
    keys = set(baseline(REPO)["G1_operation_sites"])
    assert (
        "ui/operations/constrained.py::register_live_edit_with_solve::CompoundCommand"
        not in keys
    )
    assert (
        "ui/operations/curve_edits.py::register_curve_edit::SetCurveGeometryCommand"
        not in keys
    )


def test_update_baseline_adds_a_new_key_from_a_widened_scan(copy: Path) -> None:
    """Only a section ABSENT from the baseline is bootstrapable; a present one is not."""
    data = baseline(copy)
    data.pop("G1_operation_sites", None)
    write_baseline(copy, data)
    plant(copy, "ui/operations/__init__.py", "")
    plant(
        copy, "ui/operations/planted.py",
        "def sparkle(ctx, cmd):\n    ctx.command_manager.execute(cmd)\n",
    )
    assert check(copy) != []
    assert update_baseline(copy) == ([], True)
    assert count(copy, "G1_operation_sites",
                 "ui/operations/planted.py::sparkle::execute") == 1
    assert check(copy) == []


def test_update_baseline_refuses_a_present_empty_or_occupied_widened_section(
    copy: Path,
) -> None:
    """#1176 round 4: present-empty and occupied sections must fail, not bootstrap."""
    plant(
        copy, "ui/operations/planted.py",
        "def sparkle(ctx, cmd):\n    ctx.command_manager.execute(cmd)\n",
    )
    for section_value in (
        {},
        {"ui/operations/records.py::journal_delete_commands::DeleteJournalNoteCommand": 1},
    ):
        data = baseline(copy)
        data["G1_operation_sites"] = section_value
        write_baseline(copy, data)
        before = (copy / BASELINE).read_text(encoding="utf-8")
        problems, written = update_baseline(copy)
        assert not written and problems, section_value
        assert any("G1_operation_sites" in problem or "G1:" in problem for problem in problems)
        assert (copy / BASELINE).read_text(encoding="utf-8") == before


def test_the_pr_rule_allows_a_new_key_but_not_a_raised_existing_one() -> None:
    section = "G1_operation_sites"
    key = "ui/operations/x.py::f::execute"
    new = json.dumps({section: {key: 1}})
    # Only a section ABSENT on the base is bootstrapable; a present empty one is not.
    assert compare_with_base("[]", "[]", json.dumps({}), new, [], "b") == []
    empty = json.dumps({section: {}})
    assert len(compare_with_base("[]", "[]", empty, new, [], "b")) == 1
    raised = json.dumps({section: {key: 2}})
    assert len(compare_with_base("[]", "[]", new, raised, [], "b")) == 1
    occupied = json.dumps({section: {"ui/operations/old.py::g::execute": 1}})
    assert len(compare_with_base("[]", "[]", occupied, new, [], "b")) == 1


def test_planted_stack_push_fails(copy: Path) -> None:
    before = count(copy, "G1_stack_calls", "execute")
    plant(copy, "ui/planted.py", "def push(view, cmd):\n    view.command_manager.execute(cmd)\n")
    errors = check(copy)
    assert len(errors) == 1, errors
    assert errors[0].startswith(f"{PKG}/") and (
        f"G1: execute is called {before + 1} times outside ui/operations/, baseline {before}. "
        f"Fix: push the command from an operation in {PKG}/ui/operations/"
    ) in errors[0]


@pytest.mark.parametrize(
    ("label", "source"),
    [
        ("a bound-method alias",
         "def push(view, cmd):\n    run = view.command_manager.execute\n    run(cmd)\n"),
        ("a getattr call with a literal name",
         "def push(view, cmd):\n    getattr(view.command_manager, 'execute')(cmd)\n"),
        ("a getattr call handed to a callback",
         "def push(view, cmd, later):\n    later(getattr(view.command_manager, 'execute'), cmd)\n"),
        ("a reference handed to a callback",
         "def push(view, cmd, later):\n    later(view.command_manager.execute, cmd)\n"),
    ],
)
def test_an_indirect_stack_push_is_counted(copy: Path, label: str, source: str) -> None:
    before = count(copy, "G1_stack_calls", "execute")
    plant(copy, "ui/planted.py", source)
    errors = check(copy)
    assert len(errors) == 1, (label, errors)
    assert (
        f"G1: execute is called {before + 1} times outside ui/operations/, baseline {before}"
    ) in errors[0], label


@pytest.mark.parametrize(
    "source",
    [
        "def push(stack, cmd):\n    run = stack.execute\n    run(cmd)\n",
        "def push(stack, cmd):\n    getattr(stack, 'execute')(cmd)\n",
    ],
)
def test_an_indirect_push_on_an_unknown_receiver_fails_closed(copy: Path, source: str) -> None:
    plant(copy, "ui/planted.py", source)
    [error] = check(copy)
    assert error.startswith(
        f"{PKG}/ui/planted.py:2: G1: cannot tell whether stack.execute(...) pushes onto the "
        "undo stack."
    )


def test_a_store_mutator_handed_on_as_a_callback_is_counted(copy: Path) -> None:
    """``QTimer.singleShot(0, pm.mark_dirty)``-style: the write happens later. (Not a
    ``clicked.connect``: that is also a G7 site and would add a second finding.)"""
    before = count(copy, "G2_writes", "ProjectManager.mark_dirty")
    plant(
        copy, "ui/planted.py",
        "def wire(self, later):\n    later(0, self._project_manager.mark_dirty)\n",
    )
    [error] = check(copy)
    assert (
        f"G2: ProjectManager.mark_dirty is written {before + 1} times outside ui/operations/, "
        f"baseline {before}"
    ) in error


def test_planted_command_class_outside_the_command_modules_fails(copy: Path) -> None:
    plant(
        copy, "ui/planted.py",
        "from open_garden_planner.core.commands import ChangePropertyCommand\n\n"
        "class SneakyCommand(ChangePropertyCommand):\n    pass\n\n"
        "def make(item):\n    return SneakyCommand(item, 'name', 1, 2)\n",
    )
    errors = check(copy)
    assert len(errors) == 2, errors
    assert any("G1: SneakyCommand is constructed 1 times outside ui/operations/, baseline 0."
               in e for e in errors)
    assert any("G3: ChangePropertyCommand is constructed 1 times outside ui/object_property_apply.py"
               in e for e in errors)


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


INVENTORY_PLANT = (
    "class Panel:\n"
    "    def __init__(self, inventory):\n"
    "        self._inventory = inventory\n"
    "    def keep(self, entry):\n"
    "        self._inventory.add(entry)\n"
)


def test_a_common_mutator_name_in_a_module_naming_the_store_fails_closed(copy: Path) -> None:
    """``add`` is defined by many classes, so it is not distinctive; an unannotated
    constructor argument kept as ``self._inventory`` was silent before. In a module that
    names ``SeedInventoryStore`` (or its accessor) the call now fails closed."""
    plant(
        copy, "ui/planted.py",
        "from open_garden_planner.models.seed_inventory import SeedInventoryStore\n\n"
        + INVENTORY_PLANT,
    )
    assert check(copy) == [
        f"{PKG}/ui/planted.py:7: G2: cannot tell whether _inventory.add(...) writes "
        "SeedInventoryStore: add is a common method name and this module names "
        "SeedInventoryStore. Fix: reach the store through get_seed_inventory() or a name "
        "annotated or assigned as SeedInventoryStore, or, when the receiver is not the store, "
        "annotate it with its own type, bind it to its constructor, or list it in "
        "FOREIGN_RECEIVERS with the reason (scripts/agent_parity_sources.py)"
    ]


@pytest.mark.parametrize(
    ("label", "source"),
    [
        ("a literal", "def f(x):\n    seen = {1}\n    seen.add(x)\n"),
        ("a builtin container", "def f(x):\n    seen = set()\n    seen.add(x)\n"),
        ("an annotation naming another type", "def f(p: QPainter):\n    p.save()\n"),
        ("another class's constructor", "def f():\n    pic = QImage()\n    pic.save('x')\n"),
    ],
)
def test_a_receiver_bound_only_to_something_else_is_not_the_store(
    copy: Path, label: str, source: str
) -> None:
    plant(copy, "ui/planted.py", "from x import get_seed_inventory\n" + source)
    assert check(copy) == [], label


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="known hole (§8.38): a "
                   "module that never names the store cannot be told apart from .add/.save")
def test_known_hole_a_common_mutator_in_a_module_not_naming_the_store(copy: Path) -> None:
    plant(copy, "ui/planted.py", INVENTORY_PLANT)
    assert check(copy) != []


def test_a_distinctive_write_on_a_receiver_of_another_type_still_fails_closed(copy: Path) -> None:
    """The foreign-binding evidence relaxes only common names: ``set_task_status`` on a
    ``Widget``-annotated receiver is still an unexplained ProjectManager write."""
    plant(copy, "ui/planted.py", "def f(thing: Widget):\n    thing.set_task_status('t', 'done')\n")
    [error] = check(copy)
    assert error.startswith(
        f"{PKG}/ui/planted.py:2: G2: cannot tell whether thing.set_task_status(...) writes "
        "ProjectManager. Fix:"
    )


def test_the_agent_adapter_is_no_longer_a_foreign_receiver(copy: Path) -> None:
    """``providers`` was exempt while the tools called ``providers.<field>(...)``; since
    #813 they call ``providers.call(name, ...)``, so a mutator name on it fails closed."""
    plant(copy, "ui/planted.py", "def f(providers):\n    providers.set_succession_plan('a', {})\n")
    [error] = check(copy)
    assert error.startswith(
        f"{PKG}/ui/planted.py:2: G2: cannot tell whether providers.set_succession_plan(...) "
        "writes ProjectManager."
    )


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


@pytest.mark.parametrize(
    ("label", "source", "reach", "write"),
    [
        ("Path.home() and an atomic-write helper",
         "from pathlib import Path\nfrom x import _atomic_write\n\n"
         "class NoteStore:\n    def save(self, text):\n"
         "        _atomic_write(Path.home() / '.ogp-notes', text)\n",
         "home", "_atomic_write"),
        ("expanduser and a file object's write",
         "import os\n\nclass NoteStore:\n    def save(self, f, text):\n"
         "        target = os.path.expanduser('~/.ogp-notes')\n        f.write(text)\n",
         "expanduser", "write"),
        ("APPDATA through environ",
         "import os, json\n\nclass NoteStore:\n    def save(self, data):\n"
         "        folder = os.environ['APPDATA']\n        json.dump(data, folder)\n",
         "environ", "dump"),
        ("APPDATA through getenv",
         "import os, json\n\nclass NoteStore:\n    def save(self, data):\n"
         "        folder = os.getenv('APPDATA')\n        json.dump(data, folder)\n",
         "getenv", "dump"),
    ],
)
def test_a_new_store_in_the_home_folder_or_appdata_fails(
    copy: Path, label: str, source: str, reach: str, write: str
) -> None:
    plant(copy, "services/notes.py", source)
    [error] = check(copy)
    assert f"G2: this module reaches an app-wide location ({reach}) and writes ({write} at" in (
        error
    ), label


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


@pytest.mark.parametrize("where", [
    "ui/operations/planted.py",  # even inside an operation
    "ui/panels/planted.py",
])
def test_a_property_command_outside_the_applicator_fails(copy: Path, where: str) -> None:
    """G3 is a path rule since #816: only ui/object_property_apply.py constructs it."""
    assert count(copy, "G3_constructions", "ChangePropertyCommand") == 0
    plant(
        copy, where,
        "from open_garden_planner.core.commands import ChangePropertyCommand\n\n"
        "def rename(ctx, item):\n    return ChangePropertyCommand(item, 'name', 'a', 'b')\n",
    )
    g3 = [error for error in check(copy) if ": G3: " in error]
    assert len(g3) == 1, g3
    assert g3[0].startswith(
        f"{PKG}/{where}:4: G3: ChangePropertyCommand is constructed 1 times outside "
        "ui/object_property_apply.py, baseline 0. Fix: set the property through the object "
        "property table and its one applicator, ui/object_property_apply.py (#816)"
    ), g3


def test_g3_includes_a_property_command_subclass_inside_an_operation() -> None:
    counts, _errors = _operation_counts({
        "ui/operations/probe.py": (
            "class Rename(ChangePropertyCommand): pass\n"
            "@operation(domain='probe', effect='plan_write', gate='write_token')\n"
            "def rename(ctx, *, item):\n"
            "    return Rename(item, 'name', 'a', 'b')\n"
        ),
    })
    assert counts["G3_constructions"] == {"ChangePropertyCommand": 1}


def test_a_construction_inside_the_applicator_is_no_g3_finding(copy: Path) -> None:
    """The applicator itself may construct it (G1 still counts the site: it is outside
    ui/operations/)."""
    path = copy / PKG / "ui/object_property_apply.py"
    path.write_text(
        path.read_text(encoding="utf-8")
        + "\n\ndef planted(item):\n    return ChangePropertyCommand(item, 'name', 'a', 'b')\n",
        encoding="utf-8",
    )
    errors = check(copy)
    assert [error for error in errors if ": G3: " in error] == []
    assert any(": G1: ChangePropertyCommand" in error for error in errors), errors


# ------------------------------------------------------------------------ G6


def test_planted_dialog_in_an_operation_fails(copy: Path) -> None:
    plant(
        copy, "ui/operations/planted.py",
        "from PyQt6.QtWidgets import QMessageBox\n\n"
        "def ask(ctx):\n    box = QMessageBox()\n    return box.exec()\n",
    )
    report = run(copy)
    operations = list(sources.python_files(copy / PKG / sources.OPERATIONS_DIR))
    assert report.operations_modules == len(operations) >= 2  # #813's modules + the plant
    where = f"{PKG}/ui/operations/planted.py"
    assert report.errors == [
        f"{where}:1: G6: an operation references QMessageBox. Fix: an operation never opens a "
        "window; ask in the GUI handler and pass the answer as a parameter",
        f"{where}:4: G6: an operation references QMessageBox. Fix: an operation never opens a "
        "window; ask in the GUI handler and pass the answer as a parameter",
        f"{where}:5: G6: an operation calls exec(). Fix: an operation never runs a dialog or "
        "event loop; do that in the GUI handler",
    ]


@pytest.mark.parametrize(
    ("label", "body"),
    [
        ("constructed and shown", "    dialog = CalibrationDialog(None)\n    dialog.show()\n"),
        ("constructed and opened", "    CalibrationDialog(None).open()\n"),
        ("a static helper of the class", "    return CalibrationDialog.ask(None)\n"),
    ],
)
def test_a_package_dialog_class_in_an_operation_fails(copy: Path, label: str, body: str) -> None:
    """The package's own QDialog subclasses (found by AST) are refused like Qt's
    dialogs, however the window is then opened (``show``/``open`` are no ``exec``)."""
    plant(
        copy, "ui/operations/planted.py",
        "from open_garden_planner.ui.dialogs.calibration_dialog import CalibrationDialog\n\n"
        f"def ask(ctx):\n{body}",
    )
    expected = [
        f"{PKG}/ui/operations/planted.py:4: G6: an operation uses CalibrationDialog, a dialog "
        "class of this package. Fix: an operation never opens a window; ask in the GUI handler "
        "and pass the answer as a parameter"
    ]
    for action, line in (("show", 5), ("open", 4)):
        if f".{action}()" in body:
            expected.append(
                f"{PKG}/ui/operations/planted.py:{line}: G6: an operation calls {action}(). "
                "Fix: an operation never runs a dialog or event loop; do that in the GUI handler"
            )
    assert check(copy) == expected, label


@pytest.mark.parametrize("name", sorted(sources.DIALOG_NAMES))
def test_every_dialog_name_is_caught_as_a_module_attribute(name: str) -> None:
    facts = sources.module_facts("ui/operations/x.py", f"import w\nw.{name}.getText(1)\n")
    assert (2, name) in facts.dialog_refs


# --------------------------------------------------------------- known holes
#
# The gates catch mistakes, not deliberate evasion (§8.38, ADR-084 #814 addendum).
# Each hole the docs list is planted here as xfail(strict=True): the day one closes,
# its test passes, strict xfail turns that into a failure, and the docs are updated.

HOLE = "known hole, listed in §8.38"


def test_g1_catches_a_command_class_held_in_a_dict(copy: Path) -> None:
    plant(
        copy, "ui/planted.py",
        "from open_garden_planner.core.commands import CreateItemCommand\n"
        "KINDS = {'create': CreateItemCommand}\n\n"
        "def make(scene, item):\n    return KINDS['create'](scene, item, 'x')\n",
    )
    assert any("G1: CreateItemCommand" in e for e in check(copy))


@pytest.mark.parametrize(("key", "n"), [("'create'", 1), ("choice", 1), ("'other'", 0)])
def test_g1_resolves_command_factories_with_their_aliases(key: str, n: int) -> None:
    counts, errors = stack_counts(
        "from x import CreateItemCommand as Make\n"
        f"def make(choice): return KINDS[{key}]()\n"
        "KINDS: dict = {'create': Make, 'other': str}\n"
    )
    assert not errors
    assert counts["G1_constructions"].get("CreateItemCommand", 0) == n


def test_g2_catches_a_setting_written_through_setattr(copy: Path) -> None:
    plant(copy, "ui/planted.py", "def f():\n    setattr(get_settings(), 'language', 'de')\n")
    assert any("G2" in e and "language" in e for e in check(copy))


def test_g1_catches_a_manager_getattr_with_a_computed_name(copy: Path) -> None:
    plant(
        copy, "ui/planted.py",
        "def push(view, cmd, name='execute'):\n    getattr(view.command_manager, name)(cmd)\n",
    )
    assert any("G1: computed getattr on command_manager" in e for e in check(copy))


def test_g1_allows_known_manager_reads_and_unrelated_dynamic_calls() -> None:
    counts, errors = stack_counts(
        "def f(view, event, method):\n"
        "    if getattr(view.command_manager, 'can_undo')(): getattr(event, method)()\n"
    )
    assert not errors and not counts["G1_stack_calls"]


@pytest.mark.xfail(strict=True, raises=AssertionError, reason=HOLE)
def test_known_hole_a_store_written_through_a_helper_of_another_name(copy: Path) -> None:
    plant(
        copy, "services/notes.py",
        "from pathlib import Path\nfrom x import persist\n\n"
        "class NoteStore:\n    def save(self, text):\n"
        "        persist(Path.home() / '.ogp-notes', text)\n",
    )
    assert check(copy) != []


@pytest.mark.xfail(strict=True, raises=AssertionError, reason=HOLE)
def test_known_hole_a_factory_parameter_called_as_a_class(copy: Path) -> None:
    plant(copy, "ui/planted.py", "def make(cls, scene, item):\n    return cls(scene, item, 'x')\n")
    assert check(copy) != []


def test_a_dialog_from_a_helper_shown_in_an_operation(copy: Path) -> None:
    plant(
        copy, "ui/operations/planted.py",
        "from x import make_window\n\ndef ask(ctx):\n    make_window().show()\n",
    )
    assert any("G6: an operation calls show()" in error for error in check(copy))


@pytest.mark.parametrize("route", [
    "from open_garden_planner.ui.prompts import ask as prompt\nprompt()",
    "import open_garden_planner.ui.prompts\nopen_garden_planner.ui.prompts.ask()",
    "from .. import prompts as prompts_ui\nprompts_ui.ask()",
])
def test_g6_follows_dialog_helpers_across_modules(copy: Path, route: str) -> None:
    plant(copy, "ui/prompts.py", "def ask():\n    confirm()\ndef confirm():\n    QMessageBox.question()\n")
    plant(copy, "ui/operations/planted.py", route)
    assert any("G6: open_garden_planner.ui.prompts.ask reaches" in e for e in check(copy))


@pytest.mark.xfail(strict=True, raises=AssertionError, reason=HOLE)
@pytest.mark.parametrize(
    "source",
    [
        # A Protocol or alias annotation names no surface class, so it reads as "another type".
        "def f(inv: InventoryLike, x):\n    inv.add(x)\n",
        # A CamelCase wrapper reads as another class's constructor.
        "def f(x):\n    inv = Wrapper(get_seed_inventory())\n    inv.add(x)\n",
        # Bindings are per module and by name: a set elsewhere hides this parameter.
        "def a():\n    seen = set()\n\ndef b(seen, x):\n    seen.add(x)\n",
        # FOREIGN_RECEIVERS is checked first and applies to every module.
        "def f():\n    image = get_seed_inventory()\n    image.save()\n",
    ],
)
def test_known_hole_a_common_mutator_on_a_receiver_read_as_something_else(
    copy: Path, source: str
) -> None:
    plant(copy, "ui/planted.py", "from x import get_seed_inventory\n" + source)
    assert check(copy) != []


@pytest.mark.xfail(strict=True, raises=AssertionError, reason=HOLE)
def test_known_hole_a_common_mutator_inside_the_stores_own_module(copy: Path) -> None:
    path = copy / PKG / "models/seed_inventory.py"
    path.write_text(
        path.read_text(encoding="utf-8") + "\n\ndef _helper(thing, x):\n    thing.add(x)\n",
        encoding="utf-8",
    )
    assert check(copy) != []


def test_g7_catches_a_key_compared_by_its_text(copy: Path) -> None:
    """Bare letters can arm a tool without naming a Qt.Key (#826 group C)."""
    plant(
        copy, "ui/planted.py",
        "class View:\n    def keyPressEvent(self, event):\n"
        "        if event.text().upper() == 'F':\n"
        "            self.set_active_tool('fillet')\n",
    )
    assert any("G7 raw_key" in e for e in check(copy))


@pytest.mark.xfail(strict=True, raises=AssertionError, reason=HOLE)
def test_known_hole_a_net_zero_move_of_a_push(copy: Path) -> None:
    """Counts are keyed by method name, not by site: removing one old ``register_applied``
    push and adding a new one elsewhere leaves the count, and the gate, unchanged."""
    path = copy / PKG / "ui/panels/properties_panel.py"
    text = path.read_text(encoding="utf-8")
    old = "self._command_manager.register_applied(cmd)"
    if old not in text:
        # Not an AssertionError: a stale fixture must ERROR, not silently XFAIL on the
        # expected assertion below (#1168 review).
        raise RuntimeError("the fixture's push site is gone; update this known-hole test")
    path.write_text(text.replace(old, "pass  # moved", 1), encoding="utf-8")
    plant(copy, "ui/planted.py", "def push(view, cmd):\n    view.command_manager.register_applied(cmd)\n")
    assert check(copy) != []


# ------------------------------------------------------------------ baseline


def test_a_raised_baseline_number_fails(copy: Path) -> None:
    data = baseline(copy)
    before = data["G1_constructions"]["AddConstraintCommand"]
    data["G1_constructions"]["AddConstraintCommand"] = before + 1
    write_baseline(copy, data)
    assert check(copy) == [
        f"{BASELINE}: G1: AddConstraintCommand is constructed {before} times outside "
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


def test_a_leftover_gui_only_table_is_an_unknown_key(copy: Path) -> None:
    """The ``gui_only_parameters`` table was removed (owner decision, ADR-084 #814
    addendum: no exemption mechanism for parameters); a file that still has it fails."""
    data = baseline(copy)
    data["gui_only_parameters"] = []
    write_baseline(copy, data)
    assert check(copy) == [f"{BASELINE}: unknown key 'gui_only_parameters'"]


# ------------------------------------------------------- live-preview list


def _unpushed_command() -> str:
    """A real command class that no operation constructs or is observed pushing today.

    The live-preview tests first used ``ResizeItemCommand``; since #813 the
    ``resize_object`` operation pushes it, so an entry for it is valid. The class is
    chosen from the tree, so the next migrated command cannot make the test vacuous.
    """
    tree = sources.scan(REPO)
    commands = tree.command_classes()
    pushed = {
        site.name for module in tree.operations() for site in module.calls
        if site.name in commands
    }
    observed = json.loads((REPO / OBSERVED).read_text(encoding="utf-8"))
    pushed |= {name for names in observed.values() for name in names}
    return sorted(set(commands) - pushed)[0]


UNPUSHED = _unpushed_command()


def _live_preview_project(copy: Path, entry: dict) -> None:
    plant(
        copy, "ui/canvas/planted_handle.py",
        f"from open_garden_planner.core.commands import {UNPUSHED}\n\n"
        "class Handle:\n    def release(self, item, old, new, apply):\n"
        f"        cmd = {UNPUSHED}(item, old, new, apply)\n"
        "        self._command_manager.register_applied(cmd)\n",
    )
    data = baseline(copy)
    # Appended after the committed entries, so its index is len(committed).
    data["live_preview_exceptions"] = [*data["live_preview_exceptions"], entry]
    write_baseline(copy, data)


LIVE = len(json.loads((REPO / BASELINE).read_text(encoding="utf-8"))["live_preview_exceptions"])


ENTRY = {
    "file": f"{PKG}/ui/canvas/planted_handle.py",
    "function": "Handle.release",
    "commands": [UNPUSHED],
    "reason": "the drag already resized the item; the command is registered at release",
}


def test_every_committed_live_preview_exception_validates() -> None:
    """The resize and rotate handles (#814 part 2): each entry names a class an
    operation pushes, constructed by the function it names."""
    tree = sources.scan(REPO)
    entries = baseline(REPO)["live_preview_exceptions"]
    valid, errors = _live_preview(tree, entries, tree.command_classes(), REPO)
    assert errors == []
    assert len(valid) == len(entries) >= 6
    assert {c for e in entries for c in e["commands"]} == {"ResizeItemCommand", "RotateItemCommand"}


def test_a_live_preview_exception_needs_an_operation_that_pushes_the_class(copy: Path) -> None:
    _live_preview_project(copy, ENTRY)
    errors = check(copy)
    assert errors[0] == (
        f"{BASELINE}: live_preview_exceptions[{LIVE}]: {UNPUSHED} is pushed by no operation; "
        "an entry is allowed only for a command class that some operation also pushes (built "
        f"under {PKG}/ui/operations/ or observed in {OBSERVED})"
    )
    # The rejected entry exempts nothing: both sites are still counted.
    assert len(errors) == 3
    assert f"G1: {UNPUSHED} is constructed" in errors[1]
    assert "G1: register_applied is called" in errors[2]


def test_a_live_preview_exception_holds_once_an_operation_pushes_it(copy: Path) -> None:
    _live_preview_project(copy, ENTRY)
    plant(copy, "ui/operations/__init__.py", "")
    plant(
        copy, "ui/operations/planted.py",
        f"from open_garden_planner.core.commands import {UNPUSHED}\n\n"
        "@operation()\n"
        "def resize(ctx, item, old, new, apply):\n"
        f"    ctx.command_manager.execute({UNPUSHED}(item, old, new, apply))\n",
    )
    # The live-preview rule only needs the command to be pushed by an operation; G4
    # (a tool for every operation) is a different gate and not what this test proves.
    tree = sources.scan(copy)
    entries = baseline(copy)["live_preview_exceptions"]
    valid, errors = _live_preview(tree, entries, tree.command_classes(), copy)
    assert errors == [] and len(valid) == len(entries)
    counts, count_errors = _count(tree, valid)
    assert count_errors == []
    assert "ui/operations/planted.py::resize::execute" not in counts.sections["G1_operation_sites"]


def test_observed_scenario_commands_also_validate_an_exception(copy: Path) -> None:
    _live_preview_project(copy, ENTRY)
    path = copy / OBSERVED
    observed = json.loads(path.read_text(encoding="utf-8"))
    observed["resize_object"] = sorted({*observed["resize_object"], UNPUSHED})
    path.write_text(json.dumps(observed), encoding="utf-8")
    assert check(copy) == []


@pytest.mark.parametrize(
    ("label", "push"),
    [
        ("a push of a command passed in", "        self._command_manager.execute(other)\n"),
        ("a push of another class built in place",
         "        self._command_manager.execute(CreateItemCommand(item, old, 'x'))\n"),
    ],
)
def test_a_live_preview_exception_exempts_only_its_own_command(
    copy: Path, label: str, push: str
) -> None:
    """The entry exempts the push of the class it names, not every push in its function."""
    before = count(copy, "G1_stack_calls", "execute")
    _live_preview_project(copy, ENTRY)
    plant(copy, "ui/operations/__init__.py", "")
    plant(
        copy, "ui/operations/planted.py",
        f"from open_garden_planner.core.commands import {UNPUSHED}\n\n"
        "@operation()\n"
        "def resize(ctx, item, old, new, apply):\n"
        f"    ctx.command_manager.execute({UNPUSHED}(item, old, new, apply))\n",
    )
    path = copy / PKG / "ui/canvas/planted_handle.py"
    text = path.read_text(encoding="utf-8").replace(
        "def release(self, item, old, new, apply):", "def release(self, item, old, new, apply, other):"
    )
    text = "from open_garden_planner.core.commands import CreateItemCommand\n" + text + push
    path.write_text(text, encoding="utf-8")
    tree = sources.scan(copy)
    entries = baseline(copy)["live_preview_exceptions"]
    valid, live_errors = _live_preview(tree, entries, tree.command_classes(), copy)
    assert live_errors == [], (label, live_errors)
    counts, errors = _count(tree, valid)
    assert errors == [], (label, errors)
    assert counts.sections["G1_stack_calls"].get("execute", 0) == before + 1, (label, counts.sections)
    assert not any(
        key.startswith("ui/operations/planted.py::resize::")
        for key in counts.sections["G1_operation_sites"]
    ), (label, counts.sections["G1_operation_sites"])


def test_a_dead_live_preview_exception_fails(copy: Path) -> None:
    _live_preview_project(copy, {**ENTRY, "function": "Handle.press"})
    errors = check(copy)
    assert errors[0] == (
        f"{BASELINE}: live_preview_exceptions[{LIVE}]: Handle.press in {PKG}/ui/canvas/"
        f"planted_handle.py no longer constructs {UNPUSHED}; drop the dead exception"
    )


# ---------------------------------------------------------------- exemptions


def test_an_exemption_with_a_bad_category_fails(copy: Path) -> None:
    existing = json.loads((copy / EXEMPTIONS).read_text(encoding="utf-8"))
    (copy / EXEMPTIONS).write_text(
        json.dumps(
            [{"operation": "zoom_in", "category": "convenience", "reason": "view only"}, *existing]
        ),
        encoding="utf-8",
    )
    assert check(copy) == [
        f"{EXEMPTIONS}: entry 0 (zoom_in): category 'convenience' is not allowed; the only "
        "categories are security, os_dialog, help, process",
        f"{EXEMPTIONS}: zoom_in is exempted but is not an operation; drop the entry",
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
        # A NEW key of an ordinary section is a new site, not a widened scan's key.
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


PUSH = "def push(view, cmd):\n    view.command_manager.execute(cmd)\n"
COMMANDS_PY = (
    "class Command:\n    def execute(self): ...\n"
    "class CommandManager:\n    def execute(self, command): ...\n"
)
GIT_ID = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")


@pytest.mark.parametrize("shared_history", [True, False])
def test_the_base_counts_come_from_git_even_without_shared_history(
    tmp_path: Path, shared_history: bool
) -> None:
    """``_base_sites`` reads the base's version of every changed file. Without shared
    history (CI: a depth-1 merge commit beside a depth-1 base fetch) the base branch's
    own tree is the base."""
    from scripts.check_agent_parity import _base_sites, _lead_site

    root = tmp_path / "git"
    for rel, text in (("core/commands.py", COMMANDS_PY), ("ui/old.py", PUSH)):
        target = root / PKG / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    # No local master, as in CI's checkout of a pull request's merge commit.
    _git(root, "init", "-q", "-b", "pr-merge")
    _git(root, *GIT_ID, "add", ".")
    _git(root, *GIT_ID, "commit", "-q", "-m", "base")
    if shared_history:
        _git(root, "update-ref", "refs/remotes/origin/master", "HEAD")
    else:
        tree = subprocess.run(
            ["git", "rev-parse", "HEAD^{tree}"], cwd=root, check=True, capture_output=True,
            text=True,
        ).stdout.strip()
        orphan = subprocess.run(
            ["git", *GIT_ID, "commit-tree", tree, "-m", "orphan base"], cwd=root, check=True,
            capture_output=True, text=True,
        ).stdout.strip()
        _git(root, "update-ref", "refs/remotes/origin/master", orphan)
    (root / PKG / "ui/old.py").write_text(PUSH + PUSH.replace("push", "again"), encoding="utf-8")
    (root / PKG / "ui/new.py").write_text(PUSH, encoding="utf-8")  # untracked
    tree = sources.scan(root)
    base = _base_sites(root, tree, [])
    assert base is not None
    assert base.sites[("G1_stack_calls", "execute")] == [f"{PKG}/ui/old.py:2"]
    head, _errors = _count(tree, [])
    sites = head.sites[("G1_stack_calls", "execute")]
    assert sites == [f"{PKG}/ui/new.py:2", f"{PKG}/ui/old.py:2", f"{PKG}/ui/old.py:4"]
    assert _lead_site(sites, base.sites[("G1_stack_calls", "execute")]) == f"{PKG}/ui/new.py:2"


def _env(labels: object) -> dict[str, str]:
    return {
        "OGP_PR_EVENT": "pull_request",
        "OGP_PR_BASE_REF": "master",
        "OGP_PR_LABELS": json.dumps(labels),
    }


def test_a_pruning_dialog_cannot_write_a_plan_without_an_operation(copy: Path) -> None:
    """The #826 re-review's planted widget must trip both independent checks."""
    plant(copy, "ui/panels/pruning.py", (
        "class PruningDialog(QDialog):\n"
        "    def __init__(self):\n"
        "        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)\n"
        "        buttons.accepted.connect(self.save)\n"
        "    def save(self):\n"
        "        item = self.item\n"
        "        item.metadata.update({'spring_pruning': True})\n"
    ))
    errors = check(copy)
    assert any("G7" in e and "accepted" in e for e in errors), errors
    assert any("G2" in e and "metadata" in e for e in errors), errors


def test_against_the_real_git_base_without_and_with_the_label(repo: Path) -> None:
    errors, _note = against_base(repo, _env([]))
    assert len(errors) == 1 and "'show_about' is new against origin/master" in errors[0]
    errors, note = against_base(repo, _env(["enhancement", LABEL]))
    assert errors == [] and "origin/master" in note


def test_a_base_without_a_baseline_file_prints_the_bootstrap_notice(repo: Path) -> None:
    """The pull request that introduces the gates (its base has no baseline file):
    its live-preview exceptions pass without the label, and the run SAYS so, naming
    each one, so they are seen rather than passed in silence (#814)."""
    (repo / BASELINE).write_text(
        json.dumps({"live_preview_exceptions": [ENTRY]}), encoding="utf-8"
    )
    (repo / EXEMPTIONS).write_text("[]\n", encoding="utf-8")
    errors, note = against_base(repo, _env([]))
    assert errors == []
    assert note.splitlines()[1:] == [
        f"Bootstrap: origin/master has no {BASELINE}; this pull request establishes the "
        "baseline. It introduces 1 live-preview exception(s):",
        "  - Handle.release",
        f"The label check on live-preview exceptions ({LABEL}) takes effect from the next "
        "pull request.",
    ]


def test_a_base_with_a_baseline_file_needs_the_label_for_a_new_live_preview_entry(
    repo: Path,
) -> None:
    """Once the base has the file, the bootstrap is over: a new entry without the
    label fails, and no bootstrap notice is printed."""
    (repo / BASELINE).write_text(json.dumps({"live_preview_exceptions": []}), encoding="utf-8")
    _git(repo, *GIT_ID, "add", ".")
    _git(repo, *GIT_ID, "commit", "-q", "-m", "baseline")
    _git(repo, "update-ref", "refs/remotes/origin/master", "HEAD")
    (repo / BASELINE).write_text(
        json.dumps({"live_preview_exceptions": [ENTRY]}), encoding="utf-8"
    )
    errors, note = against_base(repo, _env([]))
    assert errors == [
        f"{BASELINE}: the live-preview exception for 'Handle.release' is new against "
        f"origin/master. Only the owner approves it, by applying the label {LABEL}"
    ]
    assert "Bootstrap" not in note
    errors, _note = against_base(repo, _env([LABEL]))
    assert errors == []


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


# ===================================================================== gate G7
# GUI entry points declare their operation (#815). The baseline is the ``g7``
# section of the shared file; check_agent_parity runs and lowers it.


# --- a small project ----------------------------------------------------------------


def g7_project(root: Path, files: dict[str, str], *, baseline: dict | None = None) -> Path:
    """A tree with ``files`` under ``src/open_garden_planner`` and a G7 baseline.

    The baseline defaults to the tree's own counts, so the gate starts green.
    """
    base = root / g7.PACKAGE
    base.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        path = base / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text), encoding="utf-8")
    (root / g7.BASELINE).parent.mkdir(parents=True, exist_ok=True)
    counts = g7.g7_counts(root) if baseline is None else baseline
    (root / g7.BASELINE).write_text(json.dumps({g7.SECTION: counts}), encoding="utf-8")
    return root


def g7_plant(root: Path, name: str, text: str) -> None:
    path = root / g7.PACKAGE / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text), encoding="utf-8")


def counts_of(tmp_path: Path, source: str, name: str = "m.py") -> dict:
    g7_project(tmp_path, {name: source}, baseline={})
    return g7.g7_counts(tmp_path)


# --- the counts on small source strings --------------------------------------------


def test_qaction_and_qshortcut_constructions_are_counted(tmp_path: Path) -> None:
    counts = counts_of(
        tmp_path,
        """
        from PyQt6.QtGui import QAction, QShortcut
        def build(self):
            a = QAction(self.tr("A"), self)
            b = QtGui.QAction("B")
            s = QShortcut(QKeySequence("Ctrl+K"), self, self.go)
        """,
    )
    assert counts["qaction"] == 2
    assert counts["qshortcut"] == 1


@pytest.mark.parametrize(
    "call",
    [
        'menu.addAction("Delete")',
        'menu.addAction(self.tr("Delete"))',
        'menu.addAction(QCoreApplication.translate("Item", "Delete"))',
        'menu.addAction(_("Item", "Delete"))',
        'menu.addAction(f"{name} x")',
        "menu.addAction(label)",
        "menu.addAction(layer.name)",
        'menu.addAction(get_icon("x"), self.tr("Delete"))',
        'menu.addAction(self.tr("Delete"), self.delete)',
    ],
)
def test_add_action_with_a_text_is_counted(tmp_path: Path, call: str) -> None:
    counts = counts_of(tmp_path, f"def build(self, menu, label, layer, name):\n    {call}\n")
    assert counts["add_action_text"] == 1


@pytest.mark.parametrize(
    "call",
    [
        "menu.addAction(save_action)",
        "menu.addAction(self._undo_action)",
        "menu.addAction(act_new)",
        "menu.addAction(self._act_rename)",
        "menu.addAction(tab0_shortcut)",
        "menu.addAction(self._actions[choice])",
        "menu.addAction(no_recent)",
        "menu.addAction(item)",
    ],
)
def test_add_action_of_an_existing_action_is_not_counted(tmp_path: Path, call: str) -> None:
    source = (
        "def build(self, menu, save_action, act_new, tab0_shortcut, choice):\n"
        "    no_recent = QAction('x', self)\n"
        "    item = menu.addAction('y')\n"
        f"    {call}\n"
    )
    counts = counts_of(tmp_path, source)
    # The one counted site is ``menu.addAction('y')``, the line that builds ``item``.
    assert counts["add_action_text"] == 1
    assert counts["qaction"] == 1


def test_connect_counts_every_listed_signal_and_slot_form(tmp_path: Path) -> None:
    counts = counts_of(
        tmp_path,
        """
        import functools
        def build(self):
            self.button.clicked.connect(self._on_click)
            self.button.clicked.connect(lambda: self._go(1))
            self.button.clicked.connect(functools.partial(self._go, 2))
            self._spin.valueChanged.connect(
                self._on_value
            )
            (
                self.combo
                .currentIndexChanged
                .connect(self._on_index)
            )
            self.box.toggled[bool].connect(self._on_toggled)
            QPushButton("x", clicked=self._on_click)
            for signal in INPUT:
                pass
        """,
    )
    assert counts["connect:clicked"] == 4
    assert counts["connect:valueChanged"] == 1
    assert counts["connect:currentIndexChanged"] == 1
    assert counts["connect:toggled"] == 1


def test_unlisted_and_custom_signals_are_not_counted(tmp_path: Path) -> None:
    counts = counts_of(
        tmp_path,
        """
        def build(self):
            self.timer.timeout.connect(self._tick)
            self.worker.finished.connect(self._done)
            self.scene.changed.connect(self._repaint)
            self._header.pin_toggled.connect(self._pin)
            clicked = box.clickedButton()
        """,
    )
    assert all(counts[f"connect:{signal}"] == 0 for signal in g7.INPUT_SIGNALS)


def test_keys_are_kept_per_handler_and_per_key_table(tmp_path: Path) -> None:
    counts = counts_of(
        tmp_path,
        """
        from PyQt6.QtCore import Qt
        _AHEAD = frozenset({Qt.Key.Key_W, Qt.Key.Key_Up})
        class View:
            def keyPressEvent(self, event):
                if event.key() == Qt.Key.Key_Delete:
                    return
                if event.key() in (Qt.Key.Key_Return, Qt.Key_Enter, Qt.Key.Key_Delete):
                    return
        class Tool:
            def key_press(self, event):
                return event.key() == Qt.Key.Key_Escape
        """,
    )
    assert counts["key:_AHEAD"] == ["Key_Up", "Key_W"]
    assert counts["key:View.keyPressEvent"] == ["Key_Delete", "Key_Enter", "Key_Return"]
    assert counts["key:Tool.key_press"] == ["Key_Escape"]


def test_qml_input_handlers_are_counted_and_comments_are_not(tmp_path: Path) -> None:
    counts = counts_of(
        tmp_path,
        """
        Item {
            // MouseArea { } in a comment is not counted
            /* TapHandler { onTapped: x() } neither */
            MouseArea { onClicked: root.go() }
            TapHandler { }
            Keys.onPressed: (event) => {}
            FrameAnimation { onTriggered: root.tick() }
            Timer { onTriggered: root.tick() }
        }
        """,
        name="ui/x.qml",
    )
    # MouseArea, onClicked, TapHandler, Keys.onPressed; FrameAnimation and Timer are
    # not input.
    assert counts["qml_input"] == 4


def test_the_helper_module_itself_is_not_counted(tmp_path: Path) -> None:
    counts = counts_of(
        tmp_path,
        "def bind_action(text, parent):\n    a = QAction(text, parent)\n"
        "    a.triggered.connect(text)\n",
        name=g7.HELPER_MODULE,
    )
    assert counts["qaction"] == 0
    assert counts["connect:triggered"] == 0


def test_helper_calls_are_declarations_not_sites(tmp_path: Path) -> None:
    source = """
        from PyQt6.QtCore import Qt
        class View:
            def build(self):
                a = bind_action(self.tr("Go"), op="go", parent=self, triggered=self._go)
                bind_signal(self.button.clicked, self._go, view_only="Only scrolls.")
            def keyPressEvent(self, event):
                if event.key() == declare_key("View.keyPressEvent", Qt.Key.Key_F,
                                              view_only="Frames the selection."):
                    return
        """
    g7_project(tmp_path, {"m.py": source}, baseline={})
    result = g7.scan(tmp_path)
    counts = g7.counts(result)
    assert counts["qaction"] == 0
    assert counts["connect:triggered"] == 0
    assert counts["connect:clicked"] == 0
    assert "key:View.keyPressEvent" not in counts
    assert result.problems == []
    assert [(d.helper, d.op, d.view_only, d.handler, d.key) for d in result.declarations] == [
        ("bind_action", "go", None, None, None),
        ("bind_signal", None, "Only scrolls.", None, None),
        ("declare_key", None, "Frames the selection.", "View.keyPressEvent", "Key_F"),
    ]


def test_a_separate_declare_key_clears_the_key_its_handler_tests(tmp_path: Path) -> None:
    source = """
        from PyQt6.QtCore import Qt
        _F = declare_key("View.keyPressEvent", Qt.Key.Key_F, op="frame_selection")
        class View:
            def keyPressEvent(self, event):
                if event.key() == Qt.Key.Key_F:
                    return
                if event.key() == Qt.Key.Key_G:
                    return
        """
    counts = counts_of(tmp_path, source)
    assert counts["key:View.keyPressEvent"] == ["Key_G"]


# --- the gate on a small project ------------------------------------------------------

#: One planted, undeclared site per plain-count baseline key.
PLANTED: dict[str, tuple[str, str]] = {
    "raw_key": ("m.py", "def keyReleaseEvent(self, e):\n    use(e.nativeVirtualKey())\n"),
    "set_shortcut": ("m.py", "def f(button):\n    button.setShortcut(QKeySequence('Ctrl+K'))\n"),
    "qaction": ("m.py", "def f(self):\n    QAction('x', self)\n"),
    "qshortcut": ("m.py", "def f(self):\n    QShortcut(QKeySequence('Ctrl+K'), self)\n"),
    "add_action_text": ("m.py", "def f(menu):\n    menu.addAction('Delete')\n"),
    **{
        f"connect:{signal}": ("m.py", f"def f(w):\n    w.{signal}.connect(lambda: None)\n")
        for signal in g7.INPUT_SIGNALS
    },
    "qml_input": ("ui/x.qml", "Item { MouseArea { } }\n"),
}


def test_every_count_key_has_a_planted_violation() -> None:
    assert set(PLANTED) == set(g7.COUNT_KEYS)


def test_raw_keys_and_multiple_shortcuts_are_counted(tmp_path: Path) -> None:
    counts = counts_of(tmp_path, """
        def eventFilter(self, obj, e):
            action.setShortcuts(["X", "Y"])
            return e.text() == self.editor.text()
    """)
    assert counts["set_shortcut"] == counts["raw_key"] == 1


def test_g7_follows_signal_and_declaration_aliases(tmp_path: Path) -> None:
    g7_project(tmp_path, {"probe.py": """
        from .binding import bind_signal as hook
        from PyQt6.QtGui import QAction as Action
        def install(self, button, grid):
            slot: Signal = button.clicked[bool]
            slot.connect(save)
            self._toggle = button.toggled
            self._toggle.connect(save)
            attach = grid.cellChanged.connect
            attach(save)
            bind = hook
            bind(grid.cellPressed, save, op="edit_cell")
            hook(button.idToggled, save)
            Action("open")
        def other(slot):
            slot.connect(callback)
    """})
    result = g7.scan(tmp_path)
    counts = g7.counts(result)
    assert counts["connect:clicked"] == counts["connect:cellChanged"] == counts["qaction"] == 1
    assert counts["connect:toggled"] == 1
    assert counts["connect:cellPressed"] == 0
    assert [d.op for d in result.declarations] == ["edit_cell"]
    assert len(result.problems) == 1 and "bind_signal" in result.problems[0]


@pytest.mark.parametrize("key", sorted(PLANTED))
def test_a_new_undeclared_site_fails_the_gate(tmp_path: Path, key: str) -> None:
    root = g7_project(tmp_path, {"base.py": "X = 1\n"})
    assert g7.check_g7(root) == []
    name, text = PLANTED[key]
    g7_plant(root, name, text)
    errors = g7.check_g7(root)
    assert errors == [
        f"quality/agent-parity-baseline.json: G7 {key}: 1 undeclared site(s), baseline 0; "
        "a new one was added (list every site with: python "
        f"scripts/agent_parity_gui_sources.py --sites {key}). {g7.HOW_TO_FIX}"
    ]


def test_a_new_key_in_a_handler_fails_with_its_line(tmp_path: Path) -> None:
    handler = (
        "from PyQt6.QtCore import Qt\n"
        "class View:\n"
        "    def keyPressEvent(self, event):\n"
        "        if event.key() == Qt.Key.Key_Delete:\n"
        "            return\n"
    )
    root = g7_project(tmp_path, {"view.py": handler})
    assert g7.check_g7(root) == []
    g7_plant(root, "view.py", handler + "        if event.key() == Qt.Key.Key_F:\n            return\n")
    errors = g7.check_g7(root)
    assert len(errors) == 1
    assert errors[0].startswith(
        "view.py:6: G7 key:View.keyPressEvent tests Qt.Key.Key_F, which is not in "
        "quality/agent-parity-baseline.json; declare it with "
        "declare_key('View.keyPressEvent', Qt.Key.Key_F, op=... or view_only=...)."
    )
    # Following the message turns the gate green again.
    g7_plant(
        root,
        "view.py",
        handler + "        if event.key() == declare_key('View.keyPressEvent', Qt.Key.Key_F,"
        " view_only='Frames the selection.'):\n            return\n",
    )
    assert g7.check_g7(root) == []


def test_a_new_key_handler_fails(tmp_path: Path) -> None:
    root = g7_project(tmp_path, {"base.py": "X = 1\n"})
    g7_plant(root, "tool.py", "class T:\n    def key_press(self, e):\n        return e.key() == Qt.Key.Key_Escape\n")
    [error] = g7.check_g7(root)
    assert error.startswith("tool.py:3: G7 key:T.key_press tests Qt.Key.Key_Escape")


def test_g7_a_count_below_the_baseline_fails_until_lowered(tmp_path: Path) -> None:
    root = g7_project(
        tmp_path,
        {"m.py": "def f(self, w):\n    QAction('x', self)\n    w.clicked.connect(f)\n"},
    )
    g7_plant(root, "m.py", "def f(self, w):\n    w.clicked.connect(f)\n")
    errors = g7.check_g7(root)
    assert errors == [
        "quality/agent-parity-baseline.json: G7 qaction: 0 undeclared site(s), baseline 1; "
        f"{g7.LOWER}"
    ]
    lowered, refusals = g7.lower_g7(g7.g7_counts(root), g7.load_baseline(root))
    assert refusals == [] and lowered["qaction"] == 0
    assert g7.check_g7(root, baseline=lowered) == []


def test_a_key_no_longer_tested_fails_until_lowered(tmp_path: Path) -> None:
    two = "class V:\n    def keyPressEvent(self, e):\n        return e.key() in (Qt.Key.Key_A, Qt.Key.Key_B)\n"
    root = g7_project(tmp_path, {"v.py": two})
    g7_plant(root, "v.py", two.replace(", Qt.Key.Key_B", ""))
    assert g7.check_g7(root) == [
        f"quality/agent-parity-baseline.json: G7 key:V.keyPressEvent no longer tests "
        f"Qt.Key.Key_B; {g7.LOWER}"
    ]
    lowered, refusals = g7.lower_g7(g7.g7_counts(root), g7.load_baseline(root))
    assert refusals == [] and lowered["key:V.keyPressEvent"] == ["Key_A"]
    assert g7.check_g7(root, baseline=lowered) == []


def test_g7_lower_never_raises_a_number(tmp_path: Path) -> None:
    root = g7_project(tmp_path, {"m.py": "def f(self):\n    QAction('x', self)\n"})
    g7_plant(root, "m.py", "def f(self):\n    QAction('x', self)\n    QAction('y', self)\n")
    g7_plant(root, "v.py", "class V:\n    def keyPressEvent(self, e):\n        return Qt.Key.Key_A\n")
    assert g7.lower_g7(g7.g7_counts(root), g7.load_baseline(root)) == (
        {},
        ["key:V.keyPressEvent: would add Key_A", "qaction: would raise 1 to 2"],
    )


def test_an_empty_baseline_argument_is_used_not_replaced(tmp_path: Path) -> None:
    root = g7_project(tmp_path, {"m.py": "def f(self):\n    QAction('x', self)\n"})
    assert g7.check_g7(root) == []
    assert any("G7 qaction: 1" in e for e in g7.check_g7(root, baseline={}))


def test_a_tree_with_no_python_file_is_blind(tmp_path: Path) -> None:
    root = g7_project(tmp_path, {"x.qml": "Item {}\n"})
    assert g7.check_g7(root) == [
        "src/open_garden_planner: G7 scanned no Python file; the gate is blind"
    ]


# --- malformed declarations --------------------------------------------------------


@pytest.mark.parametrize(
    "call,message",
    [
        (
            'bind_action("x", op="go", view_only="y")',
            "bind_action(...) declares both of op= and view_only=",
        ),
        ('bind_action("x", parent=self)', "bind_action(...) declares neither of op= and view_only="),
        ('bind_signal(w.clicked, f, view_only="  ")', "bind_signal(view_only=...) has an empty reason"),
        ("bind_signal(w.clicked, f, op=NAME)", "bind_signal(..., op=...) must be a string literal"),
        ('bind_action("x", op="not a name")', "bind_action(op='not a name') is not an operation name"),
        ('bind_action("x", **options)', "bind_action(...) unpacks its arguments"),
        (
            'declare_key("Nowhere.keyPressEvent", Qt.Key.Key_F, view_only="y")',
            "declare_key names the handler 'Nowhere.keyPressEvent'",
        ),
        ('declare_key("f", "F", view_only="y")', "declare_key needs a literal handler name"),
    ],
)
def test_a_malformed_declaration_fails(tmp_path: Path, call: str, message: str) -> None:
    root = g7_project(tmp_path, {"m.py": f"def f(self, w, NAME, options):\n    {call}\n"})
    errors = g7.check_g7(root)
    assert len(errors) == 1
    assert errors[0].startswith(f"m.py:2: {message}"), errors


# --- op= names an operation ----------------------------------------------------------

REGISTRY = {
    "core/operations.py": "OPERATIONS = {}\ndef operation(**kw):\n    return lambda f: f\n",
    "ui/operations/garden.py": (
        "from open_garden_planner.core.operations import operation\n"
        '@operation(domain="garden", effect="plan_write", gate="write_token")\n'
        "def record_soil_test(ctx, *, bed_id=None):\n    return {}\n"
        '@operation(name="renamed", domain="garden", effect="read", gate="open")\n'
        "def _body(ctx):\n    return {}\n"
    ),
}


def test_declared_operations_reads_the_registry_from_the_source(tmp_path: Path) -> None:
    assert g7.declared_operations(g7_project(tmp_path / "none", {"m.py": ""})) is None
    root = g7_project(tmp_path / "some", REGISTRY)
    assert g7.declared_operations(root) == {"record_soil_test", "renamed"}


def test_an_op_that_names_no_operation_fails(tmp_path: Path) -> None:
    menu = 'def f(self):\n    bind_action("x", op="{name}", parent=self)\n'
    root = g7_project(tmp_path, {**REGISTRY, "menu.py": menu.format(name="record_soil_test")})
    assert g7.check_g7(root) == []
    g7_plant(root, "menu.py", menu.format(name="record_soil_tset"))
    assert g7.check_g7(root) == [
        "menu.py:2: bind_action(op='record_soil_tset') names no registered operation; name an "
        "operation from core/operations.py's OPERATIONS, or add the operation first"
    ]


# --- the real repository -----------------------------------------------------------


@pytest.fixture(scope="module")
def real_scan() -> g7.Scan:
    return g7.scan(REPO)


def test_the_real_tree_passes_the_gate() -> None:
    assert g7.check_g7(REPO) == []


def test_the_scan_is_not_blind(real_scan: g7.Scan) -> None:
    counts = g7.counts(real_scan)
    assert real_scan.python_files > 400
    assert real_scan.qml_files >= 3
    # Undeclared connections shrink as handlers move to bind_signal (#826 groups A and C); the
    # scan is blind only if it sees few connections in total, declared ones included. The
    # sums are the durable guards (#826 group C: 336 connections, 192 actions, 110 key
    # codes, each counted plus declared); the raw floors below head for zero.
    declared_signals = sum(1 for d in real_scan.declarations if d.helper == "bind_signal")
    connections = sum(v for k, v in counts.items() if k.startswith("connect:"))
    assert connections + declared_signals > 330
    # Floors near the measured counts (#826 group C: 118 connections; clicked 40,
    # currentIndexChanged 19, valueChanged 27, triggered 4, toggled 10; 12 key tables;
    # group A had left 296, 107, 46, 44, 30, 25 and 57; #826 group B left 40 connections;
    # clicked 11, currentIndexChanged 7, valueChanged 13, triggered 1, toggled 2), so a
    # scanner that stops seeing one family cannot hide in the slack. A burn-down PR that
    # declares sites lowers the floor it crosses, in the same change, never by more than it
    # declared.
    assert connections >= 36, "the raw connections too, as for QAction below"
    # #1255 bound the five Properties-panel Size spin boxes (and the two Position
    # ones before them) through bind_signal(..., op="resize_object"), lowering
    # connect:valueChanged 13 -> 11 -> 6; the floor follows the measured count.
    floors = {"connect:clicked": 7, "connect:currentIndexChanged": 6,
              "connect:valueChanged": 6, "connect:triggered": 1, "connect:toggled": 1}
    seen = {family: counts.get(family, 0) for family in floors}
    assert all(seen[family] >= floor for family, floor in floors.items()), seen
    # Undeclared QAction sites shrink as entries move to bind_action (#815, #824); the scan
    # is blind only if it sees few QAction constructions in total.
    declared_actions = sum(1 for d in real_scan.declarations if d.helper == "bind_action")
    assert counts["qaction"] + declared_actions > 185
    # ... and the raw QAction count is checked on its own too: the sum alone would pass a
    # scanner that no longer sees a single bare ``QAction(...)`` (#835 review; one remains
    # after #826 group C, the Exit entry, so the floor is that one).
    assert counts["qaction"] >= 1
    # PolygonTool.key_press's Return/Enter now declare op="create_object" (#1258),
    # lowering the raw key-handler tables from 10 to 9.
    assert sum(1 for k in counts if k.startswith("key:")) >= 8
    # Key codes, counted and declared together: a scanner that stops seeing Qt.Key tests
    # (or declare_key calls) fails here even after the raw key tables reach zero.
    declared_keys = sum(1 for d in real_scan.declarations if d.helper == "declare_key")
    key_codes = sum(len(v) for k, v in counts.items() if k.startswith("key:"))
    assert key_codes + declared_keys > 105


def test_the_committed_baseline_states_every_count_key() -> None:
    baseline = g7.load_baseline(REPO)
    assert set(g7.COUNT_KEYS) <= set(baseline)


def _known_operations() -> set[str]:
    """The operation names an ``op=`` may use: the live ``OPERATIONS`` after the app's
    host has imported every domain, which must equal the scanner's own source read."""
    import open_garden_planner.app.agent_host  # noqa: F401  (registers every domain)
    from open_garden_planner.core.operations import OPERATIONS

    live = set(OPERATIONS)
    assert g7.declared_operations(REPO) == live
    return live


def test_every_declared_operation_exists(real_scan: g7.Scan) -> None:
    known = _known_operations()
    assert "record_soil_test" in known
    assert g7.unknown_operations(real_scan, known) == []


def test_the_garden_menu_is_the_worked_example(real_scan: g7.Scan) -> None:
    """The four Garden entries are declared; later conversions in the file may add more."""
    source = (REPO / g7.PACKAGE / "app/application.py").read_text(encoding="utf-8")
    lines = source.splitlines()
    start = next(i for i, line in enumerate(lines) if "def _setup_garden_menu" in line)
    end = next(i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith("def "))
    garden = [
        d for d in real_scan.declarations
        if d.file == "app/application.py" and start < d.line <= end
    ]
    assert [(d.helper, d.op) for d in garden] == [
        ("bind_action", "record_soil_test"),
        ("bind_action", None),
        ("bind_action", None),
        ("bind_action", None),
    ]
    assert all(d.op or (d.view_only and d.view_only.strip()) for d in garden)


@pytest.mark.parametrize("key", ["qaction", "add_action_text", "connect:clicked", "qml_input"])
def test_a_planted_site_beside_the_real_tree_fails(
    tmp_path: Path, real_scan: g7.Scan, key: str
) -> None:
    """The real tree plus one planted site, against the committed baseline.

    Merging the two scans stands in for planting into a copy of the tree, which took
    over 100 s on Windows for copying 500 files.
    """
    baseline = g7.load_baseline(REPO)
    assert g7.compare(g7.counts(real_scan), baseline, real_scan) == []
    name, text = PLANTED[key]
    g7_project(tmp_path, {name: text}, baseline={})
    planted = g7.scan(tmp_path)
    merged = g7.Scan(sites=real_scan.sites + planted.sites, declarations=real_scan.declarations)
    [error] = g7.compare(g7.counts(merged), baseline, merged)
    assert f"G7 {key}: {baseline[key] + 1} undeclared site(s), baseline {baseline[key]}" in error


def test_main_reports_and_lists_sites(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = g7_project(tmp_path, {"m.py": "X = 1\n"})
    assert g7.main(["--root", str(root)]) == 0
    g7_plant(root, "m.py", "def f(self):\n    QAction('x', self)\n")
    assert g7.main(["--root", str(root)]) == 1
    assert "Agent parity gate G7 failed: 1 finding(s)." in capsys.readouterr().out
    assert g7.main(["--root", str(root), "--sites", "qaction"]) == 0
    assert capsys.readouterr().out.strip() == "m.py:2: qaction"
    with pytest.raises(SystemExit):
        g7.main(["--root", str(root), "--update-baseline"])  # check_agent_parity's flag


# --- G7 inside check_agent_parity ---------------------------------------------------


def test_g7_runs_inside_the_parity_gate_and_a_raise_is_refused(copy: Path) -> None:
    """check() (and so CI's run of the script) sees a new undeclared GUI site, and
    --update-baseline refuses to write rather than raise G7's number."""
    original = (copy / BASELINE).read_text(encoding="utf-8")
    before = baseline(copy)[g7.SECTION]["qaction"]
    plant(copy, "ui/planted_g7.py", "def f(self):\n    QAction('x', self)\n")
    message = (
        f"{BASELINE}: G7 qaction: {before + 1} undeclared site(s), baseline {before}; a new "
        "one was added (list every site with: python scripts/agent_parity_gui_sources.py "
        f"--sites qaction). {g7.HOW_TO_FIX}"
    )
    assert check(copy) == [message]
    assert update_baseline(copy) == ([message], False)
    assert (copy / BASELINE).read_text(encoding="utf-8") == original


def test_g7_is_lowered_by_the_shared_update_baseline(copy: Path) -> None:
    data = baseline(copy)
    actual = data[g7.SECTION]["qaction"]
    data[g7.SECTION]["qaction"] = actual + 1
    write_baseline(copy, data)
    assert check(copy) == [
        f"{BASELINE}: G7 qaction: {actual} undeclared site(s), baseline {actual + 1}; "
        f"{g7.LOWER}"
    ]
    assert update_baseline(copy) == ([], True)
    written = baseline(copy)
    assert written[g7.SECTION]["qaction"] == actual
    assert written["_comment"] == data["_comment"]
    assert check(copy) == []


def test_a_baseline_without_its_g7_section_fails_until_the_bootstrap_writes_it(
    copy: Path,
) -> None:
    """A renamed G7 section is bootstrap-allowed by --update-baseline (#1176)."""
    data = baseline(copy)
    del data[g7.SECTION]
    write_baseline(copy, data)
    problem = f"{BASELINE}: {g7.SECTION} must be an object of gate G7's counts (#815)"
    assert check(copy) == [problem]
    assert update_baseline(copy) == ([], True)
    assert baseline(copy)[g7.SECTION] == g7.g7_counts(copy)
    assert check(copy) == []


def test_widening_g7_does_not_allow_earlier_counts_to_increase() -> None:
    old = json.dumps({"g7_v2": {"connect:clicked": 1}})
    new = json.dumps({g7.SECTION: {"connect:clicked": 2, "connect:accepted": 1}})
    [error] = compare_with_base("[]", "[]", old, new, [], "b")
    assert "connect:clicked is 2 here and 1 on b" in error


@pytest.mark.parametrize(("key", "invalid"), [
    ("connect:clicked", "2"), ("qaction", True), ("qshortcut", []),
    ("key:V.keyPressEvent", 0), ("key:V.keyPressEvent", ["Key_A", 4]),
])
def test_g7_refuses_invalid_count_types_in_both_checks(key: str, invalid: object) -> None:
    expected = [f"{BASELINE}: invalid G7 count for {key}"]
    assert g7.compare({}, {key: invalid}, g7.Scan()) == expected
    old = json.dumps({g7.SECTION: {}})
    new = json.dumps({g7.SECTION: {key: invalid}})
    assert compare_with_base("[]", "[]", old, new, [LABEL], "b") == expected


def test_a_g7_number_raised_against_the_base_fails() -> None:
    section = g7.SECTION
    old = json.dumps({section: {"qaction": 2, "key:V.keyPressEvent": ["Key_A"]}})
    new = json.dumps({section: {"qaction": 3, "key:V.keyPressEvent": ["Key_A", "Key_B"]}})
    assert compare_with_base("[]", "[]", old, new, [LABEL], "origin/master") == [
        f"{BASELINE}: {section}.key:V.keyPressEvent lists Key_B here but not on "
        "origin/master. A baseline number is never raised; declare the entry with "
        "ui/operations/binding.py",
        f"{BASELINE}: {section}.qaction is 3 here and 2 on origin/master. A baseline number "
        "is never raised; declare the entry with ui/operations/binding.py",
    ]
    lowered = json.dumps({section: {"qaction": 1, "key:V.keyPressEvent": []}})
    assert compare_with_base("[]", "[]", old, lowered, [], "b") == []
    # The pull request that introduces the section has no base section to compare.
    assert compare_with_base("[]", "[]", json.dumps({}), new, [], "b") == []

def test_a_method_name_is_not_followed_as_a_helper() -> None:
    """#1176 review: ``ctx.save()`` is not a call to a helper function named save."""
    sections, errors = _operation_counts({
        "ui/operations/planted.py":
            "@operation()\n"
            "def op(ctx):\n    ctx.save()\n\n"
            "def save(ctx, cmd):\n    ctx.command_manager.execute(cmd)\n",
    })
    assert errors == []
    assert sections["G1_operation_sites"] == {
        "ui/operations/planted.py::save::execute": 1,
    }

def test_a_nested_closure_reaches_its_helper() -> None:
    """#1176 review: a helper called from an @operation's closure is reachable."""
    sections, errors = _operation_counts({
        "ui/operations/planted.py":
            "@operation()\n"
            "def op(ctx, cmd):\n"
            "    def inner(value):\n        helper(ctx, value)\n"
            "    inner(cmd)\n\n"
            "def helper(ctx, cmd):\n    ctx.command_manager.execute(cmd)\n",
    })
    assert errors == []
    assert sections["G1_operation_sites"] == {}

def test_a_plain_helper_construction_and_push_are_both_counted() -> None:
    """#1176 P1-9's planted route: a construction and its push in one plain helper."""
    sections, errors = _operation_counts({
        "ui/operations/planted.py":
            "def sparkle(ctx, item):\n"
            "    ctx.command_manager.execute(CreateItemCommand(ctx.scene, item, 'x'))\n",
    })
    assert errors == []
    assert sections["G1_operation_sites"] == {
        "ui/operations/planted.py::sparkle::CreateItemCommand": 1,
        "ui/operations/planted.py::sparkle::execute": 1,
    }
# =========================================== #1177 P2 #5: allow-list growth in PR mode


def _allow_text(name: str, *entries: str) -> str:
    body = "".join(f'    "{entry}": "reason",\n' for entry in entries)
    return f"{name}: dict[str, str] = {{\n{body}}}\n"


GUI_ONLY = ("src/open_garden_planner/core/operations.py", "GUI_ONLY_KWARGS")


def test_growth_of_a_scanner_allow_list_needs_the_label() -> None:
    base = {GUI_ONLY: _allow_text("GUI_ONLY_KWARGS", "old")}
    head = {GUI_ONLY: _allow_text("GUI_ONLY_KWARGS", "old", "new")}
    errors = compare_allow_lists(base, head, labelled=False)
    assert len(errors) == 1
    assert "GUI_ONLY_KWARGS gains 'new'" in errors[0]
    assert "agent-parity-exemption" in errors[0]
    assert compare_allow_lists(base, head, labelled=True) == []


def test_pr_mode_refuses_gui_only_kwargs_growth_without_the_label(tmp_path: Path) -> None:
    """#1176 P1-10: --exemptions-vs-base refuses growth of GUI_ONLY_KWARGS against
    the real base unless the pull request carries the owner's label."""
    root = tmp_path / "git"
    ops = root / PKG / "core/operations.py"
    ops.parent.mkdir(parents=True)
    base = 'GUI_ONLY_KWARGS: dict[str, str] = {\n    "old": "a reason",\n}\n'
    ops.write_text(base, encoding="utf-8")
    (root / "quality").mkdir()
    (root / EXEMPTIONS).write_text("[]\n", encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, *GIT_ID, "add", ".")
    _git(root, *GIT_ID, "commit", "-q", "-m", "base")
    _git(root, "update-ref", "refs/remotes/origin/master", "HEAD")
    ops.write_text(base.replace(
        '"old": "a reason",\n', '"old": "a reason",\n    "new": "another reason",\n'
    ), encoding="utf-8")
    errors, note = against_base(root, _env([]))
    assert errors == [
        f"{PKG}/core/operations.py: GUI_ONLY_KWARGS gains 'new' against the base. Growth "
        "of a scanner allow-list needs the owner's agent-parity-exemption label; agents "
        "never apply it"
    ], note
    errors, _note = against_base(root, _env([LABEL]))
    assert errors == []


def test_g4_pr_checks_gui_only_pairs_and_fixed_optional_arguments(tmp_path: Path) -> None:
    root = tmp_path / "git"
    ops = root / PKG / "ui/operations/layers.py"
    tool = root / PKG / "agent_api/tools/layers.py"
    table = root / PKG / "core/operations.py"
    for path in (ops, tool, table):
        path.parent.mkdir(parents=True)
    table.write_text("GUI_ONLY_KWARGS = {'panel_edit': 'resize_object only'}", encoding="utf-8")
    base = (
        "@operation()\ndef resize_object(ctx, *, panel_edit=False): pass\n"
        "@operation(name='reorder_layers')\ndef reorder(ctx, *, layer_ids, sparkle=False): pass\n"
    )
    ops.write_text(base, encoding="utf-8")
    call = (
        "@r.tool()\ndef reorder(layer_ids, sparkle):\n"
        "    providers.call('reorder_layers', layer_ids=layer_ids, sparkle=sparkle)\n"
    )
    tool.write_text(call, encoding="utf-8")
    (root / "quality").mkdir()
    (root / EXEMPTIONS).write_text("[]\n", encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, *GIT_ID, "add", ".")
    _git(root, *GIT_ID, "commit", "-q", "-m", "base")
    _git(root, "update-ref", "refs/remotes/origin/master", "HEAD")
    ops.write_text(base.replace("layer_ids,", "layer_ids, panel_edit=False,"), encoding="utf-8")
    errors, _ = against_base(root, _env([]))
    assert len(errors) == 1 and "reorder_layers.panel_edit" in errors[0], errors
    assert against_base(root, _env([LABEL]))[0] == []
    tool.write_text(call.replace("sparkle=sparkle", "sparkle=True"), encoding="utf-8")
    errors, _ = against_base(root, _env([LABEL]))
    assert len(errors) == 1 and "reorder_layers.sparkle" in errors[0], errors


def test_shrinking_or_keeping_an_allow_list_is_fine() -> None:
    base = {GUI_ONLY: _allow_text("GUI_ONLY_KWARGS", "old", "gone")}
    head = {GUI_ONLY: _allow_text("GUI_ONLY_KWARGS", "old")}
    assert compare_allow_lists(base, head, labelled=False) == []


def test_a_surface_readers_addition_needs_the_label() -> None:
    identity = ("scripts/agent_parity_sources.py", "SURFACES")
    base = {
        identity: (
            "SURFACES = (Surface(name='A', readers=('one',)),)\n"
        )
    }
    head = {
        identity: (
            "SURFACES = (Surface(name='A', readers=('one', 'two')),)\n"
        )
    }
    errors = compare_allow_lists(base, head, labelled=False)
    assert len(errors) == 1 and "SURFACES.readers" in errors[0]


# ======================================== #1177 P2 #1: GUI-only actions by design


def test_the_gui_only_by_design_list_is_real_and_documented() -> None:
    """Exit, About, ... are GUI-only on purpose; the list cannot drift silently."""
    from open_garden_planner.core.app_settings import NOT_A_CHOICE
    from open_garden_planner.core.operations import OPERATIONS

    listed = set(g7.GUI_ONLY_BY_DESIGN)
    assert listed
    # A GUI-only action is not an agent action.
    assert not (listed & set(OPERATIONS))
    # And it is not one of the settings that are "not a choice" (the other category).
    assert not (listed & set(NOT_A_CHOICE))
    docs = (REPO / "docs/08-crosscutting-concepts/README.md").read_text(encoding="utf-8")
    start = docs.index("GUI-only by design")
    paragraph = " ".join(docs[start : start + 1800].lower().split())
    missing = [name for name in listed if name not in paragraph]
    assert missing == [], f"state these in section 8.38: {missing}"


#: #1177 P2 #1: the G7 evidence of each GUI-only-by-design entry, period by period.
#: A declaration is (file, helper, view_only phrase, how many such declarations); a raw
#: counted site is (file, G7 site key, how many); an anchor is a source fragment that is
#: deliberately not a G7 input path (a toolkit dialog or a window layout control).
_GUI_ONLY_DECLARATIONS: dict[str, tuple[tuple[str, str, str, int], ...]] = {
    "about": (("app/application.py", "bind_action", "Shows the About window.", 1),),
    "keyboard shortcuts": (
        ("app/application.py", "bind_action", "Shows the keyboard shortcuts reference.", 1),
    ),
    "connect ai assistant": (
        (
            "app/application.py",
            "bind_action",
            "Opens the Connect AI Assistant window; its own buttons are separate entries.",
            1,
        ),
    ),
    "preferences \"test\" buttons": (
        (
            "ui/dialogs/preferences_dialog.py",
            "bind_signal",
            "Tests the typed key against the provider; nothing is saved.",
            3,
        ),
    ),
    "before/after wipe line": (
        (
            "ui/view3d/wipe.py",
            "declare_event",
            "moves the before/after wipe line; a view-only split of the picture",
            1,
        ),
        (
            "ui/view3d/wipe.py",
            "declare_key",
            "Moves the comparison's split line.",
            2,
        ),
        ("ui/view3d/wipe.py", "bind_signal", "Closes the before/after comparison.", 1),
    ),
}
_GUI_ONLY_RAW_SITES: dict[str, tuple[tuple[str, str, int], ...]] = {
    "exit": (("app/application.py", "qaction", 1), ("app/application.py", "connect:triggered", 1)),
    "update bar's download & install": (("ui/widgets/update_bar.py", "connect:clicked", 1),),
    # the compatibility button and the message button of the unavailable pane (both
    # write the render-mode setting file through Init3DGuard, never plan data)
    "3d software/hardware flag": (("ui/view3d/workspace.py", "connect:clicked", 2),),
}
_GUI_ONLY_ANCHORS: dict[str, tuple[tuple[str, str], ...]] = {
    "autosave recovery": (("app/application.py", "def _offer_recovery"),),
    "print page setup": (("ui/dialogs/print_dialog.py", "QPrintPreviewDialog(printer, parent)"),),
    "split divider": (
        ("ui/view3d/workspace.py", "self._splitter.splitterMoved.connect(self._remember_split)"),
    ),
}


def test_each_gui_only_by_design_entry_matches_its_g7_declarations(real_scan: g7.Scan) -> None:
    """#1177 P2 #1: the list is checked ENTRY BY ENTRY against G7, not only as a set of
    names. Each declaration named as evidence exists, is a ``view_only=`` declaration (never
    an ``op=``), and is counted to the expected number; each raw counted site is still a
    counted G7 site; each non-G7 anchor is a toolkit dialog or a layout control outside G7's
    input paths. An entry with no evidence, or evidence that moved to an operation, fails."""
    listed = set(g7.GUI_ONLY_BY_DESIGN)
    evidence_keys = set(_GUI_ONLY_DECLARATIONS) | set(_GUI_ONLY_RAW_SITES) | set(_GUI_ONLY_ANCHORS)
    assert evidence_keys == listed
    assert not (set(_GUI_ONLY_DECLARATIONS) & set(_GUI_ONLY_RAW_SITES))
    assert not (set(_GUI_ONLY_DECLARATIONS) & set(_GUI_ONLY_ANCHORS))
    assert not (set(_GUI_ONLY_RAW_SITES) & set(_GUI_ONLY_ANCHORS))
    for name, expected in _GUI_ONLY_DECLARATIONS.items():
        for file, helper, phrase, count in expected:
            matches = [
                d for d in real_scan.declarations
                if d.file == file and d.helper == helper and d.op is None
                and d.view_only is not None and phrase in d.view_only
            ]
            assert len(matches) == count, (name, file, helper, phrase, matches)
    for name, expected in _GUI_ONLY_RAW_SITES.items():
        for file, key, count in expected:
            matches = [site for site in real_scan.sites if site.file == file and site.key == key]
            assert len(matches) == count, (name, file, key, matches)
    for name, expected in _GUI_ONLY_ANCHORS.items():
        for file, fragment in expected:
            source = (REPO / g7.PACKAGE / file).read_text(encoding="utf-8")
            assert fragment in source, (name, file, fragment)
            # The anchor is not a G7 declaration or a counted site in disguise.
            assert not [
                d for d in real_scan.declarations
                if d.file == file and d.op is not None and d.op in fragment
            ], (name, file)


def test_a_surface_reader_added_to_another_surface_is_still_growth() -> None:
    identity = ("scripts/agent_parity_sources.py", "SURFACES")
    base = {identity: "SURFACES = (Surface(name='A', readers=('one',)),)\n"}
    head = {
        identity: (
            "SURFACES = (Surface(name='A', readers=('one',)),"
            " Surface(name='B', readers=('one',)))\n"
        )
    }
    errors = compare_allow_lists(base, head, labelled=False)
    assert len(errors) == 1 and "B:one" in errors[0]


def test_an_unparseable_allow_list_fails_closed() -> None:
    base = {GUI_ONLY: _allow_text("GUI_ONLY_KWARGS", "old")}
    head = {GUI_ONLY: "GUI_ONLY_KWARGS = dict(old='reason')\n"}
    errors = compare_allow_lists(base, head, labelled=False)
    assert len(errors) == 1 and "<unparseable>" in errors[0]

def test_a_disappearing_allow_list_fails_closed() -> None:
    base = {GUI_ONLY: _allow_text("GUI_ONLY_KWARGS", "old")}
    head = {GUI_ONLY: "X = 1\n"}
    errors = compare_allow_lists(base, head, labelled=False)
    assert len(errors) == 1 and "no longer a literal" in errors[0]

def test_a_second_allow_list_assignment_fails_closed() -> None:
    base = {GUI_ONLY: _allow_text("GUI_ONLY_KWARGS", "old")}
    head = {
        GUI_ONLY: _allow_text("GUI_ONLY_KWARGS", "old")
        + "GUI_ONLY_KWARGS = {'new': 'reason'}\n"
    }
    errors = compare_allow_lists(base, head, labelled=False)
    assert len(errors) == 1 and "<unparseable>" in errors[0]


def test_every_real_allow_list_parses_as_names() -> None:
    """A list the reader cannot parse would silently allow growth (review round 2).

    ``_literal_names`` returns ``{"<unparseable>"}`` for a form it cannot read (for
    example a ``frozenset({...})`` call); comparing that marker on both sides yields
    no added name, so the label gate would be blind to a real addition.
    """
    from scripts.check_agent_parity import ALLOW_LISTS, _literal_names

    for where, name in ALLOW_LISTS:
        text = (REPO / where).read_text(encoding="utf-8")
        names = _literal_names(text, name)
        assert names is not None, (where, name)
        assert "<unparseable>" not in names, (where, name, sorted(names))


def test_growth_of_the_real_flat_write_allow_lists_is_refused() -> None:
    """Adding a name to either flat-write exclusion list must trip the label gate.

    This uses the repository's own source text, so an AST form the reader cannot
    enumerate (``frozenset(...)``) fails here instead of hiding growth.
    """
    from scripts.check_agent_parity import ALLOW_LISTS

    base: dict[tuple[str, str], str] = {}
    head: dict[tuple[str, str], str] = {}
    for identity in ALLOW_LISTS:
        where, name = identity
        text = (REPO / where).read_text(encoding="utf-8")
        base[identity] = text
        head[identity] = text
    source_identity = ("scripts/agent_parity_sources.py", "TRANSIENT_ATTR_PREFIXES")
    source_text = head[source_identity]
    assert '"_animation",\n)' in source_text
    head[source_identity] = source_text.replace(
        '"_animation",\n)', '"_animation", "_probe_new",\n)', 1
    )
    lifecycle_identity = ("scripts/agent_parity_sources.py", "COMMAND_LIFECYCLE")
    lifecycle_text = head[lifecycle_identity]
    assert '"__new__",\n)' in lifecycle_text
    head[lifecycle_identity] = lifecycle_text.replace(
        '"__new__",\n)', '"__new__", "probe_new",\n)', 1
    )
    errors = compare_allow_lists(base, head, labelled=False)
    joined = "\n".join(errors)
    assert "TRANSIENT_ATTR_PREFIXES gains '_probe_new'" in joined, errors
    assert "COMMAND_LIFECYCLE gains 'probe_new'" in joined, errors
    assert compare_allow_lists(base, head, labelled=True) == []


# ============================================= #1176 P1-11: widened G7 input paths


@pytest.mark.parametrize(
    "signal",
    [
        "pressed", "released", "returnPressed", "textChanged", "itemClicked",
        "itemDoubleClicked", "itemChanged", "itemActivated", "idClicked",
        "checkStateChanged", "currentRowChanged", "currentItemChanged",
        "selectionChanged", "doubleClicked", "accepted", "buttonClicked", "sliderMoved",
        "cellDoubleClicked",
    ],
)
def test_a_widened_input_signal_is_counted(tmp_path: Path, signal: str) -> None:
    """Each signal the first list missed is now a counted connection (#1176 P1-11)."""
    counts = counts_of(
        tmp_path, f"def build(self):\n    self.widget.{signal}.connect(self.go)\n"
    )
    assert counts[f"connect:{signal}"] == 1


@pytest.mark.parametrize("method", g7.EVENT_METHODS)
def test_an_event_override_is_counted(tmp_path: Path, method: str) -> None:
    counts = counts_of(
        tmp_path, f"class View:\n    def {method}(self, event):\n        pass\n"
    )
    assert counts[f"event:View.{method}"] == 1


def test_a_declared_event_is_not_counted(tmp_path: Path) -> None:
    counts = counts_of(
        tmp_path,
        "class View:\n"
        "    def mousePressEvent(self, event):\n"
        '        declare_event("View.mousePressEvent", view_only="selects nothing")\n',
    )
    assert counts.get("event:View.mousePressEvent", 0) == 0


@pytest.mark.parametrize(
    "declaration",
    [
        'declare_event("View.mousePressEvent")',
        'declare_event("View.mousePressEvent", op="x", view_only="why")',
        'declare_event("View.mousePressEvent", view_only="   ")',
        "declare_event(name, view_only='why')",
    ],
)
def test_a_malformed_event_declaration_fails(tmp_path: Path, declaration: str) -> None:
    g7_project(
        tmp_path,
        {"m.py": f"class View:\n    def mousePressEvent(self, event):\n        {declaration}\n"},
    )
    errors = g7.check_g7(tmp_path)
    assert errors and "declare_event" in errors[0]


def test_a_declared_event_naming_no_handler_fails(tmp_path: Path) -> None:
    g7_project(
        tmp_path,
        {
            "m.py": (
                "class View:\n"
                "    def mousePressEvent(self, event):\n"
                '        declare_event("Other.mousePressEvent", view_only="why")\n'
            )
        },
    )
    errors = g7.check_g7(tmp_path)
    assert any("Other.mousePressEvent" in error for error in errors)


def test_the_flat_write_allow_lists_are_label_gated() -> None:
    """#1176 P1-12: the two flat-write exclusion lists join the label-gated allow-lists."""
    from scripts.check_agent_parity import ALLOW_LISTS

    assert ("scripts/agent_parity_sources.py", "TRANSIENT_ATTR_PREFIXES") in ALLOW_LISTS
    assert ("scripts/agent_parity_sources.py", "COMMAND_LIFECYCLE") in ALLOW_LISTS


# ============================================ #1176 P1-12: flat plan writes


def _flat_counts(
    source: str, rel: str = "ui/probe.py"
) -> tuple[dict[str, dict[str, int]], list[str]]:
    counts, errors = _count(tree_of({rel: textwrap.dedent(source)}), [])
    return counts.sections, errors


@pytest.mark.parametrize(
    "source,key",
    [
        ('def sparkle(item):\n    item.metadata["x"] = 1\n', "metadata:sparkle"),
        ("def glitter(item):\n    item.sparkle = True\n", "item.sparkle="),
        ("def dance(scene):\n    scene.layers.append(None)\n", "mutate:scene.layers.append"),
        (
            "def twinkle(project_manager):\n    project_manager._location = {}\n",
            "project_manager._location=",
        ),
    ],
)
def test_a_flat_plan_write_is_counted(source: str, key: str) -> None:
    """Fable's routes G2-f, G2-g, G2-i and G3-c each land in G2 (#1176 P1-12)."""
    counts, errors = _flat_counts(source)
    assert counts["G2_flat_writes"][key] == 1
    assert errors == []


@pytest.mark.parametrize("statement", [
    "bed.name = 'A'", "layer.visible = False", "self._layer.locked = True",
    "self._bed.name = 'A'", "item.setPos(100, 100)", "self._item.setRotation(30)",
    "bed.setRect(0, 0, 10, 10)", "plant.moveBy(10, 0)", "layer.setVisible(False)",
    "self._selected_item.setPos(p)", "bed_item.name = 'A'", "self._plant_item.setScale(2)",
    "selected.setPos(200, 300)", "self._selected.moveBy(1, 2)",
    "setattr(item, 'name', 'x')", "del item.metadata['x']", "delattr(plant, 'name')",
    "item.metadata.update(x=True)", "self.plant.set_metadata('x', 1)",
    "self._project_manager._location['latitude'] = 1", "plant.name = 'x'",
    "self._scene.layers[0] = x", "item.metadata.clear()", "scene.fields.update(x=1)",
    "item.name = 'x'", "item.metadata['x'] = True",
    "item.metadata['plant_species']['family'] = 'Lamiaceae'",
    "item.metadata['plant_instance'].update(current_spread_cm=30)",
    "item.metadata['plant_species']['edible_parts'].append('fruit')",
    "del item.metadata['x']['y']", "scene.layers[0].visible = False",
    "self._scene.layers[0].setVisible(False)", "scene.layers[0].items.clear()",
])
def test_a_dialog_apply_method_cannot_bypass_g2(statement: str) -> None:
    sections, errors = _flat_counts(
        "class PruningDialog(QDialog):\n"
        "    def _apply(self, item, plant, bed, layer):\n"
        f"        {statement}\n",
        rel="ui/dialogs/pruning.py",
    )
    assert sum(sum(sections[k].values()) for k in ("G2_flat_writes", "G2_in_place_writes")) == 1
    assert errors == []


def test_an_item_writing_its_own_plan_field_is_counted() -> None:
    counts, errors = _flat_counts(
        "class GardenThingItem:\n"
        "    def set_name(self):\n"
        "        self._name = 'x'\n",
        rel="ui/canvas/items/probe.py",
    )
    assert counts["G2_flat_writes"]["GardenThingItem._name="] == 1
    assert errors == []


@pytest.mark.parametrize(
    "source",
    [
        # Command bodies restore state: the sanctioned path.
        'class Rename(Command):\n    def execute(self, item):\n        item.metadata["x"] = 1\n',
        'class Rename(Command):\n    def _apply(self, item):\n        item.metadata.update(x=1)\n',
        "def from_dict(self, item):\n    item.fill_color = 'red'\n",
        # Transient interaction/cache state is not plan data.
        "def hover(self, item):\n    item._cached_shadow = 1\n",
        "def drag(self, item):\n    item._is_dragging = True\n",
    ],
)
def test_a_flat_write_outside_the_rule_is_not_counted(source: str) -> None:
    counts, errors = _flat_counts(source)
    assert not counts["G2_flat_writes"] and not counts["G2_in_place_writes"]
    assert errors == []


def test_transient_prefix_filter_is_scoped_to_item_receivers() -> None:
    """#1176 P1-12 review: a scene/project-manager ``_cached``/``_last_`` write is plan
    data and must not hide behind the canvas-item transient exclusion."""
    counts, errors = _flat_counts(
        "def probe(scene, project_manager):\n"
        "    scene._cached_width = 5\n"
        "    project_manager._last_saved = 'x'\n"
    )
    assert counts["G2_flat_writes"]["scene._cached_width="] == 1
    assert counts["G2_flat_writes"]["project_manager._last_saved="] == 1
    assert errors == []


def test_a_flat_write_inside_an_operation_is_not_counted() -> None:
    counts, errors = _operation_counts(
        {
            "ui/operations/plan.py": (
                "from open_garden_planner.core.operations import operation\n"
                "@operation(domain='plan', effect='plan_write', gate='write_token')\n"
                "def plan_edit(ctx, *, item_id):\n"
                '    ctx.scene.metadata["x"] = 1\n'
            )
        }
    )
    assert "G2_flat_writes" not in counts or not counts["G2_flat_writes"]
    assert errors == []


def test_a_new_section_absent_on_the_base_is_bootstrap_allowed() -> None:
    """The owner's widening mechanism: a new section name replaces a widened scan."""
    section = "G2_flat_writes"
    key = "metadata:probe"
    new = json.dumps({section: {key: 1}})
    assert compare_with_base("[]", "[]", json.dumps({}), new, [], "b") == []
    # Once the section exists on the base (even empty), new keys are a raise.
    empty = json.dumps({section: {}})
    assert len(compare_with_base("[]", "[]", empty, new, [], "b")) == 1
