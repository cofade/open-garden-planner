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
