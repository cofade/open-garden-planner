"""The operations registry (#813, ADR-084): register, refuse a duplicate, look up,
and stay Qt-free (an AST scan like ``test_scene3d_contract.test_package_is_qt_free``)."""

from __future__ import annotations

import ast
import textwrap
from pathlib import Path

import pytest

import open_garden_planner
from open_garden_planner.core import operations as operations_module
from open_garden_planner.core.operations import (
    EFFECTS,
    GATES,
    READ_REASON,
    OperationError,
    OperationRefused,
    OperationRegistry,
    OperationSpec,
    UnknownOperation,
)

SRC = Path(open_garden_planner.__file__).parent


def _body(ctx: object, **params: object) -> dict[str, object]:
    return {"ctx": ctx, **params}


class TestRegistry:
    def test_a_registered_operation_is_looked_up_by_name(self) -> None:
        registry = OperationRegistry()

        @registry.operation(domain="layers", effect="plan_write", gate="write_token")
        def rename_layer(ctx: object, *, layer_id: str, name: str) -> dict[str, object]:
            return {"ctx": ctx, "layer_id": layer_id, "name": name}

        spec = registry["rename_layer"]
        assert spec.name == "rename_layer" and spec.domain == "layers"
        assert spec.effect == "plan_write" and spec.gate == "write_token"
        assert spec.undo == "one_step" and spec.reason is None
        assert spec.timeout_s == 5.0 and not spec.waits_for_sun_map and not spec.retry_codes
        assert spec.fn is rename_layer, "the decorator returns the function unchanged"
        assert spec.fn("ctx", layer_id="a", name="b") == {"ctx": "ctx", "layer_id": "a", "name": "b"}
        assert list(registry) == ["rename_layer"] and len(registry) == 1
        assert "rename_layer" in registry and "missing" not in registry

    def test_a_duplicate_name_is_refused(self) -> None:
        registry = OperationRegistry()
        registry.operation(domain="d", effect="plan_write", gate="write_token", name="x")(_body)
        with pytest.raises(OperationError, match="registered twice"):
            registry.operation(domain="other", effect="read", gate="open", name="x")(_body)
        assert registry["x"].domain == "d", "the first registration stays"

    def test_an_unknown_name_raises_a_lookup_error_that_names_it(self) -> None:
        with pytest.raises(UnknownOperation, match="'nope'"):
            OperationRegistry()["nope"]
        assert issubclass(UnknownOperation, KeyError)
        assert str(UnknownOperation("No operation is registered as 'nope'.")) == (
            "No operation is registered as 'nope'.")
        assert OperationRegistry().get("nope") is None

    def test_a_read_defaults_to_not_undoable_with_the_read_reason(self) -> None:
        registry = OperationRegistry()
        registry.operation(domain="plan", effect="read", gate="open", name="snapshot")(_body)
        assert registry["snapshot"].undo == "not_undoable"
        assert registry["snapshot"].reason == READ_REASON

    def test_the_special_waits_are_stated_on_the_spec(self) -> None:
        registry = OperationRegistry()
        registry.operation(domain="render", effect="read", gate="open", name="render_3d",
                           timeout_s=30.0, retry_codes=frozenset({"warming_up"}))(_body)
        registry.operation(domain="render", effect="read", gate="open", name="render",
                           waits_for_sun_map=True)(_body)
        assert registry["render_3d"].timeout_s == 30.0
        assert registry["render_3d"].retry_codes == {"warming_up"}
        assert registry["render"].waits_for_sun_map

    @pytest.mark.parametrize(
        ("changes", "message"),
        [
            ({"effect": "write"}, "unknown effect"),
            ({"gate": "token"}, "unknown gate"),
            ({"undo": "two_steps"}, "unknown undo"),
            ({"undo": "not_undoable"}, "must say why"),
            ({"reason": "because"}, "no not-undoable reason"),
            ({"effect": "read"}, "a read pushes no undo step"),
            ({"timeout_s": 0.0}, "timeout_s must be positive"),
            ({"name": "two words"}, "must be an identifier"),
            ({"waits_for_sun_map": True, "timeout_s": 30.0}, "neither retry_codes nor"),
            ({"waits_for_sun_map": True, "retry_codes": frozenset({"busy"})},
             "neither retry_codes nor"),
        ],
    )
    def test_a_malformed_spec_is_refused(self, changes: dict[str, object], message: str) -> None:
        fields: dict[str, object] = {"name": "x", "domain": "d", "effect": "plan_write",
                                     "gate": "write_token", "fn": _body, **changes}
        with pytest.raises(OperationError, match=message):
            OperationSpec(**fields)  # type: ignore[arg-type]

    def test_the_vocabulary_is_the_tool_registrars(self) -> None:
        """One set of words for a tool and its operation (ADR-084 addendum)."""
        from open_garden_planner.agent_api import registry

        assert registry.EFFECTS == EFFECTS
        assert registry.GATES == GATES


class TestOperationRefused:
    def test_is_a_value_error_whose_text_is_the_message(self) -> None:
        refused = OperationRefused("unchanged", "The layer order is unchanged; nothing to do.")
        assert isinstance(refused, ValueError)
        assert str(refused) == "The layer order is unchanged; nothing to do."
        assert refused.code == "unchanged" and refused.message == str(refused)
        with pytest.raises(ValueError, match="unchanged; nothing"):
            raise refused


def imports_at_any_scope(source: str, package: list[str]) -> set[str]:
    """Every module ``source`` imports, at module level AND inside functions; a relative
    import is resolved against ``package`` (the file's own package, as name parts)."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                module = ".".join(package[: len(package) - (node.level - 1)]
                                  + ([node.module] if node.module else []))
            else:
                module = node.module or ""
            names.add(module)
            names.update(f"{module}.{alias.name}" for alias in node.names)
    return names


def forbidden(names: set[str], prefixes: tuple[str, ...]) -> list[str]:
    """The names under any of ``prefixes``, sorted."""
    return sorted(name for name in names
                  if any(name == prefix or name.startswith(prefix + ".") for prefix in prefixes))


FORBIDDEN_IN_CORE = ("PyQt6", "open_garden_planner.ui", "open_garden_planner.app",
                     "open_garden_planner.agent_api")
CORE = ["open_garden_planner", "core"]


@pytest.mark.guard
def test_the_registry_is_qt_free() -> None:
    """``core/operations.py`` imports no PyQt6 and nothing from ``ui``, ``app`` or
    ``agent_api``, at any scope (the import-boundary script only sees module level)."""
    path = Path(operations_module.__file__)
    assert path == SRC / "core" / "operations.py"
    assert forbidden(imports_at_any_scope(path.read_text(encoding="utf-8"), CORE),
                     FORBIDDEN_IN_CORE) == []


@pytest.mark.guard
def test_the_scan_sees_a_function_level_import() -> None:
    """The scan is not blind: planted function-level PyQt6, relative ``agent_api`` and
    absolute ``ui`` imports are all seen."""
    planted = textwrap.dedent(
        """
        def f():
            from PyQt6.QtCore import QPointF
            from ..agent_api import edits
            import open_garden_planner.ui.canvas
            return QPointF, edits
        """
    )
    found = forbidden(imports_at_any_scope(planted, CORE), FORBIDDEN_IN_CORE)
    assert "PyQt6.QtCore" in found
    assert "open_garden_planner.agent_api.edits" in found
    assert "open_garden_planner.ui.canvas" in found
