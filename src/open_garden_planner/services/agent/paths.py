"""The one path policy for every Agent API file tool (#1175).

An agent's path is not a shell's. Nothing here expands an environment variable
(``%TEMP%`` stays the literal name), and no path is resolved against the process's
working folder, which in the frozen build is the install folder (#199). Instead:

* ``~`` is expanded to the user's home folder;
* a relative path is joined to the folder the GUI's file dialogs open in: the open
  plan's folder, or ``<Documents>/Open Garden Planner`` when the plan is unsaved;
* a colon after the drive specifier is refused (``host.txt:hidden.csv`` would write
  an NTFS alternate data stream inside ``host.txt``, not a file of that name);
* a drive-relative path (``C:foo``) is refused: Windows resolves it against the current
  folder of that drive, which would escape the plan's folder;
* a UNC path is accepted only when its host is THIS computer (``localhost``,
  ``127.0.0.1``, ``::1`` or ``socket.gethostname()``, case-insensitively); any other
  host, and every ``\\\\?\\`` or ``\\\\.\\`` device path, is refused before any filesystem
  call, so checking one never opens an SMB connection to another host;
* a file a tool writes gets the tool's suffix after trailing dots and spaces are
  stripped, so ``dots.csv...`` becomes ``dots.csv`` and never ``dots.csv....csv``;
* an existing file is replaced, as every writer already did.

:func:`check_agent_path` is the refusal half. The registrar runs it for the
parameters a tool declares with ``@r.tool(paths=(...))``, before the tool body and
therefore before any filesystem call. The resolve functions are the transformation
half, used by the operations the GUI and the tools share. In an Agent API call
(``AGENT_CALL``) they run the same check on the EFFECTIVE path, after joining a
relative or default name to the plan's folder and before probing it, so a plan on
another computer is refused rather than contacted. The GUI's own dialogs pick a path
themselves and skip that check: a user who chooses a network share there meant it.
Each tool description states the agent's rule from :data:`PATH_READ_RULE` /
:func:`write_path_rule`, so the descriptions cannot drift.
"""

from __future__ import annotations

import re
import socket
from pathlib import Path
from typing import TYPE_CHECKING

from open_garden_planner.config.paths import (
    default_save_path,
    get_projects_dir,
    projects_dir_path,
)
from open_garden_planner.core.operations import AGENT_CALL

if TYPE_CHECKING:
    from open_garden_planner.core.project import ProjectManager

#: The sentence a path a tool WRITES is held to, with ``{suffix}`` for the tool's own.
#: One constant: every such description is filled from it (``doc_values``).
PATH_WRITE_RULE = (
    "The path may start with ~ (your home folder); a relative path is taken from the "
    "open plan's folder. The file gets the {suffix} suffix (a different suffix is "
    "replaced). An existing file is overwritten. Paths on other computers and names "
    "containing ':' are refused."
)
#: The same sentence for a path a tool READS: no suffix and no overwrite clause.
PATH_READ_RULE = (
    "The path may start with ~ (your home folder); a relative path is taken from the "
    "open plan's folder. Paths on other computers and names containing ':' are refused."
)

#: The refusal text for an NTFS alternate data stream (a colon after the drive).
COLON_MESSAGE = "File names may not contain ':' (it would write a hidden NTFS stream)."
#: The refusal text for another computer's UNC path, or a ``\\?\`` / ``\\.\`` device path.
NETWORK_MESSAGE = (
    "Network paths to other computers are not accepted; save to a folder on this computer."
)
#: The refusal text for a drive-relative path (``C:foo``).
DRIVE_RELATIVE_MESSAGE = (
    "A drive-relative path is ambiguous; write the full path, for example "
    "C:\\folder\\name.csv."
)

#: A drive specifier at the start of a path: the ONE colon a path may hold.
_DRIVE = re.compile(r"^[A-Za-z]:")
#: A drive specifier NOT followed by a separator: ``C:foo``, resolved by Windows against
#: that drive's current folder rather than the plan's.
_DRIVE_RELATIVE = re.compile(r"^[A-Za-z]:(?![\\/])")

#: The hosts that name THIS computer in a UNC path, before ``socket.gethostname()``.
_LOCAL_UNC_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "[::1]"})


class PathRefused(ValueError):
    """A path request that cannot be honoured, with the short ``code`` of the refusal.

    This module does not import ``core.operations``; the operations turn the code into
    their own ``OperationRefused``. The name ``ExportRefused`` is kept as an alias for
    the pre-#1175 exporters that raise it.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


#: The pre-#1175 name of :class:`PathRefused`, still raised by the exporters.
ExportRefused = PathRefused


def read_path_rule() -> str:
    """The shared sentence for a tool that reads a file, with no ``{suffix}``."""
    return PATH_READ_RULE


def write_path_rule(suffix: str) -> str:
    """The shared sentence for a tool that writes ``suffix`` (``.csv``, ``.ogp``, ...)."""
    return PATH_WRITE_RULE.format(suffix=suffix)


def _unc_parts(text: str) -> tuple[str, str] | None:
    """``(host, rest)`` for a UNC path, or ``None`` when ``text`` is not one.

    Two leading separators, in either direction, start a UNC path on Windows
    (``\\\\host\\share`` and ``//host/share`` are the same); the host runs to the next
    separator of either kind. Text only: no name is resolved.
    """
    if len(text) < 2 or text[0] not in "\\/" or text[1] not in "\\/":
        return None
    tail = text[2:]
    for index, char in enumerate(tail):
        if char in "\\/":
            return tail[:index], tail[index:]
    return tail, ""


def _local_unc_hosts() -> set[str]:
    """The host names that mean this computer, casefolded (``socket.gethostname()`` too)."""
    hosts = {name.casefold() for name in _LOCAL_UNC_HOSTS}
    try:
        own = socket.gethostname()
    except OSError:   # no host name: the fixed loopback names still work
        own = ""
    if own:
        hosts.add(own.casefold())
    return hosts


def check_agent_path(requested: str) -> None:
    """Refuse a path an agent may not use, from the text alone.

    No ``Path`` is built and no name is looked up, so a refusal never opens an SMB
    connection to a host the caller named. An empty value is left to the caller's own
    "a path is required" refusal.

    * A UNC path is accepted only when its host is this computer (``localhost``,
      ``127.0.0.1``, ``::1``, ``socket.gethostname()``); every other host and every
      ``\\\\?\\`` / ``\\\\.\\`` device path is refused with ``network_path``.
    * A drive-relative path (``C:foo``) is refused with ``invalid_path``: Windows would
      resolve it against that drive's current folder, outside the plan's.
    * A colon after the drive specifier is refused with ``invalid_path`` (an NTFS
      alternate data stream).
    """
    text = requested.strip()
    if not text:
        return
    unc = _unc_parts(text)
    if unc is not None:
        host, rest = unc
        if host.casefold() not in _local_unc_hosts():
            raise PathRefused("network_path", NETWORK_MESSAGE)
        if ":" in rest:
            raise PathRefused("invalid_path", COLON_MESSAGE)
        return
    if _DRIVE_RELATIVE.match(text):
        raise PathRefused("invalid_path", DRIVE_RELATIVE_MESSAGE)
    if ":" in _DRIVE.sub("", text, count=1):
        raise PathRefused("invalid_path", COLON_MESSAGE)


def resolve_plan_relative(requested: str, *, project_manager: ProjectManager) -> Path:
    """``requested`` expanded and, when relative, joined to the plan's folder.

    The base is the folder the GUI's dialogs open in (``default_dialog_dir``): the open
    plan's folder, or ``<Documents>/Open Garden Planner`` for an unsaved plan. Never the
    process's working folder, which in the frozen build is the install folder (#199).
    The one base of every path a tool takes; :func:`resolve_export_path` and
    :func:`resolve_input_path` add their own checks on top.

    In an Agent API call (``AGENT_CALL``), the EFFECTIVE path is checked before the plan
    folder (or the Documents fallback) is probed or created: a relative path with the
    plan on another computer, or with Documents redirected to one, is refused as
    ``network_path`` rather than making the app open an SMB connection (#1175 review).
    The GUI's own calls skip that check: the owner picked the share.
    """
    path = Path(requested).expanduser()
    if not path.is_absolute():
        current = project_manager.current_file
        base: Path | None = None
        if current is not None:
            base = Path(current).parent
            if AGENT_CALL.get():
                check_agent_path(str(base / path))
            if not base.is_dir():
                base = None
        if base is None:
            # Compute the Documents default, check the effective path, and only then
            # create the directory (#1175 review).
            base = projects_dir_path()
            path = base / path
            if AGENT_CALL.get():
                check_agent_path(str(path))
            get_projects_dir()
        else:
            path = base / path
    if AGENT_CALL.get():
        check_agent_path(str(path))
    return path


def normalized_name(path: Path) -> Path:
    """``path`` with the file name's trailing dots and spaces removed.

    Windows drops those characters when it creates a file, so the name the OS would use
    is this one. Choosing a format (a photo's JPEG/PNG encoder) must use it: a raw
    ``photo.jpg...`` has no suffix until the dots are gone (#1175 review).
    """
    name = path.name.rstrip(" .")
    return path.with_name(name) if name else path


def with_forced_suffix(path: Path, suffix: str) -> Path:
    """``path`` with ``suffix``, after stripping the name's trailing dots and spaces.

    Windows drops those characters anyway, so ``dots.csv...`` names ``dots.csv``;
    forcing the suffix on the raw name would make it ``dots.csv....csv`` instead. A name
    that is only dots or spaces is refused rather than invented.
    """
    name = path.name.rstrip(" .")
    if not name:
        raise PathRefused("bad_path", f"Not a file name: {path.name!r}")
    return path.with_name(name).with_suffix(suffix)


def resolve_export_path(
    requested: str | None,
    *,
    default_filename: str | None = None,
    suffix: str,
    project_manager: ProjectManager,
) -> Path:
    """Resolve a file-producing tool's target path — no dialog available to pick one.

    ``requested is None`` -> the same default location the GUI's export dialogs open in
    (``default_save_path``: next to the current project, or
    ``<Documents>/Open Garden Planner``), named ``default_filename`` (required in this
    branch). A given path is expanded and, if relative, resolved against that same
    default directory; either way ``suffix`` is force-applied (mirrors every
    ``_on_export_*`` handler's own ``.with_suffix()`` call) and the parent directory must
    already exist — mirrors what a save dialog would allow, and avoids silently creating
    an arbitrary directory tree from a typo'd path.
    """
    if requested is None:
        if default_filename is None:
            raise ValueError("default_filename is required when requested is None.")
        if AGENT_CALL.get():
            # The default location is the plan's folder (or Documents): resolve and
            # check it BEFORE default_save_path probes the (possibly remote) plan
            # folder (#1175 review).
            check_agent_path(
                str(resolve_plan_relative(default_filename, project_manager=project_manager))
            )
        path = Path(default_save_path(default_filename, project_manager.current_file))
    else:
        path = resolve_plan_relative(requested, project_manager=project_manager)
    path = with_forced_suffix(path, suffix)
    if not path.parent.is_dir():
        raise PathRefused("bad_path", f"Parent directory does not exist: {path.parent}")
    return path


def resolve_input_path(requested: str | None, *, project_manager: ProjectManager) -> Path:
    """Resolve a file a tool READS (today the DXF drawing ``import_dxf`` opens).

    The input counterpart of :func:`resolve_export_path`: the same base folder
    (:func:`resolve_plan_relative`), but the name is never rewritten (the GUI's open
    dialogs offer All Files, so ``site.txt`` holding a DXF drawing is the user's
    choice), and the file must exist.

    Raises:
        PathRefused: ``path_required`` (empty), ``no_such_file`` or ``not_a_file``.
    """
    raw = requested.strip() if isinstance(requested, str) else ""
    if not raw:
        raise PathRefused("path_required", "A file path is required.")
    path = resolve_plan_relative(raw, project_manager=project_manager)
    if not path.exists():
        raise PathRefused("no_such_file", f"No such file: {path}")
    if not path.is_file():
        raise PathRefused("not_a_file", f"Not a file: {path}")
    return path
