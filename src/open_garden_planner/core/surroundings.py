"""Ground outside the plan. All heights on the plan stay deck-relative (ADR-093)."""

from __future__ import annotations

from dataclasses import dataclass

MAX_ELEVATION_CM = 10_000
_COLORS = {"meadow": "#a6ae80", "paved": "#a6a7a5", "gravel": "#b69b79"}


@dataclass(frozen=True)
class Surroundings:
    """The material at street level and the distance down to it from the plot."""

    kind: str = "meadow"
    elevation_cm: float = 0.0

    def __post_init__(self) -> None:
        if not isinstance(self.kind, str) or self.kind not in _COLORS:
            raise ValueError(f"kind must be one of {', '.join(_COLORS)}.")
        cm = self.elevation_cm
        # Compare before conversion so an arbitrarily large JSON integer cannot overflow.
        if (isinstance(cm, bool) or not isinstance(cm, int | float)
                or not 0 <= cm <= MAX_ELEVATION_CM):
            raise ValueError(f"elevation_cm must be a number from 0 to {MAX_ELEVATION_CM} cm.")
        # One JSON representation for integral heights and either sign of zero.
        object.__setattr__(self, "elevation_cm", float(cm) if cm else 0.0)

    @property
    def color_hex(self) -> str:
        return _COLORS[self.kind]

    def to_dict(self) -> dict[str, str | float]:
        return {"kind": self.kind, "elevation_cm": self.elevation_cm}

    @classmethod
    def from_plan(cls, raw: object) -> Surroundings:
        """Old files and malformed optional data open with the original level meadow."""
        if isinstance(raw, dict):
            try:
                return cls(raw.get("kind", "meadow"), raw.get("elevation_cm", 0.0))
            except ValueError:
                pass
        return cls()
