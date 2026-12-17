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
from typing import Any, cast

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


# ------------------------------------------------ package 3: the same convention


def _species_map() -> dict[str, str]:
    from open_garden_planner.app.application import GardenPlannerApp

    return GardenPlannerApp.species_refusal_messages()


def _panel_species_map() -> dict[str, str]:
    from open_garden_planner.ui.panels.plant_database_panel import PlantDatabasePanel

    return PlantDatabasePanel.species_refusal_messages()


def _satellite_map() -> dict[str, str]:
    from open_garden_planner.app.application import GardenPlannerApp

    return GardenPlannerApp.satellite_refusal_messages()


def _guild_template_map() -> dict[str, str]:
    from open_garden_planner.ui.dialogs.guild_template_editor import GuildTemplateEditor

    return GuildTemplateEditor.refusal_messages()


def _plant_list_file_map() -> dict[str, str]:
    from open_garden_planner.ui.panels.plant_lists_panel import PlantListsPanel

    return PlantListsPanel.list_file_refusal_messages()


def _p3_cases() -> list[tuple[str, frozenset[str], tuple[Callable[..., Any], ...],
                              Callable[[], dict[str, str]]]]:
    from open_garden_planner.ui.operations import guilds, libraries, network

    return [
        ("apply_species", network.APPLY_SPECIES_CODES | libraries.APPLY_CUSTOM_SPECIES_CODES,
         (network.apply_species_record, network.require_species_target, resolve.resolve_plant,
          resolve.resolve_item, resolve.require_unconstrained, libraries.apply_custom_species),
         _species_map),
        # #826 group B2: Load and Create Custom Plant run the same apply (#1168: as
        # apply_custom_species)
        ("apply_species_panel", network.APPLY_SPECIES_CODES | libraries.APPLY_CUSTOM_SPECIES_CODES,
         (network.apply_species_record, network.require_species_target, resolve.resolve_plant,
          resolve.resolve_item, resolve.require_unconstrained, libraries.apply_custom_species),
         _panel_species_map),
        ("satellite", network.SATELLITE_CODES, (network.apply_satellite_background,),
         _satellite_map),
        ("guild_template", guilds.SAVE_TEMPLATE_CODES, (guilds.save_guild_template,),
         _guild_template_map),
        ("plant_list_file", libraries.IMPORT_LIST_CODES | libraries.EXPORT_LIST_CODES,
         (libraries.import_plant_list, libraries.export_plant_list, libraries._require_list),
         _plant_list_file_map),
    ]


P3_IDS = ["apply_species", "apply_species_panel", "satellite", "guild_template", "plant_list_file"]


@pytest.mark.parametrize("index", range(len(P3_IDS)), ids=P3_IDS)
def test_package_3_declarations_are_complete_and_mapped(index: int, qtbot: Any) -> None:
    name, declared, functions, build = _p3_cases()[index]
    assert literal_codes(*functions) - declared == set(), f"{name}: raised but not declared"
    messages = build()
    assert declared - set(messages) == set(), f"{name}: no GUI text"
    assert all(isinstance(text, str) and text for text in messages.values())


def test_the_3d_panes_save_photo_and_cancel_have_a_text_for_every_code(qtbot: Any) -> None:
    """#835 review: Save Photo and the recording notice's Cancel map every code their
    operation can raise (the blocker codes come from ``BLOCKERS`` through ``_blocked``)."""
    from open_garden_planner.ui.operations import view3d
    from open_garden_planner.ui.view3d.workspace_capture import (
        BLOCKERS,
        WorkspaceCaptureCoordinator,
    )
    from open_garden_planner.ui.view3d.workspace_recording import RecordingNotice

    photo = literal_codes(view3d.save_3d_photo, view3d._file_path, view3d._workspace,
                          view3d._not_recording) | set(BLOCKERS)
    assert photo - view3d.SAVE_PHOTO_CODES == set(), "save_3d_photo: raised but not declared"
    messages = WorkspaceCaptureCoordinator.photo_refusal_messages("x.png")
    assert view3d.SAVE_PHOTO_CODES - set(messages) == set()
    cancel = literal_codes(view3d.cancel_3d_recording, view3d._workspace)
    assert cancel - view3d.CANCEL_RECORDING_CODES == set(), "cancel: raised but not declared"
    assert view3d.CANCEL_RECORDING_CODES - set(RecordingNotice.refusal_messages()) == set()


def test_the_tour_dialog_has_a_text_for_every_tour_code(qtbot: Any) -> None:
    """#826: the Camera Tour dialog's save, rename and delete run the tour operations and
    show each refusal code in the user's language."""
    from open_garden_planner.ui.operations import view3d
    from open_garden_planner.ui.view3d.tour_dialog import TourDialog

    raised = literal_codes(view3d.save_camera_tour, view3d.rename_camera_tour,
                           view3d.delete_camera_tour, view3d._tour_named)
    assert raised - view3d.TOUR_CODES == set(), "a tour operation raises an undeclared code"
    messages = TourDialog.tour_refusal_messages(cast(Any, _Translator()), "Tour")
    assert view3d.TOUR_CODES - set(messages) == set()
    assert all(isinstance(text, str) and text for text in messages.values())


def test_the_tour_dialog_refusal_maps_every_record_code(qtbot: Any) -> None:
    """#1158: record_3d_tour refusal codes reachable from TourDialog map to distinct messages."""
    from open_garden_planner.ui.view3d.tour_dialog import TourDialog

    fallback = TourDialog._refusal(cast(Any, _Translator()), "__unknown__")
    for code in (
        "not_open",
        "recording",
        "unavailable",
        "memory",
        "bad_path",
        "not_writable",
        "video_failed",
        "fullscreen_preview",
    ):
        text = TourDialog._refusal(cast(Any, _Translator()), code)
        assert isinstance(text, str) and text and text != fallback, code


def test_the_reference_point_tool_has_a_text_for_every_code(qtbot: Any) -> None:
    """#826: placing and editing a reference point run the two operations; every code they
    raise is declared, and each maps to a text (the three the GUI meets to their own)."""
    from open_garden_planner.ui import reference_points
    from open_garden_planner.ui.operations import curve_edits

    raised = literal_codes(
        curve_edits.create_reference_point, curve_edits.edit_reference_point,
        curve_edits._point_name, curve_edits._point_parent, curve_edits._point_look,
        resolve.resolve_item,
    )
    assert raised - curve_edits.REFERENCE_POINT_CODES == set()
    texts = {code: reference_points.refusal_text(code) for code in curve_edits.REFERENCE_POINT_CODES}
    assert all(isinstance(text, str) and text for text in texts.values())
    generic = reference_points.refusal_text("brand_new")
    for code in ("no_layer", "locked_layer", "constrained_attachment", "group_member",
                 "outside_plan"):
        assert texts[code] != generic, code
    # only the beyond-plan case says "too far outside the plan" (#826 review)
    assert texts["outside_plan"] != texts["invalid_value"]


def test_the_lab_soil_save_has_a_text_for_every_code(qtbot: Any) -> None:
    """#1169: the Soil Test dialog's laboratory Save runs record_lab_soil_test; every
    code its body (and the builder behind it) can raise is declared and has a text."""
    from open_garden_planner.app.application import GardenPlannerApp
    from open_garden_planner.services.agent import domain
    from open_garden_planner.ui.operations import garden, records

    raised = literal_codes(
        garden.record_lab_soil_test,
        garden.edit_lab_soil_test,
        garden._replace_with_kit_record,
        garden.resolve_soil_bed,
        records.no_soil_record,
    ) | set(domain.LAB_SOIL_READING_CODES)
    assert raised - garden.LAB_SOIL_CODES == set(), "a lab-soil operation raises an undeclared code"
    messages = GardenPlannerApp.lab_soil_refusal_messages()
    assert garden.LAB_SOIL_CODES - set(messages) == set()
    assert all(isinstance(text, str) and text for text in messages.values())


def test_the_plant_grid_tool_has_a_text_for_every_code(qtbot: Any) -> None:
    """#826: the Plant Grid tool commits through ``create_plant_grid`` (its checks run in
    ``prepare_plant_grid`` before the group question); every code has a text."""
    from open_garden_planner.ui.canvas.plant_grid_tool import PlantGridTool
    from open_garden_planner.ui.operations import garden

    raised = literal_codes(garden.create_plant_grid, garden.prepare_plant_grid,
                           garden._grid_species)
    dynamic = {"invalid_size", "invalid_value", "invalid_diameter"}   # via _grid_number
    assert (raised | dynamic) - garden.PLANT_GRID_CODES == set()
    messages = PlantGridTool.refusal_messages()
    assert garden.PLANT_GRID_CODES - set(messages) == set()
    assert all(isinstance(text, str) and text for text in messages.values())


class _Translator:
    """Stands in for the dialog: ``tour_refusal_messages`` only needs ``tr``."""

    def tr(self, text: str) -> str:
        return text


def test_the_file_menus_codes_have_a_text(qtbot: Any) -> None:
    from open_garden_planner.ui.operations import files

    messages = files.refusal_messages()
    assert files.GUI_CODES - set(messages) == set()
    assert NO_CODE in messages


def test_the_layers_panel_has_a_text_for_every_code(qtbot: Any) -> None:
    """#826 group B: the Layers panel's add, rename, delete, visibility, lock and opacity
    run the layer operations; every code they raise is declared and has a text."""
    from open_garden_planner.app.application import GardenPlannerApp
    from open_garden_planner.ui.operations import layers

    raised = literal_codes(
        layers.create_layer, layers.rename_layer, layers.delete_layer,
        layers.set_layer_property, resolve.resolve_layer, resolve.require_layer_name,
    )
    assert raised - layers.LAYER_PANEL_CODES == set(), "a layer operation raises an undeclared code"
    messages = GardenPlannerApp.layer_refusal_messages()
    assert layers.LAYER_PANEL_CODES - set(messages) == set()
    assert all(isinstance(text, str) and text for text in messages.values())


def test_the_vertex_menus_have_a_text_for_every_code(qtbot: Any) -> None:
    """#826 group B, #1257: the vertex handles' Insert, Delete, Add Vertex Here, midpoint
    click and vertex drag release run ``add_vertex`` / ``delete_vertex`` / ``set_vertex``;
    every code those bodies raise is declared in ``geometry.VERTEX_MENU_CODES`` and has
    its own text."""
    from open_garden_planner.core.agent import edits
    from open_garden_planner.ui.canvas.items.vertex_handles import vertex_menu_refusal_messages
    from open_garden_planner.ui.operations import constrained, geometry

    raised = literal_codes(
        geometry.add_vertex, geometry.delete_vertex, geometry.set_vertex,
        geometry.resolve_vertex_item, geometry.validate_vertex_point,
        geometry.require_feasible_vertex, geometry.execute_vertex_command,
        geometry.plan_vertex_edit, geometry.require_constrained_edit,
        constrained.require_not_fixed, constrained.require_outside_groups,
        constrained.plan_constrained, resolve.resolve_item, resolve.require_unique_items,
        edits.validate_vertex_index,
    )
    assert raised - geometry.VERTEX_MENU_CODES == set(), "raised but not declared"
    messages = vertex_menu_refusal_messages()
    assert geometry.VERTEX_MENU_CODES - set(messages) == set()
    assert all(isinstance(text, str) and text for text in messages.values())


def test_the_curve_handles_have_a_text_for_every_code(qtbot: Any) -> None:
    """#1257: the curve control handles' drag release runs ``set_curve_geometry``;
    every code its body (and the builders it calls) can raise is declared in
    ``geometry.CURVE_GEOMETRY_CODES`` and has its own text."""
    from open_garden_planner.ui.canvas.items.vertex_handles import curve_handle_refusal_messages
    from open_garden_planner.ui.operations import curve_edits, geometry

    raised = literal_codes(
        geometry.set_curve_geometry, curve_edits.curve_kind, curve_edits.build_curve_state,
        curve_edits._bezier_points, curve_edits.solve_arc, curve_edits.set_curve_geometry,
        curve_edits._point, resolve.resolve_item, resolve.require_unique_items,
        resolve.require_unconstrained, resolve.ensure_item_editable,
    )
    assert raised - geometry.CURVE_GEOMETRY_CODES == set(), "raised but not declared"
    messages = curve_handle_refusal_messages()
    assert geometry.CURVE_GEOMETRY_CODES - set(messages) == set()
    assert all(isinstance(text, str) and text for text in messages.values())


def test_find_replace_apply_layer_has_a_text_for_every_code(qtbot: Any) -> None:
    """#826 group B: Find & Replace's Apply runs ``set_objects_layer``; every code it can
    raise is declared and the panel has a text for it."""
    from open_garden_planner.ui.operations import layers
    from open_garden_planner.ui.panels.find_replace_panel import FindReplacePanel

    raised = literal_codes(
        layers.set_objects_layer, layers._require_unlocked_target, resolve.resolve_ids,
        resolve.resolve_item, resolve.resolve_layer, resolve.require_unique_items,
    )
    assert raised - layers.SET_OBJECTS_LAYER_CODES == set(), "raised but not declared"
    messages = FindReplacePanel.layer_refusal_messages(cast(Any, _Translator()))
    assert layers.SET_OBJECTS_LAYER_CODES - set(messages) == set()
    assert all(isinstance(text, str) and text for text in messages.values())


def test_the_tasks_tab_has_a_text_for_every_manual_task_code(qtbot: Any) -> None:
    """#826 group B: the Tasks tab's add, edit and delete run the manual-task operations."""
    from open_garden_planner.ui.operations import garden
    from open_garden_planner.ui.views.tasks_view import TasksView

    raised = literal_codes(
        garden.manual_task, garden.delete_manual_task, garden.refuse_generated_task,
        garden.resolve_soil_bed,
    )
    assert raised - garden.MANUAL_TASK_CODES == set(), "raised but not declared"
    messages = TasksView.manual_task_refusal_messages(cast(Any, _Translator()))
    assert garden.MANUAL_TASK_CODES - set(messages) == set()
    assert all(isinstance(text, str) and text for text in messages.values())


# The convention, enforced. A GUI module (``app/``, ``ui/`` outside
# ``ui/operations/``) never shows a refusal's agent text:
#
# * inside ``except OperationRefused as x``, ``x`` is read only as ``x.code`` or passed to
#   ``message_for``, a logger or one of the named mapping helpers below (whose own bodies
#   are held to the same rule for their first parameter). ``x.__cause__`` (the plan
#   error or item reason an operation chains, which carries its own translated text) is
#   used only as an ``isinstance`` / ``is None`` / ``is not None`` operand or as the
#   argument of a named cause helper, directly or through ``alias = x.__cause__``; never
#   ``str()``-ed, formatted, indexed or shown as it is;
# * a ``try`` that calls an operation (a name imported from ``ui.operations``) and has a
#   broad handler (``ValueError``/``Exception``) that shows the exception has an
#   ``except OperationRefused`` BEFORE it, so a refusal never reaches ``str(e)``.
_ALLOWED_ATTRS = {"code"}
_LOGGER_CALLS = {"warning", "info", "debug", "error", "exception"}
#: Helpers that map a refusal's code to text; their bodies are scanned too.
REFUSAL_HELPERS = {
    "_file_refusal_text", "_report_constraint_refusal", "_boolean_refusal_text",
    "_notify_trim_refused", "show_library_save_error", "handle_library_refusal",
}
#: Helpers that turn a refusal's chained cause (``refused.__cause__``) into its own
#: translated text. They take the cause, not the refusal.
CAUSE_HELPERS = {"_plan_error_message", "_image_error_text", "_library_write_error_detail"}
_BROAD = {"ValueError", "Exception", "BaseException"}
#: ``ui.operations`` modules whose names are helpers, not operations.
_NOT_OPERATIONS = {"binding", "context", "resolve"}


def _gui_modules() -> list[Any]:
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "src" / "open_garden_planner"
    paths = [
        *sorted((root / "app").glob("*.py")),
        *sorted((root / "ui").rglob("*.py")),
        *sorted((root / "core" / "tools").glob("*.py")),
    ]
    return [p for p in paths if (root / "ui" / "operations") not in p.parents]


#: Callee names that run an operation without naming it: the registry's
#: ``OPERATIONS[name].fn``, ``view.run_operation("...")`` and an operation passed in as a
#: parameter (``_run_plan_setup(operation, ...)``, ``body(context, ...)``).
_INDIRECT_CALLS = {"run_operation", "operation", "body"}


def _parents(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    parents: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    return parents


def _called_name(call: ast.Call) -> str:
    func = call.func
    return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")


def _is_none(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _cause_use_ok(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> bool:
    """Whether ``node`` (``x.__cause__`` or an alias of it) is used only as the guard
    allows: an ``isinstance`` subject, a ``None`` identity test operand, or the argument of
    a named cause helper."""
    parent = parents.get(node)
    if isinstance(parent, ast.Call) and node in parent.args:
        called = _called_name(parent)
        if called == "isinstance" and parent.args[0] is node:
            return True
        return called in CAUSE_HELPERS
    if isinstance(parent, ast.Compare) and all(
        isinstance(op, (ast.Is, ast.IsNot)) for op in parent.ops
    ):
        operands = [parent.left, *parent.comparators]
        return all(operand is node or _is_none(operand) for operand in operands)
    return False


def _helper_use_ok(
    node: ast.Name, parents: dict[ast.AST, ast.AST], *, returns_refusal: bool
) -> bool:
    """What a mapping helper may do with its refusal beyond the handler rules: hand it back
    (``return refused``) when its return annotation names ``OperationRefused``, so the
    caller reports it; and unpack its structured ``details`` into a translated template
    (``self.tr("... {count} ...").format(**refused.details)``)."""
    parent = parents.get(node)
    if isinstance(parent, ast.Return):
        return returns_refusal
    if isinstance(parent, ast.Attribute) and parent.attr == "details":
        unpack = parents.get(parent)
        call = parents.get(unpack) if unpack is not None else None
        if not (
            isinstance(unpack, ast.keyword) and unpack.arg is None
            and isinstance(call, ast.Call) and _called_name(call) == "format"
        ):
            return False
        template = call.func.value if isinstance(call.func, ast.Attribute) else None
        return isinstance(template, ast.Call) and _called_name(template) in {"tr", "translate"}
    return False


def _bad_uses(
    name: str,
    body: list[ast.stmt],
    parents: dict[ast.AST, ast.AST],
    *,
    helper: bool = False,
    returns_refusal: bool = False,
) -> list[int]:
    """Lines where ``name`` is used other than the allowed ways (``helper``: ``name`` is the
    first parameter of a mapping helper, which may also unpack its details into a translated
    template, and hand the refusal back when ``returns_refusal``)."""
    bad: list[int] = []
    aliases: set[str] = set()
    for statement in body:
        for node in ast.walk(statement):
            if not (isinstance(node, ast.Name) and node.id == name):
                continue
            parent = parents.get(node)
            if isinstance(parent, ast.Attribute) and parent.attr in _ALLOWED_ATTRS:
                continue
            if helper and _helper_use_ok(node, parents, returns_refusal=returns_refusal):
                continue
            if isinstance(parent, ast.Attribute) and parent.attr == "__cause__":
                holder = parents.get(parent)
                if isinstance(holder, ast.Assign) and holder.value is parent and all(
                    isinstance(t, ast.Name) for t in holder.targets
                ):
                    aliases.update(t.id for t in holder.targets if isinstance(t, ast.Name))
                    continue
                if _cause_use_ok(parent, parents):
                    continue
            if isinstance(parent, ast.Call) and node in parent.args:
                called = _called_name(parent)
                if called == "message_for" or called in _LOGGER_CALLS or called in REFUSAL_HELPERS:
                    continue
                # ``getattr(x, "code", "")`` reads the code, as ``x.code`` does.
                if called == "getattr" and len(parent.args) > 1 and isinstance(
                    parent.args[1], ast.Constant
                ) and parent.args[1].value in _ALLOWED_ATTRS:
                    continue
            bad.append(node.lineno)
    for statement in body:
        for node in ast.walk(statement):
            if (
                isinstance(node, ast.Name) and node.id in aliases
                and isinstance(node.ctx, ast.Load) and not _cause_use_ok(node, parents)
            ):
                bad.append(node.lineno)
    return bad


def _caught(handler: ast.ExceptHandler) -> set[str]:
    if handler.type is None:
        return {"BaseException"}
    nodes = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return {getattr(n, "id", None) or getattr(n, "attr", "") for n in nodes}


def _operation_names(tree: ast.AST) -> set[str]:
    """Names bound by ``from open_garden_planner.ui.operations[...] import ...``: the
    operation functions and the operation modules (``library_operations``)."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom) or not node.module:
            continue
        module = node.module
        if module == "open_garden_planner.ui.operations":
            names.update(
                a.asname or a.name for a in node.names if a.name not in _NOT_OPERATIONS
            )
        elif module.startswith("open_garden_planner.ui.operations."):
            if module.rsplit(".", 1)[1] in _NOT_OPERATIONS:
                continue
            names.update(a.asname or a.name for a in node.names)
    return names


def _calls_an_operation(body: list[ast.stmt], operations: set[str]) -> bool:
    """Whether ``body`` calls an operation outside an inner ``try`` that handles its
    refusal itself."""
    stack: list[ast.AST] = list(body)
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Try) and any(
            "OperationRefused" in _caught(h) for h in node.handlers
        ):
            stack.extend(node.handlers)
            stack.extend(node.orelse)
            stack.extend(node.finalbody)
            continue
        stack.extend(ast.iter_child_nodes(node))
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and (func.id in operations or func.id in _INDIRECT_CALLS):
            return True
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) \
                and func.value.id in operations:
            return True
        if isinstance(func, ast.Attribute) and func.attr in _INDIRECT_CALLS:
            return True
        if isinstance(func, ast.Attribute) and func.attr == "fn" \
                and isinstance(func.value, ast.Subscript) \
                and getattr(func.value.value, "id", "") == "OPERATIONS":
            return True
    return False


def _returns_a_refusal(annotation: ast.expr | None) -> bool:
    """Whether a return annotation is exactly ``OperationRefused``, ``OperationRefused | None``
    (either order) or ``Optional[OperationRefused]``. Parsed, not matched as text:
    ``list[OperationRefused]`` and ``NotOperationRefused`` are not it."""
    if annotation is None:
        return False
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        try:  # a quoted annotation
            annotation = ast.parse(annotation.value, mode="eval").body
        except SyntaxError:
            return False

    def refusal(node: ast.expr) -> bool:
        return (isinstance(node, ast.Name) and node.id == "OperationRefused") or (
            isinstance(node, ast.Attribute) and node.attr == "OperationRefused"
        )

    def none(node: ast.expr) -> bool:
        return isinstance(node, ast.Constant) and node.value is None

    if refusal(annotation):
        return True
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        left, right = annotation.left, annotation.right
        return (refusal(left) and none(right)) or (none(left) and refusal(right))
    if isinstance(annotation, ast.Subscript):
        name = annotation.value
        called = name.id if isinstance(name, ast.Name) else getattr(name, "attr", "")
        return called == "Optional" and refusal(annotation.slice)
    return False


def _touches_a_refusal(helper: ast.FunctionDef) -> list[int]:
    """Lines where a cause helper (it is given ``refused.__cause__``) names a refusal: the
    ``OperationRefused`` type anywhere, including its parameter annotations, or
    ``message_for``. It may read and stringify the cause it was given, nothing else."""
    return [
        node.lineno
        for node in ast.walk(helper)
        if (isinstance(node, ast.Name) and node.id in {"OperationRefused", "message_for"})
        or (isinstance(node, ast.Attribute) and node.attr in {"OperationRefused", "message_for"})
        or (isinstance(node, ast.Constant) and isinstance(node.value, str)
            and "OperationRefused" in node.value)
    ]


def _leaks(source: str) -> list[int]:
    tree = ast.parse(source)
    parents = _parents(tree)
    operations = _operation_names(tree)
    bad: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name in REFUSAL_HELPERS:
            params = [a.arg for a in node.args.args if a.arg not in ("self", "cls")]
            if params:
                returns = _returns_a_refusal(node.returns)
                bad.extend(_bad_uses(
                    params[0], node.body, parents, helper=True, returns_refusal=returns
                ))
        if isinstance(node, ast.FunctionDef) and node.name in CAUSE_HELPERS:
            bad.extend(_touches_a_refusal(node))
        if not isinstance(node, ast.Try):
            continue
        seen_refusal = False
        calls_operation = _calls_an_operation(node.body, operations)
        for handler in node.handlers:
            caught = _caught(handler)
            if "OperationRefused" in caught:
                seen_refusal = True
                if handler.name:
                    bad.extend(_bad_uses(handler.name, handler.body, parents))
            elif caught & _BROAD and handler.name and calls_operation and not seen_refusal:
                bad.extend(_bad_uses(handler.name, handler.body, parents))
    return sorted(set(bad))


@pytest.mark.guard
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
    broad = (
        "from open_garden_planner.ui.operations.files import import_dxf\n"
        "try:\n    import_dxf(ctx)\nexcept ValueError as error:\n    box.show(str(error))\n"
    )
    broad_after = (
        "from open_garden_planner.ui.operations.files import import_dxf\n"
        "try:\n    import_dxf(ctx)\nexcept OperationRefused as refused:\n"
        "    box.show(message_for(m, refused))\nexcept Exception as error:\n"
        "    box.show(str(error))\n"
    )
    helper = (
        "def _file_refusal_text(refused):\n    return str(refused)\n"
    )
    nested = (
        "from open_garden_planner.ui.operations import guilds\n"
        "try:\n    try:\n        guilds.save(ctx)\n    except OperationRefused as refused:\n"
        "        box.show(message_for(m, refused))\nexcept Exception as error:\n"
        "    box.show(str(error))\n"
    )
    module = (
        "from open_garden_planner.ui.operations import libraries as library_operations\n"
        "try:\n    library_operations.export_plant_list(ctx)\n"
        "except Exception as e:\n    box.show(str(e))\n"
    )
    assert _leaks(leak) == [4]
    assert _leaks(fine) == []
    assert _leaks(broad) == [5]
    assert _leaks(broad_after) == []
    assert _leaks(helper) == [2]
    assert _leaks(module) == [5]
    assert _leaks(nested) == []
    registry = "try:\n    OPERATIONS[name].fn(ctx)\nexcept ValueError as e:\n    show(str(e))\n"
    by_view = "try:\n    view.run_operation('x')\nexcept Exception as e:\n    show(f'{e}')\n"
    passed = (
        "def run(operation):\n    try:\n        operation(ctx)\n"
        "    except ValueError as e:\n        show(str(e))\n"
    )
    assert _leaks(registry) == [4]
    assert _leaks(by_view) == [4]
    assert _leaks(passed) == [5]


def _handler(body: str) -> str:
    return (
        "try:\n    run()\nexcept OperationRefused as refused:\n"
        + "".join(f"    {line}\n" for line in body.splitlines())
    )


@pytest.mark.parametrize(
    "body",
    [
        "box.show(str(refused.__cause__))",
        "box.show(f'{refused.__cause__}')",
        "box.show(refused.__cause__)",
        "cause = refused.__cause__\nbox.show(str(cause))",
        "cause = refused.__cause__\nbox.show(cause)",
        "cause = refused.__cause__\nbox.show(cause.args[0])",
        "box.show(getattr(refused, '__cause__', None))",
        "box.show(refused.__cause__.args[0])",
        "box.show(unknown_helper(refused.__cause__))",
        "if refused.__cause__ == other:\n    pass",
        "if refused.__cause__ is other:\n    pass",
        "again = refused.__cause__\nsecond = again\nbox.show(str(second))",
    ],
)
def test_the_guard_catches_a_leaked_cause(body: str) -> None:
    assert _leaks(_handler(body)), body


@pytest.mark.parametrize(
    "body",
    [
        "if refused.__cause__ is not None:\n    pass",
        "if refused.__cause__ is None:\n    pass",
        "ok = isinstance(refused.__cause__, Exception)",
        "box.show(self._plan_error_message(refused.__cause__))",
        "cause = refused.__cause__\n"
        "box.show(self._plan_error_message(cause) if cause is not None and "
        "isinstance(cause, Exception) else 'x')",
        "cause = refused.__cause__\nbox.show(self._plan_error_message(cause) if isinstance(cause, Exception) else None)",
    ],
)
def test_the_guard_allows_the_named_uses_of_a_cause(body: str) -> None:
    assert _leaks(_handler(body)) == [], body


@pytest.mark.parametrize(
    "helper_body",
    [
        "return str(refused)",
        "return f'{refused}'",
        "return refused.args[0]",
        "return refused.args",
        "return '%s' % refused",
        "return '{}'.format(refused)",
        "return repr(refused)",
        "return refused.__cause__",
        "return str(refused.__cause__)",
        "return refused.message",
        "return '{x}'.format(**refused.details, y=refused)",
        "return str(refused.details)",
        "return refused",  # only a helper annotated ``-> OperationRefused`` may hand it back
        "return '{reason}'.format(**refused.details)",
        "return reason_text.format(**refused.details)",
        "return self.describe('{count}').format(**refused.details)",
    ],
)
def test_the_guard_catches_a_leak_in_a_helper_body(helper_body: str) -> None:
    source = f"def _file_refusal_text(self, refused):\n    {helper_body}\n"
    assert _leaks(source), helper_body


@pytest.mark.parametrize(
    "helper_body",
    [
        "return message_for(MESSAGES, refused)",
        "return MESSAGES.get(refused.code, '')",
        "return self.tr('{count} of {limit}').format(**refused.details)",
        "return self._boolean_refusal_text(refused, 'x')",
    ],
)
def test_the_guard_allows_what_a_mapping_helper_does(helper_body: str) -> None:
    source = f"def _file_refusal_text(self, refused):\n    {helper_body}\n"
    assert _leaks(source) == [], helper_body


def test_a_helper_annotated_as_returning_a_refusal_may_hand_it_back() -> None:
    handed = (
        "def _report_constraint_refusal(self, refused: OperationRefused) -> "
        "OperationRefused | None:\n    if refused.code == 'a':\n        return None\n"
        "    return refused\n"
    )
    assert _leaks(handed) == []
    unannotated = handed.replace(" -> OperationRefused | None", "").replace(
        "_report_constraint_refusal", "_file_refusal_text")
    assert _leaks(unannotated) == [4]
    other_helper = handed.replace("_report_constraint_refusal", "_file_refusal_text").replace(
        "OperationRefused | None", "str")
    assert _leaks(other_helper) == [4]


@pytest.mark.parametrize(
    "helper",
    [
        "def _plan_error_message(self, error: OperationRefused) -> str:\n    return str(error)\n",
        "def _plan_error_message(self, error):\n"
        "    return message_for(MESSAGES, error)\n",
        "def _plan_error_message(self, error):\n"
        "    return str(error) if isinstance(error, OperationRefused) else ''\n",
    ],
)
def test_a_cause_helper_may_not_touch_a_refusal(helper: str) -> None:
    assert _leaks(helper), helper


def test_a_cause_helper_may_stringify_the_cause_it_was_given() -> None:
    helper = (
        "def _plan_error_message(self, error: Exception) -> str:\n"
        "    if not isinstance(error, PlanValidationError):\n        return str(error)\n"
        "    return MESSAGES[error.category].format(field=error.field)\n"
    )
    assert _leaks(helper) == []


@pytest.mark.parametrize(
    "annotation, hands_back",
    [
        ("OperationRefused", True),
        ("OperationRefused | None", True),
        ("None | OperationRefused", True),
        ("Optional[OperationRefused]", True),
        ("typing.Optional[OperationRefused]", True),
        ("'OperationRefused | None'", True),
        ("core.operations.OperationRefused", True),
        ("list[OperationRefused]", False),
        ("NotOperationRefused", False),
        ("OperationRefusedLike | None", False),
        ("OperationRefused | str", False),
        ("dict[str, OperationRefused]", False),
        ("str", False),
    ],
)
def test_only_a_parsed_refusal_annotation_lets_a_helper_hand_the_refusal_back(
    annotation: str, hands_back: bool
) -> None:
    source = (
        f"def _file_refusal_text(self, refused) -> {annotation}:\n    return refused\n"
    )
    assert (_leaks(source) == []) is hands_back, annotation


def test_an_image_cause_helper_may_stringify_its_cause_only() -> None:
    fine = "def _image_error_text(error: Exception) -> str:\n    return str(error)\n"
    assert _leaks(fine) == []
    bad = "def _image_error_text(error, refused: OperationRefused):\n    return str(error)\n"
    assert _leaks(bad)


def test_the_arrow_key_nudge_has_a_text_for_every_move_code(qtbot: Any) -> None:
    """#826 group B: the nudge of a top-level selection runs ``move_objects``; every code
    it (and the helpers it calls) can raise is declared and has a status text."""
    from open_garden_planner.ui.canvas.canvas_view import CanvasView
    from open_garden_planner.ui.operations import constrained, selection

    raised = literal_codes(
        selection.move_objects, resolve.resolve_ids, resolve.resolve_item,
        constrained.require_not_fixed, constrained.require_outside_groups,
        constrained.plan_constrained, constrained.require_solvable,
    )
    assert raised - selection.MOVE_OBJECTS_CODES == set(), "move_objects: raised but not declared"
    messages = CanvasView.nudge_refusal_messages()
    assert selection.MOVE_OBJECTS_CODES - set(messages) == set()
    assert all(isinstance(text, str) and text for text in messages.values())


def test_set_object_position_has_a_declared_code_for_every_refusal(qtbot: Any) -> None:
    """#1255: the panel's Position fields run ``set_object_position``; its codes are
    declared and every code the panel can show has a translated text."""
    from open_garden_planner.ui.canvas.canvas_view import CanvasView
    from open_garden_planner.ui.operations import constrained, objects, resolve

    raised = literal_codes(
        objects.set_object_position, resolve.resolve_item, resolve.require_unique_items,
        objects.move_item_deltas, objects.preflight_object_move, objects.apply_object_move,
        objects.reconcile_bed_membership_command,
        constrained.plan_constrained, constrained.require_solvable,
        constrained.require_not_fixed, constrained.require_outside_groups,
        objects.require_carried_children_unlocked,
    )
    assert raised - objects.SET_OBJECT_POSITION_CODES == set(), (
        "set_object_position: raised but not declared"
    )
    # The panel shows the shared move_objects text for every move refusal it can reach;
    # bad_frame/invalid_position are never sent by the panel, unchanged is silent.
    panel_reachable = objects.SET_OBJECT_POSITION_CODES - {
        "bad_frame", "invalid_position", "unchanged",
    }
    messages = CanvasView.nudge_refusal_messages()
    assert panel_reachable - set(messages) == set()
    assert all(isinstance(text, str) and text for text in messages.values())


def test_the_locked_carrier_delete_and_paste_handlers_have_texts(qtbot: Any) -> None:
    """#1174: the mouse drag, the Delete key and Ctrl+V show their own translated text."""
    from open_garden_planner.ui.canvas.canvas_view import CanvasView
    from open_garden_planner.ui.operations import editing, objects

    carried = literal_codes(objects.require_carried_children_unlocked)
    deleted = literal_codes(objects.require_deleted_children_unlocked)
    pasted = literal_codes(
        editing._require_recorded_layers_unlocked, editing.restore_layer_id
    )
    assert carried == {"carries_locked"}
    assert deleted == {"contains_locked"}
    assert pasted == {"layer_locked"}
    assert carried <= set(CanvasView.nudge_refusal_messages())
    assert deleted <= set(CanvasView.delete_refusal_messages())
    assert pasted <= set(CanvasView.paste_refusal_messages())
    assert all(
        text
        for messages in (
            CanvasView.nudge_refusal_messages(),
            CanvasView.delete_refusal_messages(),
            CanvasView.paste_refusal_messages(),
        )
        for text in messages.values()
    )


def test_attach_photo_has_a_text_for_every_photo_code(qtbot: Any) -> None:
    """#826 group B: the pest, harvest and journal dialogs' Attach Photo run the record
    operations' own photo half; every code it can raise has a text."""
    from open_garden_planner.core.tools.refusal_messages import photo_messages
    from open_garden_planner.ui.operations import records

    raised = literal_codes(records.attach_photo, records.check_photo_source,
                           records.store_photo_for)
    assert raised - records.PHOTO_CODES == set(), "attach_photo: raised but not declared"
    messages = photo_messages()
    assert records.PHOTO_CODES - set(messages) == set()
    assert all(isinstance(text, str) and text for text in messages.values())
