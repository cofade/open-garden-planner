"""Shopping list aggregation service (US-12.6).

Walks the canvas + project state and produces a flat list of
``ShoppingListItem`` rows split into three categories:

* **Plants** — every placed plant, grouped by species, with a count and an
  averaged "current spread" size descriptor.
* **Seeds** — species placed in the plan that have no packet in the project's
  seed inventory ("seed gaps").
* **Materials** — soil amendments aggregated across deficient beds, replicating
  the cross-bed totals shown by :class:`AmendmentPlanDialog` (US-12.10c).

User-entered prices are kept on :class:`ProjectData` keyed by item ID and
reattached on every rebuild, so the dialog can edit them in place and save
them with the project.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from PyQt6.QtCore import QCoreApplication

from open_garden_planner.core import container_model as _container_model
from open_garden_planner.core.measurement_display import length_text
from open_garden_planner.core.measurements import calculate_area_and_perimeter
from open_garden_planner.core.object_types import ObjectType, is_bed_type, is_container_type
from open_garden_planner.core.unit_preference import Quantity, active_unit_system
from open_garden_planner.core.units import (
    CUBIC_METRES_PER_CUBIC_FOOT,
    SQUARE_METRES_PER_SQUARE_FOOT,
    LengthStyle,
    UnitSystem,
)
from open_garden_planner.models.amendment import Amendment
from open_garden_planner.models.plant_data import species_key
from open_garden_planner.models.shopping_list import (
    ShoppingListCategory,
    ShoppingListItem,
)
from open_garden_planner.services.soil_service import SoilService

if TYPE_CHECKING:
    from open_garden_planner.core.project import ProjectManager
    from open_garden_planner.ui.canvas.canvas_scene import CanvasScene


_PLANT_OBJECT_TYPES = (ObjectType.TREE, ObjectType.SHRUB, ObjectType.PERENNIAL)


def _tr(text: str) -> str:
    return QCoreApplication.translate("ShoppingListService", text)


def _active_language() -> str:
    """Return the active app language code (or "en" if settings unavailable).

    Delegates to the one shared resolver so this module, the task generator and
    the companion-set finder cannot disagree about the current UI language.
    """
    from open_garden_planner.config.settings import active_language

    return active_language()


@dataclass
class AggregatedAmendment:
    """Sum of one substance across all beds in the plan.

    Promoted out of :mod:`amendment_plan_dialog` so the shopping list and the
    plan dialog share the same totals.
    """

    amendment: Amendment
    total_g: float = 0.0
    bed_names: list[str] = field(default_factory=list)


def aggregate_amendments(
    scene: CanvasScene,
    soil_service: SoilService,
    enabled_ids: set[str] | None = None,
    prefer_organic: bool = True,
) -> list[AggregatedAmendment]:
    """Walk every bed in ``scene`` and group amendment recommendations by substance.

    Returns substances ordered by descending total grams (matches the existing
    Amendment Plan dialog ordering).

    ``enabled_ids`` and ``prefer_organic`` (US-12.11) are forwarded to
    :meth:`SoilService.calculate_amendments` so the user's library toggles in
    the Amendment Plan dialog change which substances populate the totals.
    """
    by_id: dict[str, AggregatedAmendment] = {}
    for item in scene.items():
        object_type = getattr(item, "object_type", None)
        if not is_bed_type(object_type):
            continue
        target_id = str(getattr(item, "item_id", ""))
        if not target_id:
            continue
        area = _bed_area_m2(item)
        if area <= 0.0:
            continue
        record = soil_service.get_effective_record(target_id)
        recs = SoilService.calculate_amendments(
            record,
            bed_area_m2=area,
            enabled_ids=enabled_ids,
            prefer_organic=prefer_organic,
        )
        if not recs:
            continue
        bed_name = str(getattr(item, "name", "") or _tr("Bed"))
        for rec in recs:
            slot = by_id.setdefault(
                rec.amendment.id, AggregatedAmendment(amendment=rec.amendment)
            )
            slot.total_g += rec.quantity_g
            if bed_name not in slot.bed_names:
                slot.bed_names.append(bed_name)
    return sorted(by_id.values(), key=lambda a: -a.total_g)


def _bed_area_m2(item: object) -> float:
    """Return bed area in m², or 0.0 if the item type isn't supported."""
    result = calculate_area_and_perimeter(item)  # type: ignore[arg-type]
    if result is None:
        return 0.0
    area_cm2, _ = result
    return area_cm2 / 10_000.0


class ShoppingListService:
    """Build a shopping list from the current scene + project state."""

    def __init__(
        self,
        scene: CanvasScene,
        soil_service: SoilService,
        project_manager: ProjectManager,
    ) -> None:
        self._scene = scene
        self._soil_service = soil_service
        self._project_manager = project_manager

    @property
    def project_manager(self) -> ProjectManager:
        """Read-only handle to the underlying project manager.

        The dialog needs this to check / toggle per-row owned-state without
        a second pm injection at the call site.
        """
        return self._project_manager

    @property
    def scene(self) -> CanvasScene:
        """The scene the list is built from (read-only; the dialog's operations use it)."""
        return self._scene

    @property
    def soil_service(self) -> SoilService:
        """The soil service the Materials rows are computed with (read-only)."""
        return self._soil_service

    # ── Public API ────────────────────────────────────────────────────────────

    def build(self) -> list[ShoppingListItem]:
        """Return a fresh list with saved prices reattached."""
        items: list[ShoppingListItem] = []
        items.extend(self._collect_plants())
        items.extend(self._collect_seed_gaps())
        items.extend(self._collect_materials())
        self._apply_saved_prices(items)
        return items

    # ── Aggregators ───────────────────────────────────────────────────────────

    def _collect_plants(self) -> list[ShoppingListItem]:
        """Group placed plant items by species and emit one row per species."""
        groups: dict[str, dict] = defaultdict(
            lambda: {"name": "", "count": 0, "spreads": [], "type_name": ""}
        )
        for item in self._scene.items():
            if getattr(item, "object_type", None) not in _PLANT_OBJECT_TYPES:
                continue
            metadata = getattr(item, "metadata", None) or {}
            plant_species = metadata.get("plant_species") or {}
            plant_instance = metadata.get("plant_instance") or {}

            species_id = species_key(plant_species)
            display_name = (
                plant_species.get("common_name")
                or plant_species.get("scientific_name")
                or getattr(item, "name", "")
                or _tr("Unknown plant")
            )
            spread = plant_instance.get("current_spread_cm") or plant_instance.get(
                "current_diameter_cm"
            )

            slot = groups[str(species_id)]
            slot["name"] = display_name
            slot["count"] += 1
            if isinstance(spread, (int, float)) and spread > 0:
                slot["spreads"].append(float(spread))
            slot["type_name"] = self._object_type_label(item.object_type)

        out: list[ShoppingListItem] = []
        for species_id, slot in sorted(groups.items(), key=lambda kv: kv[1]["name"].lower()):
            size = ""
            if slot["spreads"]:
                avg = sum(slot["spreads"]) / len(slot["spreads"])
                size = _tr("~{avg} spread").format(avg=length_text(avg, style=LengthStyle.PLANT_SIZE))
            out.append(
                ShoppingListItem(
                    id=f"plant:{species_id}",
                    category=ShoppingListCategory.PLANTS,
                    name=slot["name"],
                    quantity=float(slot["count"]),
                    unit=_tr("plants"),
                    size_descriptor=size,
                    notes=slot["type_name"],
                )
            )
        return out

    def _collect_seed_gaps(self) -> list[ShoppingListItem]:
        """Emit one packet-sized row per species placed on the canvas with no
        matching packet in the project seed inventory.

        Lookup is case-insensitive and trims whitespace so that a packet
        ``species_id="solanum lycopersicum"`` matches a plant
        ``scientific_name="Solanum lycopersicum"``.
        """
        placed_species: dict[str, str] = {}
        for item in self._scene.items():
            if getattr(item, "object_type", None) not in _PLANT_OBJECT_TYPES:
                continue
            metadata = getattr(item, "metadata", None) or {}
            plant_species = metadata.get("plant_species") or {}
            sid = species_key(plant_species)
            if sid == "_unknown":
                continue
            placed_species.setdefault(
                sid,
                plant_species.get("common_name")
                or plant_species.get("scientific_name")
                or sid,
            )

        owned_keys: set[str] = set()
        for packet in self._project_manager.seed_inventory:
            pkt_key = species_key({
                "scientific_name": str(packet.get("species_id") or ""),
                "common_name": str(packet.get("species_name") or ""),
            })
            if pkt_key != "_unknown":
                owned_keys.add(pkt_key)

        gaps = sorted(
            (sid, name)
            for sid, name in placed_species.items()
            if sid not in owned_keys
        )
        return [
            ShoppingListItem(
                id=f"seed:{sid}",
                category=ShoppingListCategory.SEEDS,
                name=name,
                quantity=1.0,
                unit=_tr("packet"),
                notes=_tr("Not in project seed inventory"),
            )
            for sid, name in gaps
        ]

    def _collect_materials(self) -> list[ShoppingListItem]:
        """Roll the cross-bed amendment totals, soil fill volume, and mulch area
        into shopping-list rows (issues #177 + original US-12.6).
        """
        out: list[ShoppingListItem] = []
        lang = _active_language()
        enabled = self._project_manager.enabled_amendments
        enabled_set = set(enabled) if enabled is not None else None
        for agg in aggregate_amendments(
            self._scene,
            self._soil_service,
            enabled_ids=enabled_set,
            prefer_organic=self._project_manager.prefer_organic,
        ):
            qty_g = round(agg.total_g, 1)
            # Auto-promote to kg once the row crosses 1 kg — easier to read
            # in the dialog and in CSV/PDF exports. Below threshold stays in g.
            # The unit suffix is part of the id (locale-stable: always "g"/"kg")
            # so a saved per-unit price never bleeds across a unit flip when
            # the underlying total moves above/below the threshold.
            if qty_g >= 1000.0:
                quantity = round(qty_g / 1000.0, 2)
                unit_id = "kg"
                unit_display = _tr("kg")
            else:
                quantity = qty_g
                unit_id = "g"
                unit_display = _tr("g")
            out.append(
                ShoppingListItem(
                    id=f"amendment:{agg.amendment.id}:{unit_id}",
                    category=ShoppingListCategory.MATERIALS,
                    name=agg.amendment.display_name(lang),
                    quantity=quantity,
                    unit=unit_display,
                    notes=", ".join(agg.bed_names),
                )
            )

        # Soil fill volume and mulch area aggregated across all beds (issue #177).
        # IDs are locale-stable aggregate keys so saved prices survive rebuilds.
        total_soil_m3 = 0.0
        total_mulch_m2 = 0.0
        for item in self._scene.items():
            object_type = getattr(item, "object_type", None)
            if not is_bed_type(object_type):
                continue
            area = _bed_area_m2(item)
            if area <= 0.0:
                continue
            if is_container_type(object_type):
                # Containers measure fill by height (litres); 1000 L = 1 m³.
                # Honours an explicit container_soil_volume_l override. No mulch.
                footprint_cm2 = area * 10_000.0  # m² → cm²
                litres = _container_model.effective_soil_volume_litres(
                    item.metadata,
                    footprint_cm2,
                )
                total_soil_m3 += litres / 1000.0
            else:
                depth_m = item.metadata.get("soil_depth_cm", 30) / 100.0
                total_soil_m3 += area * depth_m
                total_mulch_m2 += area

        # A soil fill is a VOLUME and mulch an AREA; each asks its own quantity
        # (#907). A Custom profile may mix them, so the length choice cannot
        # stand in for either.
        soil_imperial = (
            active_unit_system(Quantity.VOLUME) == UnitSystem.IMPERIAL
        )
        mulch_imperial = active_unit_system(Quantity.AREA) == UnitSystem.IMPERIAL
        if total_soil_m3 > 0:
            out.append(
                ShoppingListItem(
                    id="soil_fill:ft3" if soil_imperial else "soil_fill:m3",
                    category=ShoppingListCategory.MATERIALS,
                    name=_tr("Soil fill"),
                    quantity=round(total_soil_m3 / CUBIC_METRES_PER_CUBIC_FOOT, 2) if soil_imperial else round(total_soil_m3, 3),
                    unit=_tr("ft³") if soil_imperial else _tr("m³"),
                )
            )
        if total_mulch_m2 > 0:
            out.append(
                ShoppingListItem(
                    id="mulch:ft2" if mulch_imperial else "mulch:m2",
                    category=ShoppingListCategory.MATERIALS,
                    name=_tr("Mulch"),
                    quantity=round(total_mulch_m2 / SQUARE_METRES_PER_SQUARE_FOOT, 2) if mulch_imperial else round(total_mulch_m2, 2),
                    unit=_tr("ft²") if mulch_imperial else _tr("m²"),
                )
            )

        return out

    # ── Price persistence ─────────────────────────────────────────────────────

    def _apply_saved_prices(self, items: list[ShoppingListItem]) -> None:
        saved = self._project_manager.shopping_list_prices
        for item in items:
            price = saved.get(item.id)
            if price is not None:
                item.price_each = float(price)

    def update_price(self, item: ShoppingListItem, price: float | None) -> None:
        """Mutate ``item`` and persist the change to ``ProjectManager``.

        Zero is a real price and round-trips; only ``None`` clears the entry.
        """
        item.price_each = price
        prices = dict(self._project_manager.shopping_list_prices)
        if price is None:
            prices.pop(item.id, None)
        else:
            prices[item.id] = float(price)
        self._project_manager.set_shopping_list_prices(prices)

    def prune_stale_prices(self) -> None:
        """Drop price entries whose item ID is no longer in the current list.

        Called on project save (issue #178) to prevent indefinite growth of the
        prices dict when plants or amendments are removed from the canvas.
        Only marks the project dirty if stale keys were actually found.
        """
        current_ids = {item.id for item in self.build()}
        # Changing display units hides an alternative price, not its material.
        # Keep both native price records until the material itself disappears.
        for identities in ({"soil_fill:m3", "soil_fill:ft3"}, {"mulch:m2", "mulch:ft2"}):
            if current_ids & identities:
                current_ids.update(identities)
        saved = self._project_manager.shopping_list_prices
        stale = saved.keys() - current_ids
        if stale:
            self._project_manager.set_shopping_list_prices(
                {k: v for k, v in saved.items() if k in current_ids}
            )

    # ── Helpers ───────────────────────────────────────────────────────────────

    @staticmethod
    def _object_type_label(object_type: ObjectType) -> str:
        from open_garden_planner.core.object_types import get_translated_display_name

        return get_translated_display_name(object_type)


__all__ = [
    "AggregatedAmendment",
    "ShoppingListService",
    "aggregate_amendments",
]
