"""Integration tests for multi-select and bulk delete in CustomPlantsDialog (#1193)."""

from __future__ import annotations

from typing import Any

import pytest
from PyQt6.QtCore import QItemSelectionModel, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QMessageBox, QTableWidget

from open_garden_planner.models.plant_data import PlantSpeciesData
from open_garden_planner.services.plant_library import PlantLibrary
from open_garden_planner.ui.dialogs.custom_plants_dialog import CustomPlantsDialog


@pytest.fixture
def isolated_library(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> PlantLibrary:
    """Provide an isolated PlantLibrary backed by a temp directory."""
    monkeypatch.setattr(
        "open_garden_planner.services.plant_library.get_app_data_dir",
        lambda: tmp_path,
    )
    lib = PlantLibrary()
    monkeypatch.setattr(
        "open_garden_planner.ui.dialogs.custom_plants_dialog.get_plant_library",
        lambda: lib,
    )
    return lib


def _seed_plants(lib: PlantLibrary, names: list[str]) -> list[str]:
    ids: list[str] = []
    for name in names:
        pid = lib.add_plant(
            PlantSpeciesData(scientific_name=f"Species {name}", common_name=name)
        )
        ids.append(pid)
    return ids


def test_custom_plants_dialog_allows_multi_select_and_bulk_delete(
    qtbot: Any,
    isolated_library: PlantLibrary,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Selecting multiple rows and clicking Delete asks once with count and removes them."""
    _seed_plants(isolated_library, ["Alpha", "Beta", "Gamma", "Delta"])
    dialog = CustomPlantsDialog()
    qtbot.addWidget(dialog)
    dialog.show()

    assert dialog.table.selectionMode() == QTableWidget.SelectionMode.ExtendedSelection
    assert dialog.table.rowCount() == 4
    assert not dialog.delete_btn.isEnabled()

    # Select rows 0 and 2 (simulating Ctrl+click multi-selection)
    sel_model = dialog.table.selectionModel()
    assert sel_model is not None
    flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
    sel_model.select(dialog.table.model().index(0, 0), flags)
    sel_model.select(dialog.table.model().index(2, 0), flags)
    assert dialog.delete_btn.isEnabled()

    prompts: list[tuple[str, str]] = []

    def fake_question(_parent: Any, title: str, text: str, *_args: Any) -> QMessageBox.StandardButton:
        prompts.append((title, text))
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", fake_question)

    dialog.delete_btn.click()

    assert len(prompts) == 1
    assert "2" in prompts[0][1]
    # Deleting stages the change; the library on disk is untouched until OK (#1219).
    assert dialog.table.rowCount() == 2
    assert {p.common_name for _, p in isolated_library.get_all_plants()} == {
        "Alpha", "Beta", "Gamma", "Delta"
    }
    assert not dialog.delete_btn.isEnabled()

    dialog.accept()
    remaining = {p.common_name for _, p in isolated_library.get_all_plants()}
    assert remaining == {"Beta", "Delta"}


def test_custom_plants_dialog_single_delete_keeps_original_wording(
    qtbot: Any,
    isolated_library: PlantLibrary,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Deleting exactly one plant keeps the single-plant confirmation wording."""
    _seed_plants(isolated_library, ["Lavender", "Rosemary"])
    dialog = CustomPlantsDialog()
    qtbot.addWidget(dialog)
    dialog.table.selectRow(0)

    prompts: list[tuple[str, str]] = []

    def fake_question(_parent: Any, title: str, text: str, *_args: Any) -> QMessageBox.StandardButton:
        prompts.append((title, text))
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", fake_question)

    dialog.delete_btn.click()

    assert len(prompts) == 1
    assert "'Lavender'" in prompts[0][1]
    assert dialog.table.rowCount() == 1
    assert [p.common_name for _, p in isolated_library.get_all_plants()] == [
        "Lavender", "Rosemary"
    ]

    dialog.accept()
    remaining = [p.common_name for _, p in isolated_library.get_all_plants()]
    assert remaining == ["Rosemary"]


def test_custom_plants_dialog_select_all_and_delete_key(
    qtbot: Any,
    isolated_library: PlantLibrary,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ctrl+A / selectAll + Delete key removes all selected plants in one prompt."""
    _seed_plants(isolated_library, ["Mint", "Basil", "Thyme"])
    dialog = CustomPlantsDialog()
    qtbot.addWidget(dialog)
    dialog.show()

    dialog.table.selectAll()
    prompts: list[str] = []

    def fake_question(_parent: Any, _title: str, text: str, *_args: Any) -> QMessageBox.StandardButton:
        prompts.append(text)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", fake_question)

    QTest.keyClick(dialog.table, Qt.Key.Key_Delete)

    assert len(prompts) == 1
    assert "3" in prompts[0]
    assert dialog.table.rowCount() == 0
    assert len(isolated_library.get_all_plants()) == 3

    dialog.accept()
    assert isolated_library.get_all_plants() == []


def test_custom_plants_dialog_cancel_bulk_delete_keeps_all(
    qtbot: Any,
    isolated_library: PlantLibrary,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cancelling the confirmation leaves every selected plant intact."""
    _seed_plants(isolated_library, ["Sage", "Oregano"])
    dialog = CustomPlantsDialog()
    qtbot.addWidget(dialog)
    dialog.table.selectAll()

    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.No
    )
    dialog.delete_btn.click()

    assert dialog.table.rowCount() == 2
    assert len(isolated_library.get_all_plants()) == 2


def test_ok_keeps_a_plant_an_agent_added_while_the_dialog_was_open(
    qtbot: Any,
    isolated_library: PlantLibrary,
) -> None:
    """The commit is the USER's diff, never the agent's write (#1219)."""
    _seed_plants(isolated_library, ["Sage"])
    dialog = CustomPlantsDialog()
    qtbot.addWidget(dialog)
    isolated_library.add_plant(
        PlantSpeciesData(scientific_name="Thymus citriodorus", common_name="Agent thyme")
    )
    dialog.refresh()
    assert dialog.table.rowCount() == 2

    dialog.accept()
    remaining = {p.common_name for _, p in isolated_library.get_all_plants()}
    assert remaining == {"Sage", "Agent thyme"}


def test_deleting_a_staged_plant_does_not_delete_an_agents_new_plant(
    qtbot: Any,
    isolated_library: PlantLibrary,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A baseline-only delete cannot take the agent's new plant with it (#1219)."""
    _seed_plants(isolated_library, ["Sage"])
    dialog = CustomPlantsDialog()
    qtbot.addWidget(dialog)
    row = next(
        row for row in range(dialog.table.rowCount())
        if dialog.table.item(row, 0).text() == "Sage"
    )
    dialog.table.selectRow(row)
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes
    )
    dialog.delete_btn.click()
    # The agent writes AFTER the delete is staged: the dialog's baseline must not
    # have seen it, or the test would not exercise the concurrent case.
    isolated_library.add_plant(
        PlantSpeciesData(scientific_name="Thymus citriodorus", common_name="Agent thyme")
    )
    dialog.accept()

    plants = isolated_library.get_all_plants()
    assert [p.common_name for _, p in plants] == ["Agent thyme"]


def test_a_partial_commit_says_so_and_the_retry_finishes_the_job(
    qtbot: Any,
    isolated_library: PlantLibrary,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A create that landed before a failed delete is not reported as 'nothing saved' (#1219)."""
    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.ui.dialogs import custom_plants_dialog

    _seed_plants(isolated_library, ["Sage"])
    dialog = CustomPlantsDialog()
    qtbot.addWidget(dialog)
    dialog.new_btn.click()
    row = next(
        row for row in range(dialog.table.rowCount())
        if dialog.table.item(row, 0).text() == "Sage"
    )
    dialog.table.selectRow(row)
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes
    )
    dialog.delete_btn.click()
    shown: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning",
                        lambda _p, _t, text, *_a, **_k: shown.append(text))

    real_delete = custom_plants_dialog.library_operations.delete_custom_plant

    def refused(*_a, **_k):
        raise OperationRefused("save_failed", "disk full")

    monkeypatch.setattr(custom_plants_dialog.library_operations,
                        "delete_custom_plant", refused)
    dialog.accept()  # creates the new plant, then the delete fails

    assert shown and "Some changes were saved" in shown[0]
    plants = isolated_library.get_all_plants()
    assert len(plants) == 2  # exactly Sage + the one creation, no duplicate
    assert {p.common_name for _, p in plants} == {"Sage", "New Plant"}

    monkeypatch.setattr(custom_plants_dialog.library_operations,
                        "delete_custom_plant", real_delete)
    dialog.accept()
    plants = isolated_library.get_all_plants()
    # The retry must not create a second New Plant: the ledger remembers the one
    # that landed, and only the failed delete is replayed.
    assert len(plants) == 1
    assert plants[0][1].common_name == "New Plant"


def test_deleting_a_creation_after_a_partial_commit_deletes_its_real_copy(
    qtbot: Any,
    isolated_library: PlantLibrary,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A staged creation that landed is still deletable after a partial failure (#1219)."""
    from open_garden_planner.core.operations import OperationRefused
    from open_garden_planner.ui.dialogs import custom_plants_dialog

    _seed_plants(isolated_library, ["Sage"])
    dialog = CustomPlantsDialog()
    qtbot.addWidget(dialog)
    dialog.new_btn.click()
    row = next(
        row for row in range(dialog.table.rowCount())
        if dialog.table.item(row, 0).text() == "Sage"
    )
    dialog.table.selectRow(row)
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes
    )
    dialog.delete_btn.click()
    monkeypatch.setattr(QMessageBox, "warning", lambda *_a, **_k: None)

    real_delete = custom_plants_dialog.library_operations.delete_custom_plant

    def refused(*_a, **_k):
        raise OperationRefused("save_failed", "disk full")

    monkeypatch.setattr(custom_plants_dialog.library_operations,
                        "delete_custom_plant", refused)
    dialog.accept()  # the creation lands, the seed delete fails
    assert len(isolated_library.get_all_plants()) == 2

    # The operation is healthy again; only the seed delete was refused.
    monkeypatch.setattr(custom_plants_dialog.library_operations,
                        "delete_custom_plant", real_delete)
    # The user now deletes the new plant it just created, then retries.
    new_row = next(
        row for row in range(dialog.table.rowCount())
        if dialog.table.item(row, 0).text() == "New Plant"
    )
    dialog.table.selectRow(new_row)
    dialog.delete_btn.click()
    dialog.accept()

    assert isolated_library.get_all_plants() == []


def test_custom_plants_dialog_staged_delete_is_discarded_on_cancel(
    qtbot: Any,
    isolated_library: PlantLibrary,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Confirming a delete stages it; Cancel leaves the library on disk unchanged (#1219)."""
    _seed_plants(isolated_library, ["Sage", "Oregano"])
    dialog = CustomPlantsDialog()
    qtbot.addWidget(dialog)
    dialog.table.selectAll()
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes
    )

    dialog.delete_btn.click()
    assert dialog.table.rowCount() == 0
    assert len(isolated_library.get_all_plants()) == 2

    dialog.reject()
    assert [p.common_name for _, p in isolated_library.get_all_plants()] == [
        "Sage", "Oregano"
    ]


def test_custom_plants_dialog_staged_creation_is_discarded_on_cancel_and_committed_on_ok(
    qtbot: Any,
    isolated_library: PlantLibrary,
) -> None:
    """Create New stages a plant; Cancel drops it, OK writes it through the operation (#1219)."""
    dialog = CustomPlantsDialog()
    qtbot.addWidget(dialog)

    dialog.new_btn.click()
    assert dialog.table.rowCount() == 1
    assert isolated_library.get_all_plants() == []

    dialog.reject()
    assert isolated_library.get_all_plants() == []

    dialog = CustomPlantsDialog()
    qtbot.addWidget(dialog)
    dialog.new_btn.click()
    staged_id = dialog.selected_plant_id
    assert staged_id and dialog.selected_plant is not None
    dialog.accept()

    plants = isolated_library.get_all_plants()
    assert len(plants) == 1
    assert plants[0][0] == staged_id
    assert plants[0][1].common_name == "New Plant"
