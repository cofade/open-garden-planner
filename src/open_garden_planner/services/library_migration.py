"""One-time migration of the user-authored library into Documents (#767).

The user's own plants, seeds, companion rules, guild templates, plan templates and
plant lists used to live in the application-data folder (``%APPDATA%/OpenGardenPlanner``
on Windows). They now live in ``<Documents>/Open Garden Planner/Library``, next to the
plans, so a Store uninstall or a Windows reset does not delete them (ADR-073).

The migration runs once at startup:

* each file or folder is copied only when the target does not exist yet; the old
  folder is never moved, overwritten or deleted — it stays as a backup;
* ``README.txt`` explains the folder, and ``.library-migrated`` records completion so
  a second run changes nothing;
* if anything fails (no write access, Controlled Folder Access, full disk), the
  error is logged, the session falls back to the old folder so the user never sees an
  empty library, and the next start retries (no marker was written).

This module receives the two locations through :mod:`models.storage_paths`; it does not
read the environment itself (the Agent API parity scanner's store-module partition).
"""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path

from open_garden_planner.models import storage_paths

logger = logging.getLogger(__name__)

#: File/folder names in the library folder and their legacy application-data source.
#: The second value is ``True`` for a folder. Smart symbols, weather caches, logs and
#: settings are deliberately absent (#767).
LIBRARY_ITEMS: tuple[tuple[str, bool], ...] = (
    ("custom_plants.json", False),
    ("seed_inventory.json", False),
    ("custom_companion_rules.json", False),
    ("guilds", True),
    ("templates", True),
    ("plant_lists.json", False),
)

README_FILENAME = storage_paths.LIBRARY_README_FILENAME
MIGRATION_MARKER = storage_paths.LIBRARY_MIGRATION_MARKER


@dataclass(frozen=True)
class MigrationOutcome:
    """What :func:`ensure_library_ready` did in this process."""

    status: str  # "migrated", "already_migrated" or "failed"
    library_dir: Path
    legacy_dir: Path
    copied: tuple[str, ...] = ()
    kept_existing: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    error: str = ""
    legacy_present: bool = False


def readme_text() -> str:
    """One paragraph for ``Library/README.txt`` (translated)."""
    from PyQt6.QtCore import QCoreApplication

    return QCoreApplication.translate(
        "LibraryStorage",
        "This folder holds your own Open Garden Planner library: custom plants, seed packets, "
        "custom companion planting rules, guild templates, plan templates and plant lists. "
        "Your plan files (.ogp) are kept one folder up. Deleting this folder deletes these "
        "library items from the app.",
    )


def _copy_file(src: Path, dst: Path) -> None:
    """Copy one file without ever replacing an existing target."""
    temporary = dst.with_name(f".{dst.name}.{uuid.uuid4().hex}.migrating")
    try:
        shutil.copy2(src, temporary)
        if dst.exists():
            raise FileExistsError(dst)
        os.replace(temporary, dst)
    finally:
        if temporary.exists():
            with contextlib.suppress(OSError):
                temporary.unlink()


def _copy_directory(src: Path, dst: Path) -> None:
    """Copy a directory tree into a new target, never merging into an existing one."""
    temporary = dst.with_name(f".{dst.name}.{uuid.uuid4().hex}.migrating")
    try:
        shutil.copytree(src, temporary, symlinks=False)
        if dst.exists():
            raise FileExistsError(dst)
        os.replace(temporary, dst)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary, ignore_errors=True)


def _migrate_item(src: Path, dst: Path, *, is_folder: bool) -> str:
    """Copy one legacy item when the target is missing.

    Returns ``"copied"``, ``"kept"`` (target already existed) or ``"missing"``
    (nothing to copy from the old folder).
    """
    if dst.exists() or dst.is_symlink():
        return "kept"
    if not src.exists():
        return "missing"
    if is_folder or src.is_dir():
        if src.is_dir():
            _copy_directory(src, dst)
        else:
            _copy_file(src, dst)
    else:
        if src.is_dir():
            _copy_directory(src, dst)
        else:
            _copy_file(src, dst)
    return "copied"


def ensure_library_ready(
    *,
    library_dir: Path | None = None,
    legacy_dir: Path | None = None,
) -> MigrationOutcome:
    """Run the idempotent one-time migration and prepare the library folder.

    With the default paths, the session library location falls back to ``legacy_dir``
    when migration fails; the next start retries because no completion marker was written.
    """
    target = Path(library_dir) if library_dir is not None else storage_paths.library_dir_path()
    legacy = Path(legacy_dir) if legacy_dir is not None else storage_paths.legacy_library_dir()
    default_paths = library_dir is None and legacy_dir is None
    marker = target / MIGRATION_MARKER
    if marker.exists():
        if default_paths:
            storage_paths.set_library_fallback(None)
        return MigrationOutcome(
            "already_migrated", target, legacy, legacy_present=legacy.is_dir()
        )

    pre_existing = {
        name: (target / name).exists() or (target / name).is_symlink()
        for name in (*(name for name, _folder in LIBRARY_ITEMS), README_FILENAME, MIGRATION_MARKER)
    }
    copied: list[str] = []
    kept: list[str] = []
    missing: list[str] = []
    try:
        target.mkdir(parents=True, exist_ok=True)
        for name, is_folder in LIBRARY_ITEMS:
            result = _migrate_item(legacy / name, target / name, is_folder=is_folder)
            if result == "copied":
                copied.append(name)
            elif result == "kept":
                kept.append(name)
            else:
                missing.append(name)
        readme = target / README_FILENAME
        if not readme.exists():
            from open_garden_planner.models.atomic_io import atomic_write_text

            atomic_write_text(readme, readme_text() + "\n", fsync=True)
        from open_garden_planner.models.atomic_io import atomic_write_text

        atomic_write_text(marker, "version=1\n", fsync=True)
    except Exception as error:  # trust boundary: the migration must not crash startup
        logger.exception("Library migration to %s failed; using %s for this session", target, legacy)
        # Remove only targets CREATED by this failed attempt so the next start
        # retries from the live legacy folder (never pre-existing user files).
        for name in (*(name for name, _folder in LIBRARY_ITEMS), README_FILENAME):
            if pre_existing.get(name, False):
                continue
            path = target / name
            try:
                if path.is_dir() and not path.is_symlink():
                    shutil.rmtree(path)
                elif path.exists() or path.is_symlink():
                    path.unlink()
            except OSError:
                logger.warning("Could not clean partial migration target %s", path)
        if default_paths:
            storage_paths.set_library_fallback(legacy)
        return MigrationOutcome(
            "failed",
            target,
            legacy,
            copied=tuple(copied),
            kept_existing=tuple(kept),
            missing=tuple(missing),
            error=str(error),
            legacy_present=legacy.is_dir(),
        )
    if default_paths:
        storage_paths.set_library_fallback(None)
    logger.info(
        "Library ready at %s (copied=%s kept=%s missing=%s)",
        target, copied, kept, missing,
    )
    return MigrationOutcome(
        "migrated",
        target,
        legacy,
        copied=tuple(copied),
        kept_existing=tuple(kept),
        missing=tuple(missing),
        legacy_present=legacy.is_dir(),
    )
