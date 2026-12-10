"""What each bundled example plan is meant to be, written down a second time.

The generator (``scripts/example_plans/``) authors the plans; this table states, by hand
and independently of it, the facts a test holds each shipped plan to. Every rule that
applies to all examples is parametrised over ``SPECS``, and ``tests/unit/test_example_specs.py``
requires that the table, the shipped files and the generator name the same plans: a new
plan cannot ship without a row here, and a row cannot stand for a plan that is gone.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time

#: The name of the stored orbit every example ships with, in English.
ORBIT = "Garden orbit"
#: The hint layer's name, by plan language.
HINTS = {"": "Hints", "de": "Hinweise", "es": "Indicaciones"}
#: The time zones an example may name. All share Central European Time: the app's clock
#: and a tour's time range read the computer's zone, and the plan's own zone is not read
#: (#945), so a garden in another zone would show shifted times on the owner's machine.
CENTRAL_EUROPEAN_ZONES = frozenset({"Europe/Berlin", "Europe/Madrid", "Europe/Vienna"})

#: Sun elevation above the horizon at the showcase moment, in degrees, and the half of the
#: sky the sun stands in (``None``: either). A plan never opens after sunset: the 2D canvas
#: would show its night overlay (FR-EXAMPLE-08).
LIGHT = {
    "day": (30.0, 90.0, None),
    "morning": (15.0, 45.0, "east"),
    "afternoon": (12.0, 45.0, "west"),
    "golden": (2.0, 12.0, "west"),
}


@dataclass(frozen=True)
class ExampleSpec:
    order: int                              # place in the gallery, 1 first
    reference: str                          # the showcase date
    light: str                              # a key of LIGHT
    place: tuple[float, float]              # latitude, longitude
    #: The audited climate snapshot of this place (#1218), copied by hand from the
    #: Open-Meteo ERA5 values the generator writes: elevation (m), USDA hardiness zone,
    #: last spring frost and first fall frost (None for a frost-free site).
    elevation_m: int
    hardiness_zone: str
    last_spring_frost: str | None
    first_fall_frost: str | None
    plants: int                             # items that are plants
    hint: bool = True                       # a hint text on its own layer
    harvests: tuple[int, int] = (3, 8)      # how many plants carry a harvest history
    woody_harvests: int = 0                 # ... of which trees and shrubs
    paths: bool = True                      # has at least one path
    more_tours: tuple[str, ...] = ()        # stored tours beside the orbit, in English
    orbit_turns: float = 1.0                # the stored orbit's part or whole turns
    orbit_target: tuple[float, float] | None = None   # what it circles; None: the plan's centre
    north_angle_deg: float = 0.0
    #: The warnings the plan opens with, by diagnostic kind (the sun diagnostics, which
    #: only say that Hours of Sun was not run yet, are left out). Empty: it opens clean.
    warnings: tuple[tuple[str, int], ...] = ()

    @property
    def tours(self) -> tuple[str, ...]:
        return (ORBIT, *self.more_tours)

    @property
    def day(self) -> date:
        return date.fromisoformat(self.reference)


SPECS: dict[str, ExampleSpec] = {
    "family-garden": ExampleSpec(1, "2026-06-21", "day", (52.52, 13.405), 37, "8a", "04-17", "11-18",
                                 plants=61, hint=False,
                                 # six trees whose grown crowns will meet, a shrub border planted
                                 # 70 cm apart, snug vegetable rows: reported, not hidden (#786)
                                 warnings=(("spacing_overlap", 22),),
                                 woody_harvests=1),
    "food-forest": ExampleSpec(10, "2026-09-21", "day", (50.7374, 7.0982), 64, "8b", "04-09", "11-20",
                               plants=124,
                               # the apple guild's open nitrogen-fixer role is the lesson
                               warnings=(("guild_role_missing", 1),),
                               woody_harvests=3),
    "raised-bed": ExampleSpec(12, "2026-09-21", "day", (52.52, 13.405), 37, "8a", "04-17", "11-18",
                              plants=174),
    "balcony": ExampleSpec(13, "2026-09-21", "day", (47.999, 7.8421), 272, "8b", "04-17", "11-16",
                           plants=14, paths=False),
    "allotment": ExampleSpec(9, "2026-07-18", "morning", (51.3397, 12.3731), 115, "8a", "04-17",
                             "11-20", plants=216, woody_harvests=4),
    "cottage-garden": ExampleSpec(6, "2026-06-20", "day", (49.8988, 10.9028), 240, "8a", "04-24",
                                  "11-09", plants=123, woody_harvests=1, paths=False),
    "terraced-house-garden": ExampleSpec(8, "2026-06-21", "afternoon", (50.9375, 6.9603), 55, "8b",
                                         "04-09", "11-21", plants=23,
                                         more_tours=("Shadows over the day",), orbit_turns=0.5,
                                         orbit_target=(300.0, 700.0),
                                         north_angle_deg=35.0),
    "roof-terrace": ExampleSpec(11, "2026-07-12", "day", (48.2082, 16.3738), 179, "8b", "04-06",
                                "11-18", plants=34, paths=False),
    "spring-garden": ExampleSpec(7, "2026-04-18", "day", (49.3988, 8.6724), 113, "8b", "04-10",
                                 "11-18", plants=191,
                                 woody_harvests=1, more_tours=("A year in the garden",)),
    "wildlife-garden": ExampleSpec(3, "2026-06-14", "morning", (53.2464, 10.4115), 16, "8a", "04-25",
                                   "11-18", plants=118),
    "mediterranean-courtyard": ExampleSpec(2, "2026-06-21", "golden", (39.4699, -0.3763), 17, "10a",
                                           None, None, plants=23, paths=False, orbit_turns=0.5),
    "modern-garden": ExampleSpec(5, "2026-08-15", "golden", (48.1351, 11.582), 521, "7b", "04-20",
                                 "11-16", plants=22,
                                 harvests=(0, 0), more_tours=("Evening into night",),
                                 orbit_turns=0.5),
    "japanese-garden": ExampleSpec(4, "2026-10-20", "afternoon", (51.2277, 6.7735), 42, "8b",
                                   "04-09", "11-21", plants=30,
                                   harvests=(0, 0)),
}

#: A plant's common name that is the same word in English and in the plan's language.
COGNATES = {
    "de": frozenset({"Aster", "Dill", "Kohlrabi", "Magnolia", "Oregano", "Rhododendron", "Rose",
                     "Zucchini"}),
    "es": frozenset({"Cosmos", "Magnolia", "Petunia", "Zinnia"}),
}


def showcase_utc(spec: ExampleSpec, utc_time: str) -> datetime:
    """The showcase moment as an instant: the sidecar's UTC time on the reference date."""
    return datetime.combine(spec.day, time.fromisoformat(utc_time), tzinfo=UTC)
