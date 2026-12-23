"""Audit A4: executable import contracts, including compatibility identities."""

import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from scripts.check_import_boundaries import (
    QT_CORE_ONLY,
    QT_FREE_PACKAGES,
    check_function_budget,
    check_qt_core_only,
    check_qt_free_packages,
    check_repo,
    check_source,
    function_level_counts,
    write_function_baseline,
)

SRC = Path(__file__).resolve().parents[2] / "src" / "open_garden_planner"

pytestmark = pytest.mark.guard


@pytest.mark.parametrize(
    "module",
    [
        "open_garden_planner.core.object_types",
        "open_garden_planner.core.tools.base_tool",
        "open_garden_planner.models.parametric_eval",
    ],
)
def test_leaf_import_does_not_load_ui(module):
    code = (
        f"import {module}; import sys, json; "
        "print(json.dumps([k for k in sys.modules if k.startswith('open_garden_planner.ui')]))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "PYTHONPATH": "src"},
    )
    assert json.loads(result.stdout) == []


@pytest.mark.parametrize(
    "old,new",
    [
        ("app.settings", "config.settings"),
        ("app.paths", "config.paths"),
        ("core.parametric_eval", "models.parametric_eval"),
    ],
)
def test_compatibility_module_has_one_identity(old, new):
    assert importlib.import_module("open_garden_planner." + old) is importlib.import_module(
        "open_garden_planner." + new
    )


@pytest.mark.parametrize(
    "source,relative,forbidden",
    [
        ("from open_garden_planner.ui import theme", "core/x.py", True),
        ("import open_garden_planner.app.application as a", "services/x.py", True),
        ("from ..ui import theme", "core/x.py", True),
        ("from open_garden_planner import ui", "models/x.py", True),
        ("if enabled:\n from open_garden_planner.ui import theme", "core/x.py", True),
        ("class C:\n from open_garden_planner.ui import theme", "core/x.py", True),
        ("def f():\n from open_garden_planner.ui import theme", "core/x.py", False),
        ("if TYPE_CHECKING:\n from open_garden_planner.ui import theme", "core/x.py", False),
        ("from open_garden_planner.config.settings import get_settings", "core/x.py", False),
        ("from open_garden_planner.app.settings import get_settings", "core/x.py", False),
        ("from open_garden_planner.core import Command", "models/x.py", True),
    ],
)
def test_boundary_detector(source, relative, forbidden):
    assert bool(check_source(source, relative)) is forbidden


@pytest.mark.parametrize(
    "target", ["agent_api", "services", "core", "models", "config", "assistant"]
)
def test_assistant_may_import_allowed_layers(target: str) -> None:
    source = f"from open_garden_planner.{target} import x"
    assert check_source(source, "assistant/x.py") == []


@pytest.mark.parametrize("target", ["ui", "app"])
def test_assistant_may_not_import_ui_or_app(target: str) -> None:
    source = f"from open_garden_planner.{target} import x"
    errors = check_source(source, "assistant/x.py")
    assert errors and f"assistant -> {target}.x" in errors[0]


def test_ui_may_import_assistant() -> None:
    assert check_source("from open_garden_planner.assistant import x", "ui/x.py") == []


@pytest.mark.parametrize("layer", ["agent_api", "services", "core", "models", "config"])
def test_only_ui_and_assistant_may_import_assistant(layer: str) -> None:
    errors = check_source("from open_garden_planner.assistant import x", f"{layer}/x.py")
    assert errors and f"{layer} -> assistant.x" in errors[0]


def test_qt_free_package_detector_catches_every_import_form(tmp_path: Path) -> None:
    pkg = tmp_path / "assistant"
    pkg.mkdir()
    (pkg / "eager.py").write_text(
        "import PyQt6.QtCore\n"
        "from PyQt6.QtWidgets import QWidget\n"
        "import os\n",
        encoding="utf-8",
    )
    (pkg / "guarded.py").write_text(
        "from typing import TYPE_CHECKING\n"
        "if TYPE_CHECKING:\n"
        "    from PyQt6.QtCore import Qt\n"
        "def f():\n"
        "    from PyQt6.QtCore import QObject\n"
        "from open_garden_planner.core import x\n",
        encoding="utf-8",
    )
    assert check_qt_free_packages(tmp_path) == [
        "assistant/eager.py:1: assistant is Qt-free, must not import PyQt6.QtCore",
        "assistant/eager.py:2: assistant is Qt-free, must not import PyQt6.QtWidgets",
        "assistant/guarded.py:3: assistant is Qt-free, must not import PyQt6.QtCore",
        "assistant/guarded.py:5: assistant is Qt-free, must not import PyQt6.QtCore",
    ]


def test_qt_free_package_detector_ignores_non_qt_imports(tmp_path: Path) -> None:
    pkg = tmp_path / "assistant"
    pkg.mkdir()
    (pkg / "safe.py").write_text(
        "import os\n"
        "from open_garden_planner.core import x\n"
        "from typing import TYPE_CHECKING\n"
        "if TYPE_CHECKING:\n"
        "    from open_garden_planner.models import y\n",
        encoding="utf-8",
    )
    assert check_qt_free_packages(tmp_path) == []


def test_assistant_is_registered_qt_free_and_clean() -> None:
    assert "assistant" in QT_FREE_PACKAGES
    assert check_qt_free_packages(SRC) == []


def test_qt_free_check_runs_from_check_repo(tmp_path: Path) -> None:
    pkg = tmp_path / "assistant"
    pkg.mkdir()
    (pkg / "x.py").write_text("import PyQt6.QtCore\n", encoding="utf-8")
    assert check_repo(tmp_path) == [
        "assistant/x.py:1: assistant is Qt-free, must not import PyQt6.QtCore"
    ]


@pytest.mark.guard  # reads every module the QtCore-only closure reaches (#1054)
def test_the_qt_core_only_modules_reach_no_widget_module():
    assert {"core/i18n.py", "services/task_generator.py", "services/soil_service.py"} <= set(
        QT_CORE_ONLY)
    assert check_qt_core_only(SRC) == []


def test_the_qt_core_only_rule_sees_a_widget_import_behind_another_module(tmp_path):
    """What #792 did: the locale module grew a widget class, and two services that only
    ask it for a formatter depended on QtWidgets through it. No layer edge is broken."""
    for folder in ("core", "services"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "core" / "i18n.py").write_text(
        "from PyQt6.QtCore import QLocale\nfrom PyQt6.QtWidgets import QDoubleSpinBox\n",
        encoding="utf-8")
    (tmp_path / "services" / "task_generator.py").write_text(
        "from open_garden_planner.core.i18n import format_decimal\n", encoding="utf-8")
    (tmp_path / "services" / "soil_service.py").write_text(
        "def f():\n    from PyQt6.QtWidgets import QWidget\n", encoding="utf-8")
    errors = check_qt_core_only(tmp_path)
    assert errors == [
        "core/i18n.py: QtCore-only, but reaches PyQt6.QtWidgets at core/i18n.py:2",
        "services/task_generator.py: QtCore-only, but reaches PyQt6.QtWidgets at "
        "core/i18n.py:2 <- services/task_generator.py",
    ], errors


def test_the_locale_module_loads_no_widget_module():
    """In a fresh process, not only in the source: QtCore's locale and translator, no widgets."""
    code = ("import open_garden_planner.core.i18n, sys, json; "
            "print(json.dumps(sorted(k for k in sys.modules "
            "if k in ('PyQt6.QtGui', 'PyQt6.QtWidgets'))))")
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                            check=True, env={**os.environ, "PYTHONPATH": "src"})
    assert json.loads(result.stdout) == []


@pytest.mark.parametrize("package", ["core", "core.tools"])
def test_every_compatibility_export_resolves(package, qtbot):
    module = importlib.import_module("open_garden_planner." + package)
    assert set(module.__all__) == set(module._EXPORTS)
    for name, (owner, attribute) in module._EXPORTS.items():
        assert getattr(module, name) is getattr(importlib.import_module(owner), attribute)
    assert set(module.__all__) <= set(dir(module))
    with pytest.raises(AttributeError):
        _missing = module.missing_export


def _package(root: Path) -> Path:
    package = root / "src/open_garden_planner"
    (package / "core").mkdir(parents=True)
    (package / "ui").mkdir(parents=True)
    return package


def test_a_function_level_cross_layer_import_is_counted(tmp_path: Path) -> None:
    """#1177 P2 #17: a function body's import is a layer edge too."""
    package = _package(tmp_path)
    (package / "core/x.py").write_text(
        "def go():\n    from open_garden_planner.ui import theme\n    return theme\n",
        encoding="utf-8",
    )
    assert function_level_counts(package) == {"core/x.py": 1}


def test_a_nested_function_import_is_counted_once(tmp_path: Path) -> None:
    package = _package(tmp_path)
    (package / "core/x.py").write_text(
        "def outer():\n    def inner():\n        from open_garden_planner.ui import theme\n"
        "    return inner\n",
        encoding="utf-8",
    )
    assert function_level_counts(package) == {"core/x.py": 1}


def test_a_same_layer_function_import_is_not_counted(tmp_path: Path) -> None:
    package = _package(tmp_path)
    (package / "core/x.py").write_text(
        "def go():\n    from open_garden_planner.core import commands\n",
        encoding="utf-8",
    )
    assert function_level_counts(package) == {}


def test_the_function_budget_is_shrink_only(tmp_path: Path) -> None:
    package = _package(tmp_path)
    (package / "core/x.py").write_text(
        "def go():\n    from open_garden_planner.ui import theme\n",
        encoding="utf-8",
    )
    quality = tmp_path / "quality"
    quality.mkdir()
    baseline = quality / "import-boundaries-baseline.json"
    baseline.write_text('{"total": 0}', encoding="utf-8")
    errors = check_function_budget(package, tmp_path)
    assert errors and "grew from 0 to 1" in errors[0]

    baseline.write_text('{"total": 2}', encoding="utf-8")
    errors = check_function_budget(package, tmp_path)
    assert errors and "fell from 2 to 1" in errors[0]

    total, refusals = write_function_baseline(package, tmp_path)
    assert refusals == [] and total == 1
    assert json.loads(baseline.read_text(encoding="utf-8")) == {"total": 1}
    assert check_function_budget(package, tmp_path) == []
