"""The one path policy for every Agent API file tool (#1175).

An agent's path is not a shell's. Nothing here expands an environment variable
(``%TEMP%`` stays the literal name), and no path is resolved against the process's
working folder, which in the frozen build is the install folder (#199). Instead:

* ``~`` is expanded to the user's home folder;
* a relative path is joined to the folder the GUI's file dialogs open in: the open
  plan's folder, or ``<Documents>/Open Garden Planner`` when the plan is unsaved;
* a colon after the drive specifier is refused (``host.txt:hidden.csv`` would write
  an NTFS alternate data stream inside ``host.txt``, not a file of that name);
* a UNC path (``\\\\host\\share``) or an extended-length path (``\\\\?\\...``) is
  refused before any filesystem call, so checking one never opens an SMB connection
  to that host with the user's credentials;
* a file a tool writes gets the tool's suffix after trailing dots and spaces are
  stripped, so ``dots.csv...`` becomes ``dots.csv`` and never ``dots.csv....csv``;
* an existing file is replaced, as every writer already did.

:func:`check_agent_path` is the refusal half. The registrar runs it for the
parameters a tool declares with ``@r.tool(paths=(...))``, before the tool body and
therefore before any filesystem call. The resolve functions are the transformation
half, used by the operations the GUI and the tools share. The GUI's own dialogs pick
a path themselves and do not run :func:`check_agent_path`: a user who chooses a
network share there meant it. Each tool description states the agent's rule from
:data:`PATH_READ_RULE` / :func:`write_path_rule`, so the descriptions cannot drift.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

from open_garden_planner.config.paths import default_dialog_dir, default_save_path

if TYPE_CHECKING:
    from open_garden_planner.core.project import ProjectManager

#: The sentence a path a tool WRITES is held to, with ``{suffix}`` for the tool's own.
#: One constant: every such description is filled from it (``doc_values``).
PATH_WRITE_RULE = (
    "The path may start with ~ (your home folder); a relative path is taken from the "
    "open plan's folder. The file gets the {suffix} suffix (a different suffix is "
    "replaced). An existing file is overwritten. Network paths and names containing ':' "
    "are refused."
)
#: The same sentence for a path a tool READS: no suffix and no overwrite clause.
PATH_READ_RULE = (
    "The path may start with ~ (your home folder); a relative path is taken from the "
    "open plan's folder. Network paths and names containing ':' are refused."
)

#: The refusal text for an NTFS alternate data stream (a colon after the drive).
COLON_MESSAGE = "File names may not contain ':' (it would write a hidden NTFS stream)."
#: The refusal text for a UNC or extended-length path.
NETWORK_MESSAGE = "Network paths are not accepted; save to a folder on this computer."

#: A drive specifier at the start of a path: the ONE colon a path may hold.
_DRIVE = re.compile(r"^[A-Za-z]:")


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


def check_agent_path(requested: str) -> None:
    """Refuse a colon after the drive specifier, or a UNC / extended-length path.

    Pure text: no ``Path`` is built, no name is looked up, so a refusal never opens an
    SMB connection to a host the caller named. An empty value is left to the caller's
    own "a path is required" refusal.

    Raises:
        PathRefused: ``invalid_path`` (an NTFS stream), ``network_path`` (a network or
            ``\\\\?\\`` path).
    """
    text = requested.strip()
    if not text:
        return
    if text.startswith(("\\\\", "//")):
        raise PathRefused("network_path", NETWORK_MESSAGE)
    if ":" in _DRIVE.sub("", text, count=1):
        raise PathRefused("invalid_path", COLON_MESSAGE)


def resolve_plan_relative(requested: str, *, project_manager: ProjectManager) -> Path:
    """``requested`` expanded and, when relative, joined to the plan's folder.

    The base is the folder the GUI's dialogs open in (``default_dialog_dir``): the open
    plan's folder, or ``<Documents>/Open Garden Planner`` for an unsaved plan. Never the
    process's working folder, which in the frozen build is the install folder (#199).
    The one base of every path a tool takes; :func:`resolve_export_path` and
    :func:`resolve_input_path` add their own checks on top.
    """
    path = Path(requested).expanduser()
    if not path.is_absolute():
        path = default_dialog_dir(project_manager.current_file) / path
    return path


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
