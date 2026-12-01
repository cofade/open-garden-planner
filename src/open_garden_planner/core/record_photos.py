"""Photos attached to a pest, harvest or journal record (#820, ADR-084).

A record keeps a photo as a path RELATIVE to the plan's folder, with POSIX separators,
so the ``.ogp`` file stays portable between Windows and Linux. The three record
dialogs and the agent operations copy a photo into the plan's folder through the one
function here; none of them keeps its own copy of the copy.

Qt-free: ``shutil`` and ``pathlib`` only.
"""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path, PurePosixPath

#: The folder inside the plan's folder that holds each record kind's photos.
PHOTO_FOLDERS: dict[str, str] = {
    "pest": "pest_photos",
    "harvest": "harvest_photos",
    "journal": "journal_photos",
}

#: The file extensions the dialogs' picker offers. The dialogs' translated filter text
#: (``Images (*.png *.jpg ...)``) lists the same ones; ``tests/unit/test_record_photos.py``
#: pins that the two cannot drift.
PHOTO_EXTENSIONS: tuple[str, ...] = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp")


def project_directory(current_file: object) -> Path | None:
    """The folder the saved plan lives in, or ``None`` while the plan has no file."""
    if current_file is None:
        return None
    try:
        return Path(str(current_file)).resolve().parent
    except (OSError, ValueError):
        return None


def has_photo_extension(path: Path) -> bool:
    """Whether ``path`` names a file type the photo pickers offer."""
    return path.suffix.lower() in PHOTO_EXTENSIONS


def copy_photo_into_project(project_dir: Path, source: Path, kind: str) -> str:
    """Copy ``source`` into the plan's photo folder for ``kind``; return the stored path.

    The copy is named ``<random hex>_<original name>`` so two photos with the same
    name never overwrite each other. The returned path is relative to ``project_dir``
    and uses ``/`` on every platform.

    Raises:
        KeyError: ``kind`` is not ``pest``, ``harvest`` or ``journal``.
        OSError: The folder could not be made or the file could not be copied.
    """
    photos_dir = project_dir / PHOTO_FOLDERS[kind]
    photos_dir.mkdir(parents=True, exist_ok=True)
    dest = photos_dir / f"{uuid.uuid4().hex}_{source.name}"
    shutil.copy2(source, dest)
    return dest.relative_to(project_dir).as_posix()


def is_project_photo_path(photo_path: str, kind: str) -> bool:
    """Whether ``photo_path`` is a stored path inside the photo folder of ``kind``.

    A stored path is relative, uses ``/``, names a file directly inside the folder and
    has no ``..`` part, so a record can never point outside the plan's folder.
    """
    if not isinstance(photo_path, str) or not photo_path or "\\" in photo_path:
        return False
    parts = PurePosixPath(photo_path).parts
    return (
        len(parts) == 2
        and parts[0] == PHOTO_FOLDERS[kind]
        and parts[1] not in ("", ".", "..")
        and not PurePosixPath(photo_path).is_absolute()
    )
