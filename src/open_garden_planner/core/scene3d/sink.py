"""The engine boundary: ``EngineSink`` and its recording double (L1.1, ADR-059).

Everything the 3D pipeline tells a renderer goes through the eleven methods of
``EngineSink`` (ten since L1.1; ``set_selection`` since L1.8). L1.2 implements it with Qt Quick 3D (``ui/view3d/quick3d/``);
``RecordingSink`` implements it with a list and a dict, so builders and the
sync logic are tested with no GPU — and, on the NO-GO path of ADR-048, a Qt 3D
sink could be written against the same protocol.

Protocol rules (``RecordingSink`` raises ``SinkProtocolError`` on each breach):

- every call but ``clear()`` happens between ``begin()`` and ``commit()``;
  ``begin`` does not nest;
- ``clear()`` is legal at ANY time — inside an open transaction (it aborts it),
  outside one, on an empty sink. After it the engine holds nothing: no items, no
  sun, no ground, no selection ring, no open transaction. It is the one verb recovery needs
  (``SceneSync.reset``): without it "tear the scene down" could not be said
  through the protocol;
- ``add`` takes an id the sink does not hold; ``remove``, ``update_transform``,
  ``update_material`` and ``replace_geometry`` take one it does;
- ``parts`` is a sequence of ``MeshPart`` (possibly empty: an item without a
  solid is still an item — its transform and material stay addressable).

A sink poses a part with ``frame.engine_pose(transform)`` and maps its mesh with
``frame.scene_to_engine_points`` — once. A part with ``tinted=True`` is
multiplied with ``material.tint_linear()``.

SELECTION (L1.8, ADR-060) is not an item and touches none: ``set_selection``
hands the sink ONE mesh, already in the scene frame (``selection.Selection``),
and the sink shows it in one Model it keeps — a selection change is never an
``add``, a ``remove``, a ``replace_geometry``, an ``update_transform`` or an
``update_material``.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import TYPE_CHECKING, NamedTuple, Protocol, runtime_checkable

from ..shadow_geometry import MIN_SUN_ELEVATION_DEG
from ..solar import scene_azimuth
from ..surroundings import Surroundings
from .frame import sun_direction_scene
from .ground import GroundTile
from .mesh import MeshPart, surface_pieces
from .record import Material, Transform
from .selection import EMPTY_SELECTION, Selection

if TYPE_CHECKING:
    from ..lunar import LunarPosition
    from ..solar import SolarPosition


@dataclass(frozen=True, slots=True)
class MoonState:
    """Where the moon is, and how much of it is lit (#806) — ``core/lunar``'s answer,
    carried beside the sun it belongs to (``SunState.moon``).

    ``elevation_deg``: topocentric geometric elevation. ``azimuth_deg``: COMPASS
    bearing, like the sun's — the plan frame's bearing is ``SunState``'s one rule
    (``scene_azimuth`` with the sun's ``north_angle_deg``), never a second one.
    ``illuminated_fraction``: 0 (new) .. 1 (full). ``angular_radius_deg``: the disc's
    apparent radius. ``local_sidereal_deg`` and ``latitude_deg``: where the stars
    stand — the night sky turns with the sidereal time about the pole at the place's
    latitude."""

    elevation_deg: float
    azimuth_deg: float
    illuminated_fraction: float
    angular_radius_deg: float = 0.259
    local_sidereal_deg: float = 0.0
    latitude_deg: float = 52.0

    def __post_init__(self) -> None:
        values = (self.elevation_deg, self.azimuth_deg, self.illuminated_fraction,
                  self.angular_radius_deg, self.local_sidereal_deg, self.latitude_deg)
        if not all(math.isfinite(value) for value in values):
            raise ValueError(f"MoonState needs finite values, got {self!r}")
        if not 0.0 <= self.illuminated_fraction <= 1.0:
            raise ValueError(f"illuminated_fraction must lie in [0, 1], got {self!r}")

    @classmethod
    def from_lunar_position(cls, position: LunarPosition, latitude_deg: float) -> MoonState:
        """From ``core.lunar.lunar_position(...)`` — the only source of moon angles."""
        return cls(position.elevation_deg, position.azimuth_deg, position.illuminated_fraction,
                   position.angular_radius_deg, position.local_sidereal_deg, latitude_deg)

    @property
    def is_up(self) -> bool:
        """True while the moon's centre is above the horizon."""
        return self.elevation_deg > 0.0


@dataclass(frozen=True, slots=True)
class SunState:
    """Where the sun is — the composited state the engine is given.

    ``elevation_deg``: geometric elevation above the horizon. ``azimuth_deg``:
    **compass** bearing, clockwise from true north (the value ``core/solar``
    produces, and the one the living look's dew/dawn maths and the published
    render metadata read). ``north_angle_deg``: the plan's north orientation
    (#663), so :attr:`scene_azimuth_deg` is the bearing in the plan frame the
    light, sky and dome use. ``light_travel_scene`` is built from that scene
    bearing (ADR-037: light = −sun vector); the direction is never art-directed.
    """

    elevation_deg: float
    azimuth_deg: float
    north_angle_deg: float = 0.0
    #: #806: the moon of the same instant and place — None where there is no place
    #: (no ephemeris, no moon: a night without a place has no moonlight).
    moon: MoonState | None = None

    def __post_init__(self) -> None:
        if not (
            math.isfinite(self.elevation_deg)
            and math.isfinite(self.azimuth_deg)
            and math.isfinite(self.north_angle_deg)
        ):
            raise ValueError(f"SunState needs finite angles, got {self!r}")

    @classmethod
    def from_solar_position(
        cls, position: SolarPosition, north_angle_deg: float = 0.0,
        moon: MoonState | None = None,
    ) -> SunState:
        """From ``core.solar.solar_position(...)`` — the only source of sun angles."""
        return cls(position.elevation_deg, position.azimuth_deg, north_angle_deg, moon)

    @classmethod
    def at_place(cls, latitude_deg: float, longitude_deg: float, when_utc: datetime,
                 north_angle_deg: float = 0.0) -> SunState:
        """The sun AND the moon of a place at a UTC instant (#806): ``core/solar`` and
        ``core/lunar``. The one constructor the 3D view and the Beauty Board use, so a
        night is lit by the moon of its own date wherever a sun is computed."""
        from ..lunar import lunar_position
        from ..solar import solar_position

        moon = MoonState.from_lunar_position(
            lunar_position(latitude_deg, longitude_deg, when_utc), latitude_deg)
        return cls.from_solar_position(
            solar_position(latitude_deg, longitude_deg, when_utc), north_angle_deg, moon)

    @property
    def scene_azimuth_deg(self) -> float:
        """The compass bearing in the plan frame (#663): ``scene_azimuth``."""
        return scene_azimuth(self.azimuth_deg, self.north_angle_deg)

    @property
    def direction_scene(self) -> tuple[float, float, float]:
        """Unit vector pointing AT the sun, scene frame (E, N, up)."""
        return sun_direction_scene(self.elevation_deg, self.scene_azimuth_deg)

    @property
    def moon_direction_scene(self) -> tuple[float, float, float] | None:
        """Unit vector pointing AT the moon, scene frame (E, N, up) — its compass bearing
        through the sun's own ``scene_azimuth`` rule (#663, #806) — or None without one."""
        if self.moon is None:
            return None
        return sun_direction_scene(self.moon.elevation_deg,
                                   scene_azimuth(self.moon.azimuth_deg, self.north_angle_deg))

    @property
    def light_travel_scene(self) -> tuple[float, float, float]:
        """Unit vector the sunlight travels along (away from the sun), scene frame."""
        east, north, up = self.direction_scene
        return (-east, -north, -up)

    @property
    def is_up(self) -> bool:
        """False below the 2D overlay's night threshold (``MIN_SUN_ELEVATION_DEG``)."""
        return self.elevation_deg >= MIN_SUN_ELEVATION_DEG


@dataclass(frozen=True, slots=True)
class GroundSpec:
    """The plan's ground: the canvas rectangle from scene (0, 0) to
    (``width_cm`` east, ``depth_cm`` north), and what is painted on it.

    ``tiles`` (L1.5, ``core/scene3d/ground.py``): the baked surface, as the
    COMPLETE set of its tiles — every flat item of the plan painted as the 2D
    canvas paints it, bare ground in the meadow's albedo. Empty: bare ground
    all over. A sink compares the tiles with those it already shows
    (``ground.changed_tiles``) and uploads only the ones that differ; a tile
    that was not re-baked is the same object as before, so that comparison is
    free. ``SceneSync`` fills them in from its ground baker; a caller without
    one passes the rectangle alone.
    """

    width_cm: float
    depth_cm: float
    tiles: tuple[GroundTile, ...] = ()
    #: The rectangle is the plan's zero plane. Its exterior lies below it (ADR-093).
    surroundings: Surroundings = Surroundings()

    def __post_init__(self) -> None:
        for name, value in (("width_cm", self.width_cm), ("depth_cm", self.depth_cm)):
            if not math.isfinite(value) or value <= 0.0:
                raise ValueError(f"GroundSpec.{name} must be a positive length, got {value!r}")
        if not isinstance(self.tiles, tuple) or not all(
                isinstance(tile, GroundTile) for tile in self.tiles):
            raise TypeError("GroundSpec.tiles is a tuple of GroundTile")
        if len({tile.key for tile in self.tiles}) != len(self.tiles):
            raise ValueError("GroundSpec.tiles holds two tiles for one place in the grid")

    @property
    def plan(self) -> GroundSpec:
        """The rectangle alone — this ground without its tiles."""
        return self if not self.tiles else replace(self, tiles=())


def model_reuse_key(part: MeshPart) -> tuple[str, str, bool, bool]:
    """What a Model is fixed to for life, so a new piece may take an old Model only when
    it is equal (#531): its part component (kind), its surface look (#803), ground
    detail (never picked) and whether it shows the item's fill picture.

    ONE rule, here in the core, because both sinks need it: the Qt Quick 3D sink to
    decide which Models to reuse, and ``RecordingSink`` to answer the same
    ``items_retired`` question without Models (#1014)."""
    return (part.material_kind, part.surface, part.ground_detail, part.fill_texture)


def model_reuse_keys(part: MeshPart) -> tuple[tuple[str, str, bool, bool], ...]:
    """The reuse keys of the Models ``part`` makes, once each per non-empty piece.

    The Qt Quick 3D sink draws ``surface_pieces(part)`` (one Model per surface,
    #803) and skips a piece whose mesh is empty. The retirement question is about
    THOSE Models, so every sink must count the same pieces: a multi-surface part
    is keyed per surface run, not by its empty ``surface`` field (#1014 review).
    """
    return tuple(
        model_reuse_key(piece)
        for piece in surface_pieces(part)
        if piece.mesh.triangle_count > 0
    )


@runtime_checkable
class EngineSink(Protocol):
    """What a renderer must implement to show the plan (module docstring)."""

    #: Items that lost at least one Model — the ONE release signal (#531, #1014).
    #: A regrowth that reloads every part's Model in place adds nothing; a remove,
    #: a clear and a replacement that leaves an old piece untaken add one per item.
    #: The workspace counts its jumps to know when to ask the engine to release the
    #: graphics state of the Models it destroyed.
    items_retired: int

    def begin(self) -> None:
        """Open a transaction; every other call happens inside one."""

    def commit(self) -> None:
        """Close the transaction: the engine may now show the new state."""

    def add(self, item_id: str, parts: Sequence[MeshPart], transform: Transform,
            material: Material) -> None:
        """A new item: its mesh parts (possibly none), pose and material."""

    def remove(self, item_id: str) -> None:
        """Forget an item and release what it held."""

    def update_transform(self, item_id: str, transform: Transform) -> None:
        """Re-pose an item; its meshes are untouched."""

    def update_material(self, item_id: str, material: Material) -> None:
        """Re-colour an item's tinted parts; its meshes are untouched."""

    def replace_geometry(self, item_id: str, parts: Sequence[MeshPart]) -> None:
        """New mesh parts for an item; pose and material stay as they are."""

    def set_sun(self, sun: SunState) -> None:
        """The sun moved (or rose, or set)."""

    def set_ground(self, ground: GroundSpec) -> None:
        """The plan's ground changed."""

    def set_selection(self, selection: Selection) -> None:
        """What is selected changed, or a selected item's outline did: draw this
        ring mesh (scene frame) and no other; an empty selection draws none."""

    def clear(self) -> None:
        """Hold nothing: drop every item, the sun, the ground and the selection
        ring, and abort an open transaction. Legal at any time, also on an empty sink."""


class SinkProtocolError(RuntimeError):
    """A call the ``EngineSink`` protocol forbids."""


class SinkCall(NamedTuple):
    """One recorded call: its name, the item it was about (or None), its other arguments."""

    op: str
    item_id: str | None
    args: tuple[object, ...]


@dataclass(frozen=True, slots=True)
class SinkItem:
    """What the engine holds for one item."""

    parts: tuple[MeshPart, ...]
    transform: Transform
    material: Material


@dataclass(frozen=True, slots=True)
class SinkState:
    """What the engine would hold now — comparable: two sinks that were driven
    differently but hold the same scene have equal states (item order is not
    part of it: the depth buffer sorts solids)."""

    items: dict[str, SinkItem]
    sun: SunState | None
    ground: GroundSpec | None
    #: The selection ring last handed over (L1.8); the empty one when there is none.
    selection: Selection = EMPTY_SELECTION


def _checked(parts: Sequence[MeshPart]) -> tuple[MeshPart, ...]:
    result = tuple(parts)
    if not all(isinstance(part, MeshPart) for part in result):
        raise SinkProtocolError(f"parts must be MeshPart objects, got {result!r:.120}")
    return result


class RecordingSink:
    """An ``EngineSink`` that records every call and enforces the protocol.

    ``calls`` is the ordered log (``ops()`` for a compact view); ``state()`` /
    ``item()`` / ``item_ids()`` / ``sun`` / ``ground`` answer "what would the
    engine hold now?". A refused call raises and is NOT recorded. ``clear()`` is
    the protocol's own "hold nothing" and is recorded like any call.
    """

    def __init__(self) -> None:
        self.calls: list[SinkCall] = []
        self.transactions = 0
        self.items_retired = 0
        self._items: dict[str, SinkItem] = {}
        self._sun: SunState | None = None
        self._ground: GroundSpec | None = None
        self._selection: Selection = EMPTY_SELECTION
        self._open = False

    # ── what the engine would hold ──────────────────────────────────────────

    @property
    def in_transaction(self) -> bool:
        return self._open

    @property
    def sun(self) -> SunState | None:
        return self._sun

    @property
    def ground(self) -> GroundSpec | None:
        return self._ground

    @property
    def selection(self) -> Selection:
        return self._selection

    def item_ids(self) -> tuple[str, ...]:
        return tuple(self._items)

    def item(self, item_id: str) -> SinkItem:
        return self._items[item_id]

    def state(self) -> SinkState:
        return SinkState(dict(self._items), self._sun, self._ground, self._selection)

    def ops(self) -> list[tuple[str, str | None]]:
        """The call log as ``(name, item_id)`` pairs."""
        return [(call.op, call.item_id) for call in self.calls]

    def clear_calls(self) -> None:
        """Forget the log, keep the state (tests look at one step at a time)."""
        self.calls.clear()

    def reset(self) -> None:
        """``clear()`` plus an empty call log and a zeroed transaction count.

        Kept for tests written before ``clear()`` was part of the protocol
        (fix round 1); it is a convenience of this double, not a protocol method —
        code that drives a sink calls ``clear()``.
        """
        self.clear()
        self.calls.clear()
        self.transactions = 0

    # ── EngineSink ──────────────────────────────────────────────────────────

    def begin(self) -> None:
        if self._open:
            raise SinkProtocolError("begin(): a transaction is already open")
        self._open = True
        self.calls.append(SinkCall("begin", None, ()))

    def commit(self) -> None:
        self._require_open("commit")
        self._open = False
        self.transactions += 1
        self.calls.append(SinkCall("commit", None, ()))

    def add(self, item_id: str, parts: Sequence[MeshPart], transform: Transform,
            material: Material) -> None:
        self._require_open("add")
        if item_id in self._items:
            raise SinkProtocolError(f"add(): item {item_id!r} is already in the sink")
        checked = _checked(parts)
        self._items[item_id] = SinkItem(checked, transform, material)
        self.calls.append(SinkCall("add", item_id, (checked, transform, material)))

    def remove(self, item_id: str) -> None:
        held = self._require_known("remove", item_id)
        if any(model_reuse_keys(part) for part in held.parts):
            self.items_retired += 1
        del self._items[item_id]
        self.calls.append(SinkCall("remove", item_id, ()))

    def update_transform(self, item_id: str, transform: Transform) -> None:
        held = self._require_known("update_transform", item_id)
        self._items[item_id] = SinkItem(held.parts, transform, held.material)
        self.calls.append(SinkCall("update_transform", item_id, (transform,)))

    def update_material(self, item_id: str, material: Material) -> None:
        held = self._require_known("update_material", item_id)
        self._items[item_id] = SinkItem(held.parts, held.transform, material)
        self.calls.append(SinkCall("update_material", item_id, (material,)))

    def replace_geometry(self, item_id: str, parts: Sequence[MeshPart]) -> None:
        held = self._require_known("replace_geometry", item_id)
        checked = _checked(parts)
        # The same reuse rule the Qt Quick 3D sink applies to its Models (#531),
        # over the same pieces it draws (#803/#1014): a new piece takes an old
        # Model only when its key is equal. A piece nothing takes is a destroyed
        # Model; the item then counts once.
        spare = Counter(
            key for part in held.parts for key in model_reuse_keys(part)
        )
        for part in checked:
            for key in model_reuse_keys(part):
                if spare[key]:
                    spare[key] -= 1
        if any(spare.values()):
            self.items_retired += 1
        self._items[item_id] = SinkItem(checked, held.transform, held.material)
        self.calls.append(SinkCall("replace_geometry", item_id, (checked,)))

    def set_sun(self, sun: SunState) -> None:
        self._require_open("set_sun")
        self._sun = sun
        self.calls.append(SinkCall("set_sun", None, (sun,)))

    def set_ground(self, ground: GroundSpec) -> None:
        self._require_open("set_ground")
        self._ground = ground
        self.calls.append(SinkCall("set_ground", None, (ground,)))

    def set_selection(self, selection: Selection) -> None:
        self._require_open("set_selection")
        if not isinstance(selection, Selection):
            raise SinkProtocolError(f"set_selection() takes a Selection, got {selection!r:.80}")
        self._selection = selection
        self.calls.append(SinkCall("set_selection", None, (selection,)))

    def clear(self) -> None:
        self.items_retired += sum(
            1 for held in self._items.values()
            if any(model_reuse_keys(part) for part in held.parts)
        )
        self._items.clear()
        self._sun = None
        self._ground = None
        self._selection = EMPTY_SELECTION
        self._open = False
        self.calls.append(SinkCall("clear", None, ()))

    # ── protocol checks ─────────────────────────────────────────────────────

    def _require_open(self, op: str) -> None:
        if not self._open:
            raise SinkProtocolError(f"{op}() called outside begin()/commit()")

    def _require_known(self, op: str, item_id: str) -> SinkItem:
        self._require_open(op)
        held = self._items.get(item_id)
        if held is None:
            raise SinkProtocolError(f"{op}(): unknown item {item_id!r}")
        return held
