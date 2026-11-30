"""Give FFmpeg's private stderr a handle nobody closes, before FFmpeg loads (#1091).

Qt's FFmpeg DLLs (``PyQt6/Qt6/bin/avutil-61.dll`` and its siblings) link their C runtime
statically. That runtime reads the process's standard error handle once, when the DLL
loads, and writes FFmpeg's log there for the rest of the process (``av_log``; the H.264
encoder says ``MFT name: 'H264 Encoder MFT'`` when it opens).

Under pytest's default ``--capture=fd`` the handle behind fd 2 changes at every phase of
every test: ``os.dup2`` closes the old handle and installs a new one. FFmpeg, loaded during
some test, keeps the value of a handle that the next phase closes. Windows hands closed
handle values out again, and now and then the value went to the MP4 file FFmpeg opened
next: its log line landed at offset 0 of the video, the muxer's later patch of the
``mdat`` size landed inside that line, and the writer rightly refused the file
(``Mp4Error: the top-level b'4_mf' box's size is wrong``; 3 in 1,200 encodes under load,
dev box, #1091). Nothing in the product closes the standard error handle, so the app is
not exposed; the frozen GUI exe has none, and a write to it fails quietly.

:func:`pin_ffmpeg_stderr` loads ``avutil`` first, with the standard error handle set to a
duplicate that this module owns and never closes, then puts the handle back. Qt later
links the already loaded DLL by name, so FFmpeg's log goes to a live handle for good. A
no-op off Windows, without the DLL, or when ``avutil`` is already loaded.
"""

from __future__ import annotations

import sys
from pathlib import Path

#: The duplicated handle FFmpeg's runtime keeps; held for the life of the process.
_PINNED: int | None = None

STD_ERROR_HANDLE = -12
DUPLICATE_SAME_ACCESS = 0x2


def avutil_path() -> Path | None:
    """The ``avutil`` DLL that Qt's FFmpeg plug-in links, or None without one."""
    try:
        import PyQt6
    except ImportError:
        return None
    found = sorted((Path(PyQt6.__file__).parent / "Qt6" / "bin").glob("avutil-*.dll"))
    return found[-1] if found else None


def pin_ffmpeg_stderr() -> bool:
    """Load FFmpeg's ``avutil`` with a standard error handle nobody closes; True when done."""
    global _PINNED
    if sys.platform != "win32" or _PINNED is not None:
        return False
    path = avutil_path()
    if path is None:
        return False
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetStdHandle.restype = wintypes.HANDLE
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.DuplicateHandle.argtypes = [
        wintypes.HANDLE, wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.HANDLE),
        wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.SetStdHandle.argtypes = [wintypes.DWORD, wintypes.HANDLE]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    if kernel32.GetModuleHandleW(path.name):   # already loaded: too late to choose its handle
        return False
    current = kernel32.GetStdHandle(STD_ERROR_HANDLE)
    if not current or current == ctypes.c_void_p(-1).value:
        return False
    process = kernel32.GetCurrentProcess()
    pinned = wintypes.HANDLE()
    if not kernel32.DuplicateHandle(process, current, process,
                                    ctypes.byref(pinned), 0, False, DUPLICATE_SAME_ACCESS):
        return False
    kernel32.SetStdHandle(STD_ERROR_HANDLE, pinned)
    try:
        ctypes.WinDLL(str(path))
    except OSError:
        kernel32.SetStdHandle(STD_ERROR_HANDLE, current)
        kernel32.CloseHandle(pinned)
        return False
    kernel32.SetStdHandle(STD_ERROR_HANDLE, current)
    _PINNED = pinned.value
    return True
