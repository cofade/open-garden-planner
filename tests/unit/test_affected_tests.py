"""``scripts/affected_tests.py`` selects the tests a change can affect (#1054, ADR-085).

Each test builds a small repository in ``tmp_path`` and calls the tool's functions
on it: one test per rule of the module docstring, and one per import form the
graph must follow.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

import pytest
from scripts import affected_tests as at

#: A small repository. The source package: core/a imports core/b (relatively),
#: core/b reads data.json, ui/c imports core/a inside a function; core/d and
#: core/e import each other (a cycle).
TREE = {
    "src/open_garden_planner/__init__.py": "",
    "src/open_garden_planner/core/__init__.py": "",
    "src/open_garden_planner/core/a.py": "from . import b\n",
    "src/open_garden_planner/core/b.py": "DATA = 'data.json'\n",
    "src/open_garden_planner/core/d.py": "from open_garden_planner.core import e\n",
    "src/open_garden_planner/core/e.py": "import open_garden_planner.core.d\n",
    "src/open_garden_planner/core/lonely.py": "",
    "src/open_garden_planner/ui/__init__.py": "",
    "src/open_garden_planner/ui/c.py": (
        "def late():\n    from open_garden_planner.core.a import b\n    return b\n"),
    "src/open_garden_planner/resources/data.json": "{}",
    "src/open_garden_planner/resources/unused.svg": "<svg/>",
    "tests/__init__.py": "",
    "tests/helper.py": "VALUE = 1\n",
    "tests/conftest.py": "",
    "tests/unit/__init__.py": "",
    "tests/unit/test_a.py": "from open_garden_planner.core import a\n",
    "tests/unit/test_c.py": "from open_garden_planner.ui import c\nfrom tests import helper\n",
    "tests/unit/test_cycle.py": "import open_garden_planner.core.e\n",
    "tests/unit/test_tool.py": (
        "import subprocess\n\ndef test_run():\n"
        "    subprocess.run(['python', 'scripts/tool.py'])\n"),
    "scripts/__init__.py": "",
    "scripts/tool.py": "import open_garden_planner.core.lonely\n",
}


def make_tree(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


@pytest.fixture()
def repo(tmp_path: Path) -> at.Repository:
    return at.Repository.scan(make_tree(tmp_path, TREE))


def selected(repo: at.Repository, *files: str) -> at.Selection:
    return at.select(repo, files)


# ── one test per rule ────────────────────────────────────────────────────────


@pytest.mark.parametrize("file", [
    "tests/conftest.py", "tests/integration/conftest.py", "tests/perf/conftest.py",
    "pyproject.toml", "uv.lock", "pylock.toml",
])
def test_rule_1_a_conftest_or_the_lock_is_full(repo: at.Repository, file: str) -> None:
    result = selected(repo, file)
    assert result.full and result.commands == [at.FULL_COMMAND]
    assert result.changes[0].rules == [1]


def test_rule_2_a_changed_test_file_selects_itself(repo: at.Repository) -> None:
    result = selected(repo, "tests/unit/test_a.py")
    assert not result.full
    assert result.selected == ["tests/unit/test_a.py"]
    assert result.changes[0].rules == [2]


def test_rule_3_a_helper_selects_the_tests_that_import_it(repo: at.Repository) -> None:
    result = selected(repo, "tests/helper.py")
    assert result.selected == ["tests/unit/test_c.py"]
    assert result.changes[0].rules == [3]


def test_rule_4_a_module_selects_every_test_that_reaches_it(repo: at.Repository) -> None:
    result = selected(repo, "src/open_garden_planner/core/b.py")
    # test_a imports core.a, which imports b; test_c imports ui.c, which imports core.a.
    assert result.selected == ["tests/unit/test_a.py", "tests/unit/test_c.py"]
    assert result.changes[0].rules == [4]


def test_rule_4_a_module_no_test_reaches_is_full_never_empty(tmp_path: Path) -> None:
    files = {**TREE, "src/open_garden_planner/core/orphan.py": ""}
    result = selected(at.Repository.scan(make_tree(tmp_path, files)),
                      "src/open_garden_planner/core/orphan.py")
    assert result.full == ["no test file reaches src/open_garden_planner/core/orphan.py"]


def test_rule_5_a_script_selects_the_tests_that_import_it_or_name_it(
        repo: at.Repository) -> None:
    result = selected(repo, "scripts/tool.py")
    assert result.selected == ["tests/unit/test_tool.py"]
    assert result.changes[0].rules == [5]
    # through the script, its test also reaches what the script imports
    assert selected(repo, "src/open_garden_planner/core/lonely.py").selected == [
        "tests/unit/test_tool.py"]


def test_rule_6_a_data_file_selects_through_the_module_that_names_it(
        repo: at.Repository) -> None:
    result = selected(repo, "src/open_garden_planner/resources/data.json")
    assert result.selected == ["tests/unit/test_a.py", "tests/unit/test_c.py"]
    assert result.changes[0].rules == [6]


def test_rule_6_falls_back_to_the_folder_then_to_full(tmp_path: Path) -> None:
    files = {**TREE, "tests/unit/test_res.py": "FOLDER = 'resources'\n"}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    assert selected(repo, "src/open_garden_planner/resources/unused.svg").selected == [
        "tests/unit/test_res.py"]
    repo = at.Repository.scan(make_tree(tmp_path / "bare", TREE))
    result = selected(repo, "src/open_garden_planner/resources/unused.svg")
    assert result.full and result.changes[0].rules == [6]


@pytest.mark.parametrize("file", [
    "docs/roadmap.md", "README.md", ".claude/skills/x/SKILL.md", ".agents/skills/x/SKILL.md",
    ".codex/agents/a.toml", ".github/ISSUE_TEMPLATE/bug.md", "quality/x.json",
    "installer/ogp.spec",
])
def test_rule_7_documents_and_workflows_select_no_test(repo: at.Repository, file: str) -> None:
    result = selected(repo, file)
    assert not result.full and result.selected == []
    assert 7 in result.changes[0].rules
    assert result.commands == [at.GUARD_COMMAND]


def test_rule_7_a_test_that_names_the_file_is_selected(tmp_path: Path) -> None:
    files = {**TREE, "tests/unit/test_q.py": "Q = 'quality/master-protection.json'\n"}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    assert selected(repo, "quality/master-protection.json").selected == ["tests/unit/test_q.py"]


@pytest.mark.parametrize("file", [".github/workflows/ci.yml", ".github/actions/setup/action.yml"])
def test_rule_1_a_workflow_or_an_action_is_full(repo: at.Repository, file: str) -> None:
    result = selected(repo, file)
    assert result.full == [f"{file} configures every test"]


def test_rule_1_a_pytest_plugin_is_full(tmp_path: Path) -> None:
    files = {**TREE, "scripts/shard.py": "", "tests/plug.py": "",
             "pyproject.toml": "[tool.pytest.ini_options]\naddopts = '-p no:cacheprovider'\n",
             ".github/workflows/ci.yml": "run: python -m pytest tests/ -p scripts.shard\n",
             "tests/unit/conftest.py": "pytest_plugins = ['tests.plug']\n"}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    assert repo.plugins == {"scripts/shard.py", "tests/plug.py"}
    for plugin in sorted(repo.plugins):
        assert selected(repo, plugin).full == [f"{plugin} is a pytest plug-in"]


@pytest.mark.parametrize("file", ["Makefile", "setup.cfg", "assets/icon.png"])
def test_rule_8_anything_else_is_full(repo: at.Repository, file: str) -> None:
    result = selected(repo, file)
    assert result.full == [f"no rule decides for {file}"]
    assert result.changes[0].rules == [8]


def test_a_test_data_file_selects_the_tests_that_name_it(tmp_path: Path) -> None:
    files = {**TREE, "tests/data/registry.json": "{}",
             "tests/unit/test_reg.py": "PATH = 'registry.json'\n"}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    assert selected(repo, "tests/data/registry.json").selected == ["tests/unit/test_reg.py"]


# ── import forms ─────────────────────────────────────────────────────────────


def test_an_import_inside_a_function_is_an_edge(repo: at.Repository) -> None:
    assert "src/open_garden_planner/core/a.py" in repo.edges["src/open_garden_planner/ui/c.py"]


def test_a_relative_import_resolves_against_the_package(repo: at.Repository) -> None:
    assert "src/open_garden_planner/core/b.py" in repo.edges["src/open_garden_planner/core/a.py"]


def test_from_package_import_module_reaches_the_package_and_the_module(
        repo: at.Repository) -> None:
    edges = repo.edges["tests/unit/test_a.py"]
    assert {"src/open_garden_planner/core/__init__.py",
            "src/open_garden_planner/core/a.py"} <= edges


def test_a_changed_init_counts_as_every_module_of_its_package(repo: at.Repository) -> None:
    result = selected(repo, "src/open_garden_planner/ui/__init__.py")
    assert result.selected == ["tests/unit/test_c.py"]
    result = selected(repo, "src/open_garden_planner/core/__init__.py")
    assert result.selected == [
        "tests/unit/test_a.py", "tests/unit/test_c.py", "tests/unit/test_cycle.py",
        "tests/unit/test_tool.py"]


def test_a_cycle_in_the_import_graph_terminates(repo: at.Repository) -> None:
    assert selected(repo, "src/open_garden_planner/core/d.py").selected == [
        "tests/unit/test_cycle.py"]


def test_a_string_naming_a_module_is_an_edge(tmp_path: Path) -> None:
    files = {**TREE, "tests/unit/test_patch.py": (
        "def test_p(monkeypatch):\n"
        "    monkeypatch.setattr('open_garden_planner.core.lonely.X', 1, raising=False)\n")}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    assert "tests/unit/test_patch.py" in selected(
        repo, "src/open_garden_planner/core/lonely.py").selected


# ── conftest.py ──────────────────────────────────────────────────────────────


def test_a_module_a_conftest_imports_itself_selects_every_test_under_it(
        tmp_path: Path) -> None:
    files = {**TREE,
             "tests/unit/conftest.py": (
                 "import pytest\nfrom open_garden_planner.core import lonely\n\n"
                 "@pytest.fixture(autouse=True)\ndef _auto():\n"
                 "    from open_garden_planner.ui import c\n    yield\n")}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    # every test file is under tests/unit/, so each of these is every test: FULL
    assert selected(repo, "src/open_garden_planner/core/lonely.py").full
    assert selected(repo, "src/open_garden_planner/ui/c.py").full
    # what that module imports in turn counts too: the conftest's whole closure
    assert selected(repo, "src/open_garden_planner/core/b.py").full


def test_a_conftest_closure_selects_only_the_tests_under_it(tmp_path: Path) -> None:
    files = {**TREE,
             "tests/other/__init__.py": "",
             "tests/other/conftest.py": "from open_garden_planner.ui import c\n",
             "tests/other/test_o.py": "def test_o():\n    assert True\n"}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    # ui.c imports core.a, which imports core.b: b reaches the conftest's closure
    assert selected(repo, "src/open_garden_planner/core/b.py").selected == [
        "tests/other/test_o.py", "tests/unit/test_a.py", "tests/unit/test_c.py"]


def test_a_requested_fixture_brings_the_modules_it_uses(tmp_path: Path) -> None:
    files = {**TREE,
             "tests/unit/conftest.py": (
                 "import pytest\nfrom open_garden_planner.core.d import X\n\n"
                 "@pytest.fixture()\ndef base():\n    return X\n\n"
                 "@pytest.fixture()\ndef thing(base):\n    return base\n"),
             "tests/unit/test_uses.py": "def test_u(thing):\n    assert thing\n"}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    assert "src/open_garden_planner/core/e.py" in repo.closure("tests/unit/test_uses.py")
    # the conftest reaches core.d and, through it, core.e: every test under it
    assert selected(repo, "src/open_garden_planner/core/d.py").full
    assert selected(repo, "src/open_garden_planner/core/e.py").full


# ── computed imports, paths named by the harness, deletions ──────────────────


def test_a_computed_import_depends_on_every_module_under_its_prefix(tmp_path: Path) -> None:
    files = {**TREE, "tests/unit/test_dyn.py": (
        "import importlib\n\ndef test_d(name='a'):\n"
        "    importlib.import_module('open_garden_planner.core.' + name)\n")}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    assert "tests/unit/test_dyn.py" in selected(
        repo, "src/open_garden_planner/core/lonely.py").selected
    assert "tests/unit/test_dyn.py" not in selected(
        repo, "src/open_garden_planner/ui/c.py").selected


def test_a_computed_import_with_no_literal_prefix_makes_a_source_change_full(
        tmp_path: Path) -> None:
    files = {**TREE, "tests/unit/test_dyn.py": (
        "import importlib\n\ndef test_d(name):\n    importlib.import_module(name)\n")}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    assert selected(repo, "src/open_garden_planner/core/b.py").full
    assert not selected(repo, "tests/helper.py").full  # only src/ changes


@pytest.mark.slow_ok(reason=(
    "scans the real repository with the selection tool's Repository.scan: it parses "
    "every module and builds each test's import closure"
))
@pytest.mark.guard
def test_the_real_unit_dialog_test_reaches_the_location_dialog() -> None:
    """``tests/ui/test_unit_dialogs.py`` imports ``"open_garden_planner.ui.dialogs." + module``."""
    repo = at.Repository.scan(ROOT)
    assert "tests/ui/test_unit_dialogs.py" in at.select(
        repo, ["src/open_garden_planner/ui/dialogs/location_dialog.py"]).selected or at.select(
        repo, ["src/open_garden_planner/ui/dialogs/location_dialog.py"]).full
    assert "src/open_garden_planner/ui/dialogs/location_dialog.py" in repo.closure(
        "tests/ui/test_unit_dialogs.py")


def test_a_helper_that_names_a_driver_by_path_depends_on_it(tmp_path: Path) -> None:
    files = {**TREE,
             "tests/drive_child.py": "import open_garden_planner.core.lonely\n",
             "tests/support.py": "CHILD = 'drive_child.py'\n",
             "tests/unit/test_sub.py": "from tests import support\n"}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    assert selected(repo, "tests/drive_child.py").selected == ["tests/unit/test_sub.py"]
    assert "tests/unit/test_sub.py" in selected(
        repo, "src/open_garden_planner/core/lonely.py").selected


def test_a_conftest_that_loads_a_script_by_path_makes_it_full(tmp_path: Path) -> None:
    files = {**TREE, "scripts/isolation.py": "",
             "tests/conftest.py": "SPEC = ('scripts', 'isolation.py')\n"}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    result = selected(repo, "scripts/isolation.py")
    assert result.level == at.HARNESS and result.commands == [at.FULL_COMMAND]


def test_a_deleted_test_module_is_full(repo: at.Repository) -> None:
    result = selected(repo, "tests/unit/test_gone.py")
    assert result.full and "deleted" in result.full[0]


def test_a_data_file_beside_a_test_selects_the_test_that_builds_its_path(
        tmp_path: Path) -> None:
    files = {**TREE, "tests/unit/test_golden.txt": "x",
             "tests/unit/test_golden.py": (
                 "from pathlib import Path\nGOLDEN = Path(__file__).with_suffix('.txt')\n")}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    assert selected(repo, "tests/unit/test_golden.txt").selected == ["tests/unit/test_golden.py"]


# ── output ───────────────────────────────────────────────────────────────────


def test_a_small_selection_runs_serially_and_the_guard_set_follows(
        repo: at.Repository) -> None:
    result = selected(repo, "src/open_garden_planner/core/b.py")
    assert result.commands == [
        f'{at.PYTHON} -m pytest tests/unit/test_a.py tests/unit/test_c.py -m "not perf and not guard" -n 0',
        at.GUARD_COMMAND]


def test_a_large_selection_runs_on_workers(tmp_path: Path) -> None:
    files = dict(TREE)
    for index in range(at.SERIAL_LIMIT + 1):
        files[f"tests/unit/test_many_{index}.py"] = "from open_garden_planner.core import b\n"
    repo = at.Repository.scan(make_tree(tmp_path, files))
    command = selected(repo, "src/open_garden_planner/core/b.py").commands[0]
    assert command.endswith('-m "not perf and not guard"')


def test_selected_perf_tests_get_their_own_serial_command(tmp_path: Path) -> None:
    files = {**TREE,
             "tests/unit/test_fast.py": (
                 "import pytest\nfrom open_garden_planner.core import b\n"
                 "pytestmark = pytest.mark.perf\n"),
             "tests/unit/test_mixed.py": (
                 "import pytest\nfrom open_garden_planner.core import b\n\n"
                 "@pytest.mark.perf\ndef test_timed():\n    pass\n\n"
                 "def test_plain():\n    pass\n")}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    result = selected(repo, "src/open_garden_planner/core/b.py")
    assert "test_fast.py" not in result.commands[0]  # it would collect nothing there
    assert "test_mixed.py" in result.commands[0]
    assert result.commands[-1] == at.PERF_COMMAND.format(
        files="tests/unit/test_fast.py tests/unit/test_mixed.py")


def test_a_module_marked_guard_runs_only_in_the_guard_command(tmp_path: Path) -> None:
    files = {**TREE, "tests/unit/test_a.py": (
        "import pytest\nfrom open_garden_planner.core import a\n"
        "pytestmark = pytest.mark.guard\n")}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    result = selected(repo, "src/open_garden_planner/core/a.py")
    assert "tests/unit/test_a.py" in result.selected
    assert result.commands[0] == (
        f'{at.PYTHON} -m pytest tests/unit/test_c.py -m "not perf and not guard" -n 0')


def test_a_file_of_only_function_marked_guards_runs_only_in_the_guard_command(tmp_path: Path) -> None:
    """#1080: per-function guard-only files skip the non-guard command (avoiding exit 5)."""
    files = {**TREE, "tests/unit/test_a.py": (
        "import pytest\nfrom open_garden_planner.core import a\n\n"
        "@pytest.mark.guard\ndef test_only_guard():\n    pass\n")}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    result = selected(repo, "tests/unit/test_a.py")
    assert result.commands == [at.GUARD_COMMAND]


def test_a_file_with_only_guard_and_perf_tests_omits_ordinary_command(tmp_path: Path) -> None:
    """#1080: a file with 1 guard + 1 perf test would exit 5 under `not perf and not guard`."""
    files = {**TREE, "tests/unit/test_a.py": (
        "import pytest\nfrom open_garden_planner.core import a\n\n"
        "@pytest.mark.guard\ndef test_g():\n    pass\n\n"
        "@pytest.mark.perf\ndef test_p():\n    pass\n")}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    result = selected(repo, "tests/unit/test_a.py")
    assert result.commands == [
        at.GUARD_COMMAND,
        at.PERF_COMMAND.format(files="tests/unit/test_a.py"),
    ]


def test_the_cli_prints_json_and_exits_zero_also_for_full(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = make_tree(tmp_path, TREE)
    assert at.main(["--root", str(root), "--json", "--files", "uv.lock"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["full"] is True and data["commands"] == [at.FULL_COMMAND]
    assert at.main(["--root", str(root), "--files", "tests/unit/test_a.py"]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0].endswith('test_a.py -m "not perf and not guard" -n 0')
    assert "| tests/unit/test_a.py | 2 | 1 |" in out


def test_a_usage_error_exits_non_zero(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as raised:
        at.main(["--root", str(tmp_path), "--files", "x"])
    assert raised.value.code == 2


def test_a_deleted_module_is_full(repo: at.Repository) -> None:
    result = selected(repo, "src/open_garden_planner/core/gone.py")
    assert result.full and "deleted" in result.full[0]


# ── the rule text (#1054 step 6) ─────────────────────────────────────────────

ROOT = Path(__file__).resolve().parents[2]
RULE = (
    "Before a push, run the selected tests and the guard tests: "
    "`venv/Scripts/python.exe scripts/affected_tests.py`, then the commands it prints. "
    "Also run `ruff check src/ tests/ scripts/`, `bandit -r src/ --severity-level high` and, "
    "after a change of a user-visible string, the translation gate. Push and open the draft "
    "pull request before the first implementation review. Publish every verdict and verify clean reviews before readiness. CI runs the full suite, the perf "
    "set and the coverage floors. A pull "
    "request is not ready while a required check is red or has not reported. When the tool "
    "prints `FULL (harness)`, run `pytest tests/ -v` before the push; when it prints "
    "`FULL (closure)`, run the direct commands it prints and leave the rest to CI's full run. "
    "A change that is visible in 3D also needs the render tier on a GPU.")
SKILLS = ("deliver-package", "analyze-pr", "finalize-us", "ogp-validation-and-qa",
          "ogp-change-control", "ogp-build-and-run", "ogp-diagnostics-and-tooling")
RULE_HOMES = (
    "CLAUDE.md", "AGENTS.md", "CONTRIBUTING.md", "docs/08-crosscutting-concepts/README.md",
    ".claude/agents/senior-reviewer.md", ".codex/agents/senior-reviewer.toml",
    *(f"{tree}/skills/{skill}/SKILL.md" for tree in (".claude", ".agents") for skill in SKILLS),
)
#: Sentences of the old rule, in which the full local run was the gate before a PR.
RETIRED = ("only after a clean senior-reviewer pass",
           "which is exactly why the full run stays the gate",
           "When the tool prints `FULL`, run `pytest tests/ -v` before the push.",
           "when it prints `FULL`)",
           "locally when the tool prints `FULL`.",
           "Then push and open the draft pull request.",
           "the full correctness battery plus the perf step is the gate before a PR")


def _flat(rel: str) -> str:
    text = (ROOT / rel).read_text(encoding="utf-8")
    if rel.endswith(".toml"):
        text = tomllib.loads(text)["developer_instructions"]
    return " ".join(text.split())


@pytest.mark.guard
@pytest.mark.parametrize("rel", RULE_HOMES)
def test_every_home_of_the_rule_states_it_word_for_word(rel: str) -> None:
    text = _flat(rel)
    assert RULE in text, f"{rel} must carry the rule of #1054 word for word"
    assert not [phrase for phrase in RETIRED if phrase in text]


def test_an_installer_module_selects_the_tests_that_import_it(tmp_path: Path) -> None:
    files = {**TREE, "installer/__init__.py": "", "installer/build_environment.py": "",
             "tests/unit/test_env.py": "from installer import build_environment\n"}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    result = selected(repo, "installer/build_environment.py")
    assert result.selected == ["tests/unit/test_env.py"]
    assert result.changes[0].rules == [5, 7]


def test_rule_6_takes_the_file_name_and_the_folder_name_together(tmp_path: Path) -> None:
    """A loader that builds the path at run time names only the folder (the `.qm` case)."""
    files = {**TREE,
             "src/open_garden_planner/resources/catalog_de.qm": "",
             "src/open_garden_planner/core/loader.py": "FOLDER = 'resources'\n",
             "tests/unit/test_loader.py": "from open_garden_planner.core import loader\n",
             "tests/unit/test_named.py": "NAME = 'catalog_de.qm'\n"}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    assert selected(repo, "src/open_garden_planner/resources/catalog_de.qm").selected == [
        "tests/unit/test_loader.py", "tests/unit/test_named.py"]


# ── the two kinds of FULL (owner decision on #1049) ──────────────────────────


def test_a_source_change_whose_closure_reaches_everything_prints_closure_and_a_direct_set(
        tmp_path: Path) -> None:
    files = {**TREE, "tests/unit/test_dyn.py": (
        "import importlib\n\ndef test_d(name):\n    importlib.import_module(name)\n")}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    result = selected(repo, "src/open_garden_planner/core/b.py")
    assert result.full and result.level == at.CLOSURE
    # one hop: nothing imports core.b directly, but core.a does and test_a imports core.a;
    # the direct set is the test files that import b itself or name b.py
    result = selected(repo, "src/open_garden_planner/core/a.py")
    assert result.level == at.CLOSURE
    assert result.direct == ["tests/unit/test_a.py"]  # `from open_garden_planner.core import a`
    assert result.commands[0] == f'{at.PYTHON} -m pytest tests/unit/test_a.py -m "not perf and not guard" -n 0'
    assert result.commands[1] == at.GUARD_COMMAND
    assert at.FULL_COMMAND not in result.commands


def test_a_conftest_change_prints_harness_and_no_direct_command(repo: at.Repository) -> None:
    result = selected(repo, "tests/conftest.py")
    assert result.level == at.HARNESS
    assert result.commands == [at.FULL_COMMAND]


def test_harness_wins_over_closure(tmp_path: Path) -> None:
    files = {**TREE, "tests/unit/test_dyn.py": (
        "import importlib\n\ndef test_d(name):\n    importlib.import_module(name)\n")}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    result = selected(repo, "src/open_garden_planner/core/a.py", "uv.lock")
    assert result.level == at.HARNESS and result.commands == [at.FULL_COMMAND]


def test_the_report_names_the_kind_of_full(tmp_path: Path, capsys: pytest.CaptureFixture[str]
                                           ) -> None:
    root = make_tree(tmp_path, {**TREE, "tests/unit/test_dyn.py": (
        "import importlib\n\ndef test_d(name):\n    importlib.import_module(name)\n")})
    at.main(["--root", str(root), "--files", "src/open_garden_planner/core/a.py"])
    assert capsys.readouterr().out.startswith("FULL (closure)")
    at.main(["--root", str(root), "--files", "uv.lock"])
    assert capsys.readouterr().out.startswith("FULL (harness)")


# ── round 3 of the independent review ────────────────────────────────────────


def test_a_test_ci_never_runs_joins_the_direct_set(tmp_path: Path) -> None:
    files = {**TREE,
             "tests/unit/test_dyn.py": (
                 "import importlib\n\ndef test_d(name):\n    importlib.import_module(name)\n"),
             "tests/unit/test_win.py": (
                 "import sys\nimport pytest\nfrom open_garden_planner.ui import c\n\n"
                 "@pytest.mark.skipif(sys.platform != 'win32', reason='Windows only')\n"
                 "def test_w():\n    assert c\n")}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    assert repo.ci_never == {"tests/unit/test_win.py"}
    result = selected(repo, "src/open_garden_planner/core/b.py")  # reaches test_win via c -> a -> b
    assert result.level == at.CLOSURE
    assert "tests/unit/test_win.py" in result.direct


@pytest.mark.slow_ok(reason=(
    "scans the real repository with the selection tool's Repository.scan: it parses "
    "every module and builds each test's import closure"
))
@pytest.mark.guard
def test_the_native_pixel_test_is_direct_for_a_text_item_change() -> None:
    repo = at.Repository.scan(ROOT)
    result = at.select(repo, ["src/open_garden_planner/ui/canvas/items/text_item.py"])
    assert "tests/integration/test_canvas_native_pixels.py" in repo.ci_never
    assert "tests/integration/test_canvas_native_pixels.py" in result.direct


def test_the_data_file_rule_feeds_the_direct_set(tmp_path: Path) -> None:
    files = {**TREE, "tests/unit/test_golden.txt": "x",
             "tests/unit/test_golden.py": (
                 "from pathlib import Path\nGOLDEN = Path(__file__).with_suffix('.txt')\n")}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    assert "tests/unit/test_golden.py" in selected(repo, "tests/unit/test_golden.txt").direct


def test_plugins_by_compact_flag_yaml_workflow_and_entry_point(tmp_path: Path) -> None:
    files = {**TREE, "scripts/compact.py": "", "scripts/yamlplug.py": "", "scripts/entry.py": "",
             "pyproject.toml": (
                 "[tool.pytest.ini_options]\naddopts = '-pscripts.compact'\n\n"
                 "[project.entry-points.pytest11]\nmine = 'scripts.entry:plugin'\n"),
             ".github/workflows/ci.yaml": "run: pytest -p scripts.yamlplug\n"}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    assert repo.plugins == {"scripts/compact.py", "scripts/yamlplug.py", "scripts/entry.py"}


def test_a_helper_deep_in_a_conftest_closure_is_harness(tmp_path: Path) -> None:
    files = {**TREE, "tests/support.py": "from tests import deep\n", "tests/deep.py": "",
             "tests/unit/conftest.py": "from tests import support\n"}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    result = selected(repo, "tests/deep.py")
    assert result.level == at.HARNESS
    assert result.full == ["tests/deep.py is loaded by tests/unit/conftest.py"]


def test_a_perf_mark_on_one_parameter_case_does_not_make_the_file_perf_only(
        tmp_path: Path) -> None:
    files = {**TREE, "tests/unit/test_cases.py": (
        "import pytest\nfrom open_garden_planner.core import b\n\n"
        "@pytest.mark.parametrize('x', [pytest.param(1, marks=pytest.mark.perf), 2])\n"
        "def test_x(x):\n    assert b\n")}
    repo = at.Repository.scan(make_tree(tmp_path, files))
    assert "tests/unit/test_cases.py" not in repo.perf_only
    assert "tests/unit/test_cases.py" in selected(
        repo, "src/open_garden_planner/core/b.py").commands[0]


@pytest.mark.guard
def test_coverage_map_builder_and_union_with_static_graph(tmp_path: Path) -> None:
    """#1109: per-test coverage map builds from SQLite .coverage and unions with static graph."""
    import sqlite3

    files = {
        **TREE,
        "tests/unit/test_dynamic.py": "def test_dyn():\n    pass\n",
        "tests/unit/test_brand_new.py": "from open_garden_planner.core import a\ndef test_new():\n    assert a\n",
        "src/open_garden_planner/core/orphaned.py": "x = 1\n",
    }
    root = make_tree(tmp_path, files)
    db_path = tmp_path / "sample#with space.coverage"
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("CREATE TABLE file (id INTEGER PRIMARY KEY, path TEXT)")
        conn.execute("CREATE TABLE context (id INTEGER PRIMARY KEY, context TEXT)")
        conn.execute("CREATE TABLE line_bits (file_id INTEGER, context_id INTEGER, numbits BLOB)")
        conn.execute("INSERT INTO file VALUES (1, ?)", (str(root / "src/open_garden_planner/core/a.py"),))
        conn.execute("INSERT INTO context VALUES (1, 'tests/unit/test_dynamic.py::test_dyn|run')")
        conn.execute("INSERT INTO context VALUES (2, 'tests/unit/test_deleted.py::test_gone|run')")
        conn.execute("INSERT INTO line_bits VALUES (1, 1, X'01')")
        conn.execute("INSERT INTO line_bits VALUES (1, 2, X'01')")
        conn.commit()
    finally:
        conn.close()

    # CLI --build-coverage-map produces a compact JSON map.
    map_json = tmp_path / "cov_map.json"
    assert at.main([
        "--root", str(root),
        "--build-coverage-map", str(db_path),
        "--output", str(map_json),
    ]) == 0
    cov_map = at.load_coverage_map(map_json, root)
    assert cov_map["src/open_garden_planner/core/a.py"] == {
        "tests/unit/test_dynamic.py",
        "tests/unit/test_deleted.py",
    }

    # Union with static graph: includes dynamic test from map AND brand-new static importer,
    # while dropping deleted test files that no longer exist in repo.tests.
    repo = at.Repository.scan(root)
    sel = at.select(repo, ["src/open_garden_planner/core/a.py"], coverage_map=cov_map)
    assert "tests/unit/test_dynamic.py" in sel.selected
    assert "tests/unit/test_dynamic.py" in sel.direct
    assert "tests/unit/test_brand_new.py" in sel.selected
    assert "tests/unit/test_deleted.py" not in sel.selected

    # Loading the raw SQLite DB directly via load_coverage_map also works.
    raw_map = at.load_coverage_map(db_path, root)
    assert raw_map == cov_map

    # A stale map may ADD evidence, never suppress the static floor: no test reaches
    # orphaned.py statically, so the run stays FULL even when the map names one (#1109).
    lonely_map = {
        "src/open_garden_planner/core/orphaned.py": {"tests/unit/test_dynamic.py"}
    }
    lonely = at.select(
        repo, ["src/open_garden_planner/core/orphaned.py"], coverage_map=lonely_map
    )
    assert lonely.level == at.HARNESS
    assert "no test file reaches" in lonely.full[0]
    assert lonely.commands == [at.FULL_COMMAND]


def test_fetch_coverage_map_uses_the_newest_artifact_and_falls_back(
    tmp_path: Path, monkeypatch
) -> None:
    """#1109: the trial's map is downloaded; a failure falls back to the cached copy."""
    import subprocess

    cache = tmp_path / ".cache/coverage-map"
    cache.mkdir(parents=True)
    cached = cache / "coverage-map.json"
    cached.write_text('{"version": 1, "files": {}}', encoding="utf-8")

    class Run:
        def __init__(self, returncode: int, stdout: str = "") -> None:
            self.returncode = returncode
            self.stdout = stdout
            self.stderr = ""

    calls: list[list[str]] = []

    def fake_run(argv, **kwargs):
        calls.append(list(argv))
        if "list" in argv:
            return Run(0, '[{"databaseId": 42}]')
        return Run(0)

    monkeypatch.setattr(at.shutil, "which", lambda _name: "gh")
    monkeypatch.setattr(subprocess, "run", fake_run)
    assert at.fetch_coverage_map(tmp_path) == cached
    assert any("download" in call and "42" in call for call in calls)

    def failing_run(argv, **kwargs):
        if "list" in argv:
            return Run(1)
        return Run(1)

    monkeypatch.setattr(subprocess, "run", failing_run)
    assert at.fetch_coverage_map(tmp_path) == cached
    cached.unlink()
    assert at.fetch_coverage_map(tmp_path) is None
