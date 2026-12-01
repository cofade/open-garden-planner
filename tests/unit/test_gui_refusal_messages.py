"""Every refusal code a GUI tool can meet has its own status text (package-2 review).

Each operation module declares the codes the body behind a GUI tool raises
(``cad_edits.FILLET_CODES``, ``editing.MIRROR_CODES``, ...). Two checks per tool:

* the declaration is complete: every literal code the body (and the helpers it calls)
  passes to ``OperationRefused`` is declared, so a new refusal cannot slip past;
* the tool's map covers the declaration, so no code falls through to a wrong sentence
  (before, fillet and chamfer showed "a constraint is attached" for any unknown code and
  offset showed "result is empty" for every refusal).
"""

from __future__ import annotations

import ast
import inspect
import textwrap
from collections.abc import Callable
from typing import Any

import pytest

from open_garden_planner.core.tools.refusal_messages import NO_CODE, message_for, refusal_code
from open_garden_planner.ui.operations import cad_edits, curve_edits, editing, resolve


def literal_codes(*functions: Callable[..., Any]) -> set[str]:
    """The string literals passed as the first argument of any ``...Refused(...)`` call."""
    codes: set[str] = set()
    for function in functions:
        tree = ast.parse(textwrap.dedent(inspect.getsource(function)))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", "")
            first = node.args[0]
            if name.endswith("Refused") and isinstance(first, ast.Constant):
                codes.add(str(first.value))
    return codes


def _mirror_map() -> dict[str, str]:
    from open_garden_planner.core.tools.mirror_tool import mirror_refusal_messages

    return mirror_refusal_messages(2)


def _fillet_map() -> dict[str, str]:
    from open_garden_planner.core.tools.fillet_tool import FilletTool

    return FilletTool.refusal_messages()


def _chamfer_map() -> dict[str, str]:
    from open_garden_planner.core.tools.chamfer_tool import ChamferTool

    return ChamferTool.refusal_messages()


def _offset_map() -> dict[str, str]:
    from open_garden_planner.core.tools.offset_tool import offset_refusal_messages

    return offset_refusal_messages()


def _construction_map() -> dict[str, str]:
    from open_garden_planner.core.tools.construction_tool import construction_refusal_messages

    return construction_refusal_messages()


def _array_map() -> dict[str, str]:
    from open_garden_planner.ui.canvas.clipboard_operations import array_refusal_messages

    return array_refusal_messages()


_CORNER_DYNAMIC = {code for code, _why in cad_edits._CORNER_REFUSALS.values()}

#: (tool, declared codes, the functions whose literal codes must be declared, extra
#: codes raised dynamically, the GUI map)
CASES: list[tuple[str, frozenset[str], tuple[Callable[..., Any], ...], set[str],
                  Callable[[], dict[str, str]]]] = [
    ("mirror", editing.MIRROR_CODES,
     (editing.mirror_items, editing._not_mirrorable, resolve.require_unconstrained_items),
     set(), _mirror_map),
    ("fillet", cad_edits.FILLET_CODES,
     (cad_edits.corner_edit, cad_edits._corner_target, resolve.resolve_item),
     _CORNER_DYNAMIC - {"distance_too_large"}, _fillet_map),
    ("chamfer", cad_edits.CHAMFER_CODES,
     (cad_edits.corner_edit, cad_edits._corner_target, resolve.resolve_item),
     _CORNER_DYNAMIC - {"radius_too_large"}, _chamfer_map),
    ("offset", cad_edits.OFFSET_CODES, (cad_edits.offset_object, resolve.resolve_item),
     set(), _offset_map),
    ("construction", curve_edits.CONSTRUCTION_LINE_CODES | curve_edits.CONSTRUCTION_CIRCLE_CODES,
     (curve_edits.create_construction_line, curve_edits.create_construction_circle),
     set(), _construction_map),
    ("array", editing.ARRAY_CODES,
     (editing.linear_array_items, editing.grid_array_items, editing.circular_array_items,
      editing.path_array_items, editing._whole_number, editing._number_in,
      editing._array_record, editing._array_copies, editing._require_constrainable,
      editing._refuse_clamped_constraints),
     set(), _array_map),
]
IDS = [case[0] for case in CASES]


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_the_declared_codes_are_complete(case: Any) -> None:
    name, declared, functions, dynamic, _map = case
    # One body serves fillet and chamfer; each raises only its own "too large" code.
    other = {"fillet": {"distance_too_large"}, "chamfer": {"radius_too_large"}}.get(name, set())
    raised = (literal_codes(*functions) | dynamic) - other
    assert raised - declared == set(), f"{name}: raised but not declared"


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_every_declared_code_has_a_status_text(case: Any, qtbot: Any) -> None:
    name, declared, _functions, _dynamic, build = case
    messages = build()
    missing = declared - set(messages)
    assert missing == set(), f"{name}: no GUI text for {sorted(missing)}"
    assert all(isinstance(text, str) and text for text in messages.values())


def test_an_unmapped_code_falls_back_without_raising(qtbot: Any) -> None:
    from open_garden_planner.core.operations import OperationRefused

    text = message_for({}, OperationRefused("brand_new", "x"))
    assert text and "brand_new" not in text
    assert refusal_code(ValueError("no code")) == NO_CODE


# ------------------------------------------------ package 3 (r1 review): the same convention


def _species_map() -> dict[str, str]:
    from open_garden_planner.app.application import GardenPlannerApp

    return GardenPlannerApp.species_refusal_messages()


def _satellite_map() -> dict[str, str]:
    from open_garden_planner.app.application import GardenPlannerApp

    return GardenPlannerApp.satellite_refusal_messages()


def _guild_template_map() -> dict[str, str]:
    from open_garden_planner.ui.dialogs.guild_template_editor import GuildTemplateEditor

    return GuildTemplateEditor.refusal_messages()


def _plant_list_import_map() -> dict[str, str]:
    from open_garden_planner.ui.panels.plant_lists_panel import PlantListsPanel

    return PlantListsPanel.import_refusal_messages()


def _p3_cases() -> list[tuple[str, frozenset[str], tuple[Callable[..., Any], ...],
                              Callable[[], dict[str, str]]]]:
    from open_garden_planner.ui.operations import guilds, libraries, network

    return [
        ("apply_species", network.APPLY_SPECIES_CODES,
         (network.apply_species_record, network.require_species_target, resolve.resolve_plant,
          resolve.resolve_item, resolve.require_unconstrained),
         _species_map),
        ("satellite", network.SATELLITE_CODES, (network.apply_satellite_background,),
         _satellite_map),
        ("guild_template", guilds.SAVE_TEMPLATE_CODES, (guilds.save_guild_template,),
         _guild_template_map),
        ("plant_list_import", libraries.IMPORT_LIST_CODES, (libraries.import_plant_list,),
         _plant_list_import_map),
    ]


P3_IDS = ["apply_species", "satellite", "guild_template", "plant_list_import"]


@pytest.mark.parametrize("index", range(len(P3_IDS)), ids=P3_IDS)
def test_package_3_declarations_are_complete_and_mapped(index: int, qtbot: Any) -> None:
    name, declared, functions, build = _p3_cases()[index]
    assert literal_codes(*functions) - declared == set(), f"{name}: raised but not declared"
    messages = build()
    assert declared - set(messages) == set(), f"{name}: no GUI text"
    assert all(isinstance(text, str) and text for text in messages.values())


def test_the_file_menus_codes_have_a_text(qtbot: Any) -> None:
    from open_garden_planner.ui.operations import files

    messages = files.refusal_messages()
    assert files.GUI_CODES - set(messages) == set()
    assert NO_CODE in messages


# The convention, enforced: inside ``except OperationRefused as x`` a GUI module may read
# ``x.code`` / ``x.__cause__`` and pass ``x`` to ``message_for``, a ``*refusal*`` mapping
# helper or a logger, nothing else.
# ``str(x)``, an f-string or ``.format(error=x)`` would show the agent's English text,
# which names tools, in a dialog (r1 review).
_ALLOWED_ATTRS = {"code", "__cause__"}
_ALLOWED_CALLS = {"message_for", "warning", "info", "debug", "error", "exception"}


def _gui_modules() -> list[Any]:
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "src" / "open_garden_planner"
    paths = [*sorted((root / "app").glob("*.py")), *sorted((root / "ui").rglob("*.py"))]
    return [p for p in paths if (root / "ui" / "operations") not in p.parents]


def _leaks(source: str) -> list[int]:
    tree = ast.parse(source)
    parents: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    bad: list[int] = []
    for handler in ast.walk(tree):
        if not isinstance(handler, ast.ExceptHandler) or handler.name is None:
            continue
        caught = ast.unparse(handler.type) if handler.type is not None else ""
        if "OperationRefused" not in caught:
            continue
        for statement in handler.body:
            for node in ast.walk(statement):
                if not (isinstance(node, ast.Name) and node.id == handler.name):
                    continue
                parent = parents.get(node)
                if isinstance(parent, ast.Attribute) and parent.attr in _ALLOWED_ATTRS:
                    continue
                if isinstance(parent, ast.Call) and node in parent.args:
                    func = parent.func
                    called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
                    # ... or a mapping helper named for it (``_file_refusal_text``,
                    # ``_report_constraint_refusal``), which reads ``.code`` itself.
                    if called in _ALLOWED_CALLS or "refusal" in called:
                        continue
                bad.append(node.lineno)
    return bad


def test_no_gui_handler_shows_a_refusals_agent_text() -> None:
    offenders = [
        f"{path.name}:{line}"
        for path in _gui_modules()
        for line in _leaks(path.read_text(encoding="utf-8"))
    ]
    assert offenders == [], "GUI code shows str(refused); map refused.code with message_for"


def test_the_guard_catches_a_leak() -> None:
    leak = "try:\n    run()\nexcept OperationRefused as refused:\n    box.show(str(refused))\n"
    fine = (
        "try:\n    run()\nexcept OperationRefused as refused:\n"
        "    logger.warning('x %s', refused)\n"
        "    if refused.code == 'a':\n"
        "        box.show(message_for(messages, refused))\n"
    )
    assert _leaks(leak) == [4]
    assert _leaks(fine) == []
