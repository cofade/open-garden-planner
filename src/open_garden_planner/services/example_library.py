"""Offline bundled examples and local templates; no user file is opened on listing."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from open_garden_planner.core.templates import BUNDLED_EXAMPLES


def user_templates_dir() -> Path:
    """The user's templates folder path; pure, never creates directories."""
    from open_garden_planner.models import storage_paths

    return storage_paths.get_library_dir() / "templates"


def ensure_user_templates_dir() -> Path:
    """Create the user's templates folder at a write boundary and return it."""
    path = user_templates_dir()
    path.mkdir(parents=True, exist_ok=True)
    return path


def existing_user_templates_dir() -> Path | None:
    """The user's templates folder when it exists; never creates the library folder."""
    path = user_templates_dir()
    return path if path.is_dir() else None


def templates_dialog_dir() -> Path:
    """The folder a template dialog starts in without creating anything."""
    existing = existing_user_templates_dir()
    if existing is not None:
        return existing
    from open_garden_planner.models import storage_paths

    return storage_paths.get_library_dir()


@dataclass(frozen=True)
class ExampleEntry:
    path: Path
    name: str
    description: str = ""
    tags: tuple[str, ...] = ()
    license: str = ""
    thumbnail: Path | None = None
    attribution: str = ""


def bundled_examples(language: str = "en") -> list[ExampleEntry]:
    """Load trusted sidecars; malformed/missing bundled content is a packaging bug."""
    listed = []
    for canonical in BUNDLED_EXAMPLES.glob("*.ogp"):
        meta = json.loads(canonical.with_suffix(".meta.json").read_text(encoding="utf-8"))
        path = canonical
        if f"name_{language}" in meta and f"description_{language}" in meta:
            localized = BUNDLED_EXAMPLES / language / canonical.name
            if localized.is_file():
                path = localized
        # One picture for every language: it shows the plan without its hint text.
        thumbnail = canonical.with_suffix(".png")
        if not thumbnail.is_file():
            raise FileNotFoundError(thumbnail)
        listed.append((int(meta["order"]), canonical.name, ExampleEntry(
            path, meta.get("name_" + language, meta["name_en"]),
            meta.get("description_" + language, meta["description_en"]),
            tuple(meta["tags"]), meta["license"], thumbnail,
            meta.get("attribution_" + language, meta["attribution"]),
        )))
    # The sidecar's ``order``: the gallery's fixed order, the same in every language.
    return [entry for _order, _name, entry in sorted(listed, key=lambda row: row[:2])]


def gallery_entries(language: str = "en") -> list[ExampleEntry]:
    """User filenames need no parsing; corrupt plans fail only when opened."""
    user_dir = existing_user_templates_dir()
    own = [] if user_dir is None else [
        ExampleEntry(path, path.stem) for path in sorted(user_dir.glob("*.ogp"))
        if path.is_file()
    ]
    return bundled_examples(language) + own


def examples_resource(language: str = "en") -> list[dict[str, Any]]:
    """Read-only catalog; intentionally excludes personal templates."""
    return [{"name": e.name, "description": e.description, "tags": list(e.tags),
             "path": str(e.path), "license": e.license, "attribution": e.attribution}
            for e in bundled_examples(language)]
