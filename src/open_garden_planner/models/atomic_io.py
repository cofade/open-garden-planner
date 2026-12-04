"""Bounded, single-attempt atomic file I/O (issue #1148).

Qt-free and stdlib-only so ``models/``, ``core/``, ``services/`` and ``ui/`` can
all share it without crossing layer boundaries.

Why this module exists instead of ``tempfile.mkstemp``:
On Windows, CPython's ``tempfile._mkstemp_inner`` treats a ``PermissionError`` in
an existing directory where ``os.access(dir, os.W_OK)`` returns True as a filename
collision and retries up to ``os.TMP_MAX`` (2,147,483,647) times (CPython #66305).
Because ``os.access`` checks only the read-only file attribute, ACL-protected
folders such as ``C:\\Program Files`` or ``C:\\Windows\\System32`` look writable
and hang the calling thread indefinitely.

Every helper here makes **one** exclusive create attempt (``os.O_CREAT | os.O_EXCL``
with mode ``0o600`` on POSIX, matching ``mkstemp``'s owner-only creation mode),
never calls ``tempfile``, and unlinks only a file it actually created.
"""

from __future__ import annotations

import contextlib
import os
import uuid
from pathlib import Path

__all__ = [
    "atomic_write_bytes",
    "atomic_write_text",
    "create_bounded_temp_file",
    "probe_directory_writable",
]

_CREATE_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
_OWNER_ONLY_MODE = 0o600


def _temp_path(directory: Path, prefix: str, suffix: str) -> Path:
    """Return one collision-free temporary path inside *directory*."""
    return directory / f"{prefix}{uuid.uuid4().hex}{suffix}"


def _open_exclusive(path: Path) -> int:
    """Open *path* exclusively in one attempt with mode ``0o600`` (never loops)."""
    return os.open(os.fspath(path), _CREATE_FLAGS, _OWNER_ONLY_MODE)


def create_bounded_temp_file(
    directory: Path,
    *,
    prefix: str = ".ogp-",
    suffix: str = ".tmp",
) -> Path:
    """Create and close one empty temp file in *directory* in a single attempt.

    Raises ``OSError`` (including ``PermissionError``) immediately on the first
    attempt — never loops like ``tempfile.mkstemp``.
    """
    tmp = _temp_path(directory, prefix, suffix)
    fd = _open_exclusive(tmp)
    os.close(fd)
    return tmp


def probe_directory_writable(directory: Path, *, prefix: str = ".ogp-probe-") -> None:
    """Verify *directory* accepts file creation with one exclusive create + unlink.

    Raises ``OSError`` (including ``PermissionError``) on the first failure.
    Only unlinks a file that this call itself created.
    """
    tmp = create_bounded_temp_file(directory, prefix=prefix, suffix=".tmp")
    with contextlib.suppress(OSError):
        tmp.unlink()


def atomic_write_bytes(
    path: Path,
    data: bytes,
    *,
    prefix: str | None = None,
    suffix: str = ".tmp",
    fsync: bool = False,
    preserve_mode: bool = False,
) -> None:
    """Write *data* to *path* via one bounded ``0o600`` temp file and ``os.replace``.

    Raises ``OSError`` (including ``PermissionError``) on the first attempt if
    *path*'s parent directory denies writes. Cleans up the temp file in
    ``finally`` only if this call created it.
    """
    actual_prefix = f".{path.name}." if prefix is None else prefix
    tmp = _temp_path(path.parent, actual_prefix, suffix)
    created = False
    try:
        fd = _open_exclusive(tmp)
        created = True
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            if fsync:
                stream.flush()
                os.fsync(stream.fileno())
        if preserve_mode and path.exists():
            os.chmod(tmp, path.stat().st_mode & 0o777)
        os.replace(tmp, path)
        created = False
    finally:
        if created:
            with contextlib.suppress(OSError):
                tmp.unlink()


def atomic_write_text(
    path: Path,
    text: str,
    *,
    encoding: str = "utf-8",
    prefix: str | None = None,
    suffix: str = ".tmp",
    fsync: bool = False,
    preserve_mode: bool = False,
) -> None:
    """Encode *text* with *encoding* and write atomically via :func:`atomic_write_bytes`."""
    atomic_write_bytes(
        path,
        text.encode(encoding),
        prefix=prefix,
        suffix=suffix,
        fsync=fsync,
        preserve_mode=preserve_mode,
    )
