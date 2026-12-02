"""Integration tests for Find & Replace panel (US-11.24).

Tests verify search filtering, select-all matching, bulk layer change,
and species replace on canvas items.
"""


import pytest

from open_garden_planner.ui.canvas.canvas_view import CanvasView
from open_garden_planner.ui.canvas.items.rectangle_item import RectangleItem
from open_garden_planner.ui.panels.find_replace_panel import FindReplacePanel


@pytest.mark.parametrize("action", ["_on_search", "_on_select_all"])
def test_no_matches_clear_previous_canvas_selection(canvas, qtbot, action):
    item = _make_rect(canvas, name="Previous result")
    panel = _panel(canvas)
    qtbot.addWidget(panel)
    item.setSelected(True)
    panel._name_edit.setText("No such item")
    getattr(panel, action)()
    assert panel._results_list.count() == 0
    assert canvas.scene().selectedItems() == []


def _make_rect(canvas: CanvasView, name: str = "", w: float = 100.0) -> RectangleItem:
    from open_garden_planner.core.object_types import ObjectType

    item = RectangleItem(0, 0, w, w, object_type=ObjectType.GENERIC_RECTANGLE)
    if name:
        item._name = name
    canvas.add_item(item, "rectangle")
    return item


def _panel(canvas: CanvasView) -> FindReplacePanel:
    p = FindReplacePanel(canvas)
    p.refresh_combos()
    return p


class TestSearch:
    def test_search_by_name_returns_matching(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        _make_rect(canvas, name="Bed Alpha")
        _make_rect(canvas, name="Bed Beta")
        _make_rect(canvas, name="Other")
        panel = _panel(canvas)
        panel._name_edit.setText("Bed")
        results = panel._search()
        assert len(results) == 2

    def test_search_empty_name_returns_all(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        _make_rect(canvas)
        _make_rect(canvas)
        panel = _panel(canvas)
        panel._name_edit.setText("")
        results = panel._search()
        assert len(results) == 2

    def test_search_no_match_returns_empty(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        _make_rect(canvas, name="Alpha")
        panel = _panel(canvas)
        panel._name_edit.setText("XYZ")
        results = panel._search()
        assert len(results) == 0

    def test_search_by_type_filters(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        from open_garden_planner.core.object_types import ObjectType
        from open_garden_planner.ui.canvas.items.circle_item import CircleItem

        _make_rect(canvas, name="R1")
        circle = CircleItem(200, 200, 50, object_type=ObjectType.GENERIC_CIRCLE)
        canvas.add_item(circle, "circle")

        panel = _panel(canvas)
        panel.refresh_combos()
        type_idx = panel._type_combo.findData("GENERIC_CIRCLE")
        if type_idx < 0:
            # ObjectType.GENERIC_CIRCLE name may vary; get it from the item
            ot_name = getattr(circle.object_type, "name", None)
            if ot_name:
                type_idx = panel._type_combo.findData(ot_name)
        if type_idx >= 0:
            panel._type_combo.setCurrentIndex(type_idx)
            results = panel._search()
            assert all(isinstance(r, CircleItem) for r in results)


class TestSelectAll:
    def test_select_all_matching_selects_items(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        _make_rect(canvas, name="Target")
        _make_rect(canvas, name="Target2")
        _make_rect(canvas, name="Other")
        panel = _panel(canvas)
        panel._name_edit.setText("Target")
        panel._on_select_all()

        selected = list(canvas.scene().selectedItems())
        assert len(selected) == 2
        assert all(hasattr(i, "name") for i in selected)

    def test_select_all_clears_previous_selection(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        r1 = _make_rect(canvas, name="A")
        r2 = _make_rect(canvas, name="B")
        r1.setSelected(True)
        r2.setSelected(True)
        panel = _panel(canvas)
        panel._name_edit.setText("A")
        panel._on_select_all()
        selected = canvas.scene().selectedItems()
        assert len(selected) == 1


class TestBulkLayerChange:
    def test_apply_layer_moves_matched_items(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        from open_garden_planner.models.layer import Layer

        scene = canvas.scene()
        layer2 = Layer(name="Layer 2")
        scene.add_layer(layer2)

        item = _make_rect(canvas, name="TargetRect")
        original_layer_id = item.layer_id

        panel = _panel(canvas)
        panel._name_edit.setText("TargetRect")
        panel._on_search()

        layer2_idx = panel._target_layer_combo.findText("Layer 2")
        if layer2_idx >= 0:
            panel._target_layer_combo.setCurrentIndex(layer2_idx)
            panel._on_apply_layer()
            assert item.layer_id == layer2.id
            assert item.layer_id != original_layer_id

    def _apply(
        self, canvas: CanvasView, qtbot: object, layer_name: str, name: str = ""
    ) -> FindReplacePanel:
        panel = _panel(canvas)
        qtbot.addWidget(panel)  # type: ignore[attr-defined]
        panel._name_edit.setText(name)
        panel._on_search()
        index = panel._target_layer_combo.findText(layer_name)
        assert index >= 0
        panel._target_layer_combo.setCurrentIndex(index)
        panel._on_apply_layer()
        return panel

    def test_apply_is_one_undo_step_through_set_objects_layer(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        """#826 group B: Apply runs set_objects_layer; every match moves in ONE step."""
        from open_garden_planner.models.layer import Layer

        scene = canvas.scene()
        target = Layer(name="Target")
        scene.add_layer(target)
        items = [_make_rect(canvas, name=f"R{n}") for n in range(3)]
        start = [item.layer_id for item in items]
        depth = canvas.command_manager.undo_depth
        self._apply(canvas, qtbot, "Target")
        assert [item.layer_id for item in items] == [target.id] * 3
        assert canvas.command_manager.undo_depth == depth + 1
        canvas.command_manager.undo()
        assert [item.layer_id for item in items] == start

    def test_a_locked_target_layer_still_takes_the_matches(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        """The panel lists a locked layer and always filed matches onto it (onto_locked)."""
        from open_garden_planner.models.layer import Layer

        scene = canvas.scene()
        target = Layer(name="Archive")
        scene.add_layer(target)
        item = _make_rect(canvas, name="Old")
        target.locked = True
        self._apply(canvas, qtbot, "Archive")
        assert item.layer_id == target.id

    def test_group_members_and_locked_matches_are_skipped_and_reported(
        self, canvas: CanvasView, qtbot: object, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A match inside a group or on a locked layer stays; the rest move; the status
        bar counts what was skipped (as Replace species does). The search names only the
        objects here, not the (unnamed) group itself."""
        from open_garden_planner.models.layer import Layer
        from open_garden_planner.ui.operations.selection import group_items

        scene = canvas.scene()
        ctx = canvas.operation_context
        target = Layer(name="Target")
        shut = Layer(name="Shut")
        scene.add_layer(target)
        scene.add_layer(shut)
        free = _make_rect(canvas, name="X free")
        member = _make_rect(canvas, name="X member")
        mate = _make_rect(canvas, name="X mate")
        group_items(ctx, [member, mate])
        stuck = _make_rect(canvas, name="X stuck")
        stuck.layer_id = shut.id
        shut.locked = True
        before = {member: member.layer_id, mate: mate.layer_id}
        said: list[str] = []
        monkeypatch.setattr(canvas, "set_status_message", said.append)
        depth = canvas.command_manager.undo_depth
        self._apply(canvas, qtbot, "Target", name="X ")
        assert free.layer_id == target.id
        assert stuck.layer_id == shut.id
        assert {item: item.layer_id for item in before} == before
        assert canvas.command_manager.undo_depth == depth + 1
        assert said == [
            "Moved 1 object(s) to the layer (skipped 2 inside groups and 1 on locked layers)"
        ]

    def test_matches_already_on_the_layer_push_no_step(
        self, canvas: CanvasView, qtbot: object, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from open_garden_planner.models.layer import Layer

        layer = Layer(name="Here")
        canvas.scene().add_layer(layer)
        item = _make_rect(canvas, name="Here")
        item.layer_id = layer.id
        said: list[str] = []
        monkeypatch.setattr(canvas, "set_status_message", said.append)
        depth = canvas.command_manager.undo_depth
        self._apply(canvas, qtbot, "Here", name="Here")
        assert canvas.command_manager.undo_depth == depth
        assert said == []


def _plant(canvas: CanvasView, species: str = "Lettuce", x: float = 200.0) -> object:
    """A real plant carrying a bundled species, as the plant tools build one."""
    from open_garden_planner.core.object_types import ObjectType
    from open_garden_planner.services.bundled_species_db import lookup_species, merge_calendar_data
    from open_garden_planner.ui.canvas.items import CircleItem
    from open_garden_planner.ui.plant_species_assignment import apply_species_to_item

    plant = CircleItem(center_x=x, center_y=x, radius=15.0, object_type=ObjectType.PERENNIAL)
    canvas.add_item(plant, "circle")
    apply_species_to_item(plant, merge_calendar_data(dict(lookup_species(species))))
    canvas.command_manager.clear()
    return plant


class TestSpeciesReplace:
    def test_replace_species_assigns_the_whole_species_in_one_undo_step(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        """The panel's replace used to overwrite the display name only: no command, no
        dirty plan, the rest of the species data and the picture left as they were (#832)."""
        first, second = _plant(canvas, "Lettuce", 200.0), _plant(canvas, "Lettuce", 600.0)
        panel = _panel(canvas)
        qtbot.addWidget(panel)
        panel._species_edit.setText("Lettuce")
        panel._on_search()
        panel._replace_species_edit.setText("Spinach")
        manager = canvas.command_manager

        panel._on_replace_species()

        for plant in (first, second):
            species = plant.metadata["plant_species"]
            assert species["scientific_name"] == "Spinacia oleracea"
            assert species["common_name"] == "Spinach"
            assert plant.plant_species != "", "the plant's own species name changed with it"
        assert manager.undo_depth == 1, "two plants, ONE undo step"
        manager.undo()
        for plant in (first, second):
            assert plant.metadata["plant_species"]["scientific_name"] == "Lactuca sativa"
        assert manager.undo_depth == 0

    def test_an_unknown_species_changes_nothing_and_says_so(
        self, canvas: CanvasView, qtbot: object, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        plant = _plant(canvas)
        said: list[str] = []
        monkeypatch.setattr(canvas, "set_status_message", said.append)
        panel = _panel(canvas)
        qtbot.addWidget(panel)
        panel._on_search()
        panel._replace_species_edit.setText("Moon cheese")
        panel._on_replace_species()
        # the message says only the bundled database is searched (ADR-084 #832 addendum)
        assert said == ['No species named "Moon cheese" in the bundled plant database '
                        '(online species are not searched here)']
        assert plant.metadata["plant_species"]["scientific_name"] == "Lactuca sativa"
        assert canvas.command_manager.undo_depth == 0

    def test_only_plants_with_a_species_are_changed(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        plant = _plant(canvas)
        rect = _make_rect(canvas, name="Shed")
        rect._metadata = {"plant_species": {"common_name": "Lettuce"}}  # not a plant
        panel = _panel(canvas)
        qtbot.addWidget(panel)
        panel._on_search()
        panel._replace_species_edit.setText("Spinach")
        panel._on_replace_species()
        assert plant.metadata["plant_species"]["scientific_name"] == "Spinacia oleracea"
        assert rect.metadata["plant_species"] == {"common_name": "Lettuce"}

    def test_a_constrained_plant_is_left_alone(self, canvas: CanvasView, qtbot: object) -> None:
        from open_garden_planner.core.constraints import AnchorRef
        from open_garden_planner.core.measure_snapper import AnchorType

        free = _plant(canvas, "Lettuce", 200.0)
        held, partner = _plant(canvas, "Lettuce", 600.0), _plant(canvas, "Lettuce", 900.0)
        canvas._canvas_scene.constraint_graph.add_constraint(
            AnchorRef(held.item_id, AnchorType.CENTER),
            AnchorRef(partner.item_id, AnchorType.CENTER), 300.0)
        panel = _panel(canvas)
        qtbot.addWidget(panel)
        panel._on_search()
        panel._replace_species_edit.setText("Spinach")
        panel._on_replace_species()
        assert free.metadata["plant_species"]["scientific_name"] == "Spinacia oleracea"
        for stuck in (held, partner):
            assert stuck.metadata["plant_species"]["scientific_name"] == "Lactuca sativa"

    def test_a_plant_on_a_locked_layer_is_skipped_and_reported(
        self, canvas: CanvasView, qtbot: object, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The agent's replace_species refuses a locked-layer plant; the panel skips it
        and says how many it skipped, with the constrained ones (package-2 review)."""
        from open_garden_planner.core.constraints import AnchorRef
        from open_garden_planner.core.measure_snapper import AnchorType
        from open_garden_planner.models.layer import Layer

        scene = canvas._canvas_scene
        free = _plant(canvas, "Lettuce", 200.0)
        held, partner = _plant(canvas, "Lettuce", 600.0), _plant(canvas, "Lettuce", 900.0)
        scene.constraint_graph.add_constraint(
            AnchorRef(held.item_id, AnchorType.CENTER),
            AnchorRef(partner.item_id, AnchorType.CENTER), 300.0)
        locked_layer = Layer(name="Locked")
        scene.add_layer(locked_layer)
        shut = _plant(canvas, "Lettuce", 1200.0)
        shut.layer_id = locked_layer.id
        locked_layer.locked = True
        said: list[str] = []
        monkeypatch.setattr(canvas, "set_status_message", said.append)
        panel = _panel(canvas)
        qtbot.addWidget(panel)
        panel._on_search()
        panel._replace_species_edit.setText("Spinach")
        panel._on_replace_species()
        assert free.metadata["plant_species"]["scientific_name"] == "Spinacia oleracea"
        assert shut.metadata["plant_species"]["scientific_name"] == "Lactuca sativa"
        assert said == ["Replaced the species of 1 plant(s) (skipped 2 with constraints "
                        "and 1 on locked layers)"]

    def test_plants_that_already_have_the_species_push_no_step(
        self, canvas: CanvasView, qtbot: object, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _plant(canvas, "Spinach")
        said: list[str] = []
        monkeypatch.setattr(canvas, "set_status_message", said.append)
        panel = _panel(canvas)
        qtbot.addWidget(panel)
        panel._on_search()
        panel._replace_species_edit.setText("Spinach")
        panel._on_replace_species()
        assert said == ["The matching plants already have that species"]
        assert canvas.command_manager.undo_depth == 0

    def test_replace_species_no_match_does_nothing(
        self, canvas: CanvasView, qtbot: object
    ) -> None:
        item = _make_rect(canvas, name="X")
        item._metadata = {"plant_species": {"common_name": "Tomato"}}

        panel = _panel(canvas)
        panel._name_edit.setText("NONEXISTENT")
        panel._on_search()
        panel._replace_species_edit.setText("Pepper")
        panel._on_replace_species()

        assert item._metadata["plant_species"]["common_name"] == "Tomato"
