"""Soil test data model (US-12.10a).

Records per-bed (or project-wide default) soil tests using the Rapitest
categorical scale, with optional ppm values for lab-mode entries.

Kit scale: ONE table per nutrient, :data:`KIT_LEVEL_SCALES` (#1191). N, P and K share
0=Depleted, 1=Deficient, 2=Adequate, 3=Sufficient, 4=Surplus (the printed Rapitest
chart's last column reads "Surplus / Sufficient"; the app keeps the two steps apart).
Ca/Mg/S are not on the Rapitest chart; they keep 0=Low, 1=Medium, 2=High. The dialog's
entry and target combos, the trend sparkline bounds and the Agent API's range check read
that table; the label names sit in the dialog and are drift-tested against it.

Storage: serialised under top-level ``soil_tests`` key in the .ogp file as
``{target_id: SoilTestHistory.to_dict()}`` where ``target_id`` is a bed UUID
or the literal string ``"global"`` for the project-wide default.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any


@dataclass
class SoilTestRecord:
    """A single soil test entry.

    Categorical fields (n_level/p_level/k_level/ca_level/mg_level/s_level)
    use the Rapitest kit scale; the optional ``*_ppm`` companions hold raw
    lab-report values when the test was entered in Lab mode. Conversion
    between the two is left to a later sub-story (US-12.10c).
    """

    date: str = ""                       # ISO 8601, e.g. "2026-04-25"
    ph: float | None = None
    # Rapitest categorical levels
    n_level: int | None = None           # 0–4
    p_level: int | None = None           # 0–4
    k_level: int | None = None           # 0–4
    ca_level: int | None = None          # 0–2
    mg_level: int | None = None          # 0–2
    s_level: int | None = None           # 0–2
    # Optional lab-mode parts-per-million readings
    n_ppm: float | None = None
    p_ppm: float | None = None
    k_ppm: float | None = None
    ca_ppm: float | None = None
    mg_ppm: float | None = None
    s_ppm: float | None = None
    notes: str = ""
    # Entry mode the dialog was in when the user saved this record. Persisted
    # so the dialog defaults back to the same mode on the next open even when
    # the user left the ppm fields at zero (US-12.10/F5). ``from_dict`` gives a
    # record saved before this field existed (no ``mode`` key) "lab" when it holds
    # ppm and "kit" otherwise, so nothing else infers the mode from ppm (#1190).
    mode: str = "kit"  # "kit" | "lab"
    # Soil texture / structural condition (US-12.11). Drives structural
    # amendment recommendations (sand/perlite/vermiculite/diatomaceous earth).
    # None = unknown, no structural picks.
    soil_texture: str | None = None  # "sandy" | "loamy" | "clayey" | "compacted"
    id: str = field(default_factory=lambda: str(uuid.uuid4()))

    def to_dict(self) -> dict[str, Any]:
        """Convert to JSON-serialisable dict, omitting None / empty optionals."""
        d: dict[str, Any] = {"id": self.id, "date": self.date}
        for key in (
            "ph",
            "n_level", "p_level", "k_level",
            "ca_level", "mg_level", "s_level",
            "n_ppm", "p_ppm", "k_ppm",
            "ca_ppm", "mg_ppm", "s_ppm",
        ):
            value = getattr(self, key)
            if value is not None:
                d[key] = value
        if self.notes:
            d["notes"] = self.notes
        # Only emit non-default mode to keep diffs minimal for legacy records.
        # A kit record that holds ppm must say so, or ``from_dict`` would read it as a
        # pre-``mode`` laboratory record (#1190).
        if self.mode and (
            self.mode != "kit" or any(getattr(self, key) is not None for key in LAB_PPM_KEYS)
        ):
            d["mode"] = self.mode
        if self.soil_texture is not None:
            d["soil_texture"] = self.soil_texture
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SoilTestRecord:
        """Deserialise from dict (forgiving — missing fields default to None/'')."""
        return cls(
            id=data.get("id", str(uuid.uuid4())),
            date=data.get("date", ""),
            ph=data.get("ph"),
            n_level=data.get("n_level"),
            p_level=data.get("p_level"),
            k_level=data.get("k_level"),
            ca_level=data.get("ca_level"),
            mg_level=data.get("mg_level"),
            s_level=data.get("s_level"),
            n_ppm=data.get("n_ppm"),
            p_ppm=data.get("p_ppm"),
            k_ppm=data.get("k_ppm"),
            ca_ppm=data.get("ca_ppm"),
            mg_ppm=data.get("mg_ppm"),
            s_ppm=data.get("s_ppm"),
            notes=data.get("notes", ""),
            mode=_stored_mode(data),
            soil_texture=data.get("soil_texture"),
        )


def _stored_mode(data: dict[str, Any]) -> str:
    """The entry mode of a stored record; the ppm fallback is for legacy records only.

    A record with a ``mode`` key says what it is, whatever else it carries (#1190). A
    record from before the key existed is a laboratory record exactly when it holds ppm.
    """
    if data.get("mode") in ("kit", "lab"):
        return str(data["mode"])
    if "mode" in data and data["mode"] is not None:
        return "kit"
    return "lab" if any(data.get(key) is not None for key in LAB_PPM_KEYS) else "kit"


@dataclass
class SoilTestHistory:
    """All soil tests recorded for one target (a bed UUID or ``"global"``)."""

    target_id: str
    records: list[SoilTestRecord] = field(default_factory=list)

    @property
    def latest(self) -> SoilTestRecord | None:
        """Return the most recently dated record, or None if empty.

        When two records share the same ISO date, the *most-recently-appended*
        one wins (US-12.10/F2.10a). ``max(records, key=date)`` would otherwise
        return the first-encountered tie, which is the older append — making
        a freshly-saved Lab-mode record invisible to the dialog reopen flow
        when a Kit record exists on the same day.
        """
        if not self.records:
            return None
        max_date = max(r.date for r in self.records)
        for r in reversed(self.records):
            if r.date == max_date:
                return r
        return None  # unreachable: max_date came from self.records

    def to_dict(self) -> dict[str, Any]:
        """Convert to JSON-serialisable dict."""
        return {
            "target_id": self.target_id,
            "records": [r.to_dict() for r in self.records],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SoilTestHistory:
        """Deserialise from dict."""
        return cls(
            target_id=data.get("target_id", ""),
            records=[SoilTestRecord.from_dict(r) for r in data.get("records", [])],
        )


#: The laboratory (ppm) readings a record stores, in the order the Soil Test
#: dialog's lab panel shows them: ``(nutrient, SoilTestRecord field)``. The dialog
#: and the Agent API's lab tools read this ONE table, so a seventh lab nutrient
#: cannot reach the record through one path and not the other (drift-tested).
LAB_PPM_FIELDS: tuple[tuple[str, str], ...] = (
    ("n", "n_ppm"),
    ("p", "p_ppm"),
    ("k", "k_ppm"),
    ("ca", "ca_ppm"),
    ("mg", "mg_ppm"),
    ("s", "s_ppm"),
)

#: Every laboratory reading field, in panel order.
LAB_PPM_KEYS: tuple[str, ...] = tuple(field for _nutrient, field in LAB_PPM_FIELDS)

#: The ppm range the dialog's spin boxes and the Agent API's builder accept,
#: inclusive. The dialog's 0.0 is its "not entered" sentinel (an agent may store a
#: measured 0).
LAB_PPM_RANGE: tuple[float, float] = (0.0, 100000.0)

#: The pH range the dialog's spin box and both soil builders accept, inclusive.
#: The dialog's 0.0 is its "not entered" sentinel.
SOIL_PH_RANGE: tuple[float, float] = (0.0, 14.0)


#: The kit level scale per nutrient: ``(lowest, highest)`` stored level, inclusive
#: (#1191). The ONE table the dialog's entry and target combos, the trend sparkline bounds and
#: the Agent API's range check read (the dialog's label names are drift-tested against it). A stored level is
#: shown as ``"<level> – <label>"`` so ``N1`` is explainable.
KIT_LEVEL_SCALES: dict[str, tuple[int, int]] = {
    "n": (0, 4),
    "p": (0, 4),
    "k": (0, 4),
    "ca": (0, 2),
    "mg": (0, 2),
    "s": (0, 2),
}
