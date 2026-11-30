"""Gate G7 (#815, ADR-084): a GUI entry point declares the operation it triggers.

Three layers, each seen failing on a planted violation:

* the scanner's counts, on small source strings (one test per counted form,
  including a lambda slot, a ``functools.partial`` slot and a connection split over
  two lines);
* the gate on a small project and on a copy of the real tree: a new undeclared site
  of every baseline key fails, a count below the baseline fails until lowered, and
  ``update_baseline`` refuses to raise a number;
* the declarations: both, neither, an empty reason, a non-literal value and an
  ``op=`` that names no operation each fail.
"""

from __future__ import annotations

import json
import textwrap
from pathlib import Path

import pytest
from scripts import agent_parity_gui_sources as g7

ROOT = Path(__file__).resolve().parents[2]

#: Every test here reads source trees (the real one or a planted copy).
pytestmark = pytest.mark.guard


# --- a small project ----------------------------------------------------------------


def make_project(root: Path, files: dict[str, str], *, baseline: dict | None = None) -> Path:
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
    (root / g7.BASELINE).write_text(json.dumps({"counts": counts}), encoding="utf-8")
    return root


def plant(root: Path, name: str, text: str) -> None:
    path = root / g7.PACKAGE / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text), encoding="utf-8")


def counts_of(tmp_path: Path, source: str, name: str = "m.py") -> dict:
    make_project(tmp_path, {name: source}, baseline={})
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
    make_project(tmp_path, {"m.py": source}, baseline={})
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


@pytest.mark.parametrize("key", sorted(PLANTED))
def test_a_new_undeclared_site_fails_the_gate(tmp_path: Path, key: str) -> None:
    root = make_project(tmp_path, {"base.py": "X = 1\n"})
    assert g7.check_g7(root) == []
    name, text = PLANTED[key]
    plant(root, name, text)
    errors = g7.check_g7(root)
    assert errors == [
        f"quality/agent-parity-baseline-g7.json: G7 {key}: 1 undeclared site(s), baseline 0; "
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
    root = make_project(tmp_path, {"view.py": handler})
    assert g7.check_g7(root) == []
    plant(root, "view.py", handler + "        if event.key() == Qt.Key.Key_F:\n            return\n")
    errors = g7.check_g7(root)
    assert len(errors) == 1
    assert errors[0].startswith(
        "view.py:6: G7 key:View.keyPressEvent tests Qt.Key.Key_F, which is not in "
        "quality/agent-parity-baseline-g7.json; declare it with "
        "declare_key('View.keyPressEvent', Qt.Key.Key_F, op=... or view_only=...)."
    )
    # Following the message turns the gate green again.
    plant(
        root,
        "view.py",
        handler + "        if event.key() == declare_key('View.keyPressEvent', Qt.Key.Key_F,"
        " view_only='Frames the selection.'):\n            return\n",
    )
    assert g7.check_g7(root) == []


def test_a_new_key_handler_fails(tmp_path: Path) -> None:
    root = make_project(tmp_path, {"base.py": "X = 1\n"})
    plant(root, "tool.py", "class T:\n    def key_press(self, e):\n        return e.key() == Qt.Key.Key_Escape\n")
    [error] = g7.check_g7(root)
    assert error.startswith("tool.py:3: G7 key:T.key_press tests Qt.Key.Key_Escape")


def test_a_count_below_the_baseline_fails_until_lowered(tmp_path: Path) -> None:
    root = make_project(
        tmp_path,
        {"m.py": "def f(self, w):\n    QAction('x', self)\n    w.clicked.connect(f)\n"},
    )
    plant(root, "m.py", "def f(self, w):\n    w.clicked.connect(f)\n")
    errors = g7.check_g7(root)
    assert errors == [
        "quality/agent-parity-baseline-g7.json: G7 qaction: 0 undeclared site(s), baseline 1; "
        f"{g7.LOWER}"
    ]
    assert g7.update_baseline(root) == []
    assert g7.check_g7(root) == []
    assert json.loads((root / g7.BASELINE).read_text(encoding="utf-8"))["counts"]["qaction"] == 0


def test_a_key_no_longer_tested_fails_until_lowered(tmp_path: Path) -> None:
    two = "class V:\n    def keyPressEvent(self, e):\n        return e.key() in (Qt.Key.Key_A, Qt.Key.Key_B)\n"
    root = make_project(tmp_path, {"v.py": two})
    plant(root, "v.py", two.replace(", Qt.Key.Key_B", ""))
    assert g7.check_g7(root) == [
        f"quality/agent-parity-baseline-g7.json: G7 key:V.keyPressEvent no longer tests "
        f"Qt.Key.Key_B; {g7.LOWER}"
    ]
    assert g7.update_baseline(root) == []
    assert g7.check_g7(root) == []


def test_update_baseline_never_raises_a_number(tmp_path: Path) -> None:
    root = make_project(tmp_path, {"m.py": "def f(self):\n    QAction('x', self)\n"})
    before = (root / g7.BASELINE).read_text(encoding="utf-8")
    plant(root, "m.py", "def f(self):\n    QAction('x', self)\n    QAction('y', self)\n")
    plant(root, "v.py", "class V:\n    def keyPressEvent(self, e):\n        return Qt.Key.Key_A\n")
    assert g7.update_baseline(root) == [
        "key:V.keyPressEvent: would add Key_A",
        "qaction: would raise 1 to 2",
    ]
    assert (root / g7.BASELINE).read_text(encoding="utf-8") == before


def test_update_baseline_keeps_the_comment(tmp_path: Path) -> None:
    root = make_project(tmp_path, {"m.py": "def f(self):\n    QAction('x', self)\n"})
    data = {"_comment": ["kept"], "counts": g7.g7_counts(root) | {"qaction": 3}}
    (root / g7.BASELINE).write_text(json.dumps(data), encoding="utf-8")
    assert g7.update_baseline(root) == []
    written = json.loads((root / g7.BASELINE).read_text(encoding="utf-8"))
    assert written["_comment"] == ["kept"]
    assert written["counts"]["qaction"] == 1


def test_an_empty_baseline_argument_is_used_not_replaced(tmp_path: Path) -> None:
    root = make_project(tmp_path, {"m.py": "def f(self):\n    QAction('x', self)\n"})
    assert g7.check_g7(root) == []
    assert any("G7 qaction: 1" in e for e in g7.check_g7(root, baseline={}))


def test_a_tree_with_no_python_file_is_blind(tmp_path: Path) -> None:
    root = make_project(tmp_path, {"x.qml": "Item {}\n"})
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
    root = make_project(tmp_path, {"m.py": f"def f(self, w, NAME, options):\n    {call}\n"})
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
    assert g7.declared_operations(make_project(tmp_path / "none", {"m.py": ""})) is None
    root = make_project(tmp_path / "some", REGISTRY)
    assert g7.declared_operations(root) == {"record_soil_test", "renamed"}


def test_an_op_that_names_no_operation_fails(tmp_path: Path) -> None:
    menu = 'def f(self):\n    bind_action("x", op="{name}", parent=self)\n'
    root = make_project(tmp_path, {**REGISTRY, "menu.py": menu.format(name="record_soil_test")})
    assert g7.check_g7(root) == []
    plant(root, "menu.py", menu.format(name="record_soil_tset"))
    assert g7.check_g7(root) == [
        "menu.py:2: bind_action(op='record_soil_tset') names no registered operation; name an "
        "operation from core/operations.py's OPERATIONS, or add the operation first"
    ]


# --- the real repository -----------------------------------------------------------


@pytest.fixture(scope="module")
def real_scan() -> g7.Scan:
    return g7.scan(ROOT)


def test_the_real_tree_passes_the_gate() -> None:
    assert g7.check_g7(ROOT) == []


def test_the_scan_is_not_blind(real_scan: g7.Scan) -> None:
    counts = g7.counts(real_scan)
    assert real_scan.python_files > 400
    assert real_scan.qml_files >= 3
    assert sum(v for k, v in counts.items() if k.startswith("connect:")) > 300
    assert counts["qaction"] > 50
    assert sum(1 for k in counts if k.startswith("key:")) > 30


def test_the_committed_baseline_states_every_count_key() -> None:
    baseline = g7.load_baseline(ROOT)
    assert set(g7.COUNT_KEYS) <= set(baseline)


def _known_operations() -> set[str]:
    """The operation names an ``op=`` may use.

    Once the registry exists (#813), the live ``OPERATIONS`` after the app's host has
    imported every domain, cross-checked against the scanner's own source read.
    Before it exists, every operation is to be named after the MCP tool it backs
    (#813), so the tools of the golden surface snapshot stand in. Delete this
    transition branch when ``core/operations.py`` lands on master.
    """
    if (ROOT / g7.REGISTRY_MODULE).exists():
        import open_garden_planner.app.agent_host  # noqa: F401  (registers every domain)
        from open_garden_planner.core.operations import OPERATIONS

        live = set(OPERATIONS)
        assert g7.declared_operations(ROOT) == live
        return live
    surface = json.loads((ROOT / "tests/data/agent_api_surface.json").read_text(encoding="utf-8"))
    tools = surface["configurations"]["writes_on"]["tools"]
    return {tool["name"] for tool in tools}


def test_every_declared_operation_exists(real_scan: g7.Scan) -> None:
    known = _known_operations()
    assert "record_soil_test" in known or (ROOT / g7.REGISTRY_MODULE).exists()
    assert g7.unknown_operations(real_scan, known) == []


def test_the_garden_menu_is_the_worked_example(real_scan: g7.Scan) -> None:
    """The four Garden entries are declared; later conversions in the file may add more."""
    source = (ROOT / g7.PACKAGE / "app/application.py").read_text(encoding="utf-8")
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
    baseline = g7.load_baseline(ROOT)
    assert g7.compare(g7.counts(real_scan), baseline, real_scan) == []
    name, text = PLANTED[key]
    make_project(tmp_path, {name: text}, baseline={})
    planted = g7.scan(tmp_path)
    merged = g7.Scan(sites=real_scan.sites + planted.sites, declarations=real_scan.declarations)
    [error] = g7.compare(g7.counts(merged), baseline, merged)
    assert f"G7 {key}: {baseline[key] + 1} undeclared site(s), baseline {baseline[key]}" in error


def test_main_reports_and_lists_sites(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = make_project(tmp_path, {"m.py": "X = 1\n"})
    assert g7.main(["--root", str(root)]) == 0
    plant(root, "m.py", "def f(self):\n    QAction('x', self)\n")
    assert g7.main(["--root", str(root)]) == 1
    assert "Agent parity gate G7 failed: 1 finding(s)." in capsys.readouterr().out
    assert g7.main(["--root", str(root), "--sites", "qaction"]) == 0
    assert capsys.readouterr().out.strip() == "m.py:2: qaction"
    assert g7.main(["--root", str(root), "--update-baseline"]) == 1
    assert "refused: qaction: would raise 0 to 1" in capsys.readouterr().out
