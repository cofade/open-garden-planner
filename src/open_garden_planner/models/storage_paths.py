"""Qt-free per-user data location shared by model stores and services.

Two places hold files the app owns:

* the legacy application-data directory (:func:`get_app_data_dir`), which now holds
  only caches, logs and the source of the one-time library migration; and
* the user-authored library in ``<Documents>/Open Garden Planner/Library``
  (:func:`get_library_dir`), next to the plan files (ADR-073, #767).

The Documents folder is looked up without Qt so this module stays importable by
Qt-free models. On Windows ``SHGetKnownFolderPath`` follows a redirected Documents
folder (OneDrive, another drive); on macOS Documents is ``~/Documents``; on Linux the
XDG user directory setting is read, falling back to ``~/Documents``. That is the same
location Qt's ``QStandardPaths.DocumentsLocation`` resolves, which ``config.paths`` uses
for the plans folder.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

#: Sub-folder under Documents shared with the plan files (see ``config.paths``).
PROJECTS_FOLDER_NAME = "Open Garden Planner"
#: Sub-folder under Documents holding the user's own library (#767).
LIBRARY_FOLDER_NAME = "Library"
#: The one file written into the library folder by the app itself.
LIBRARY_README_FILENAME = "README.txt"
#: Marker recording that the one-time migration from the legacy folder completed.
LIBRARY_MIGRATION_MARKER = ".library-migrated"

#: Windows FOLDERID_Documents ({FDD39AD0-238F-46AF-ADB4-6C85480369C7}).
_WINDOWS_DOCUMENTS_FOLDER_ID = "FDD39AD0-238F-46AF-ADB4-6C85480369C7"

#: Directory used for this session when the one-time migration could not finish.
#: ``None`` means the normal Documents library target.
_library_fallback_dir: Path | None = None


def _windows_documents_dir() -> Path | None:
    """``FOLDERID_Documents`` through the Win32 known-folder API, or ``None``."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from uuid import UUID

        guid_bytes = UUID(_WINDOWS_DOCUMENTS_FOLDER_ID).bytes_le
        guid = (ctypes.c_ubyte * 16).from_buffer_copy(guid_bytes)
        shell32 = ctypes.windll.shell32
        shell32.SHGetKnownFolderPath.restype = ctypes.c_long
        shell32.SHGetKnownFolderPath.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        pointer = ctypes.c_void_p()
        result = shell32.SHGetKnownFolderPath(
            ctypes.cast(guid, ctypes.c_void_p), 0, None, ctypes.byref(pointer)
        )
        if result != 0 or not pointer.value:
            return None
        try:
            value = ctypes.wstring_at(pointer.value)
        finally:
            ole32 = ctypes.windll.ole32
            ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
            ole32.CoTaskMemFree(pointer)
        return Path(value) if value else None
    except Exception:  # a missing shell API is never fatal: fall back to ~/Documents
        return None


def _xdg_documents_dir() -> Path | None:
    """The Linux XDG documents directory from ``user-dirs.dirs``, if configured."""
    config_home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    try:
        lines = (config_home / "user-dirs.dirs").read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        if key.strip() != "XDG_DOCUMENTS_DIR":
            continue
        text = value.strip().strip('"')
        if not text:
            return None
        if text.startswith("$HOME"):
            text = str(Path.home()) + text[len("$HOME"):]
        elif text.startswith("${HOME}"):
            text = str(Path.home()) + text[len("${HOME}"):]
        return Path(text)
    return None


def get_documents_dir() -> Path:
    """Return the OS Documents directory.

    When the Qt-based plans resolver (``config.paths``) is already loaded, its
    ``get_documents_dir`` is used so plans and the library always share the same
    redirected Documents folder (#767). Nothing here imports Qt: the module stays
    Qt-free, and without the resolver a Qt-free known-folder lookup is used
    (``SHGetKnownFolderPath`` on Windows, the XDG setting on Linux, ``~/Documents``
    on macOS and as the fallback).
    """
    config_paths = sys.modules.get("open_garden_planner.config.paths")
    if config_paths is not None:
        resolver = getattr(config_paths, "get_documents_dir", None)
        if callable(resolver):
            resolved = resolver()
            if resolved:
                return Path(resolved)
    if sys.platform == "win32":
        found = _windows_documents_dir()
        return found if found is not None else Path.home() / "Documents"
    if sys.platform == "darwin":
        return Path.home() / "Documents"
    found = _xdg_documents_dir()
    return found if found is not None else Path.home() / "Documents"


def get_app_data_dir() -> Path:
    """Get the legacy application data directory (caches, logs and migration source).

    Returns:
        Path to the application data directory
    """
    app_dir = legacy_library_dir()
    app_dir.mkdir(parents=True, exist_ok=True)
    return app_dir


def library_dir_path() -> Path:
    """The canonical user library target, WITHOUT creating it."""
    return get_documents_dir() / PROJECTS_FOLDER_NAME / LIBRARY_FOLDER_NAME


def legacy_library_dir() -> Path:
    """The old location of the user-authored library files, WITHOUT creating it."""
    if sys.platform == "win32":
        # Windows: %APPDATA%/OpenGardenPlanner
        app_data = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        # macOS: ~/Library/Application Support/OpenGardenPlanner
        app_data = Path.home() / "Library" / "Application Support"
    else:
        # Linux/Unix: ~/.local/share/OpenGardenPlanner
        xdg_data = os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")
        app_data = Path(xdg_data)
    return app_data / "OpenGardenPlanner"


def get_library_dir() -> Path:
    """The directory the library stores read and write for this session.

    Normally ``<Documents>/Open Garden Planner/Library``. When the one-time migration
    failed, :func:`set_library_fallback` points it at the old folder so the user never
    sees an empty library; the next start retries the migration.
    """
    if _library_fallback_dir is not None:
        return _library_fallback_dir
    return library_dir_path()


def set_library_fallback(directory: Path | None) -> None:
    """Use ``directory`` for the library stores this session (``None`` = normal target)."""
    global _library_fallback_dir
    _library_fallback_dir = Path(directory) if directory is not None else None
