"""FFmpeg's private stderr gets a handle that pytest's fd capture never closes (#1091).

The root cause and the measurement are in ``tests/ffmpeg_stderr.py``. These pin the
two halves of the fix: the test process pinned the handle before anything loaded FFmpeg,
and the pinned handle stays open while the standard error handle is swapped and closed
the way ``--capture=fd`` does it at every phase of every test.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from tests import ffmpeg_stderr

ROOT = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or ffmpeg_stderr.avutil_path() is None,
    reason="only Windows builds of Qt's FFmpeg link their C runtime statically")

CHILD = r"""
import ctypes, os, sys
from ctypes import wintypes
sys.path.insert(0, sys.argv[1])
from tests import ffmpeg_stderr

k = ctypes.WinDLL("kernel32", use_last_error=True)
k.GetModuleHandleW.restype = wintypes.HMODULE
k.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
k.GetHandleInformation.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
name = ffmpeg_stderr.avutil_path().name
assert not k.GetModuleHandleW(name), "a fresh process has not loaded FFmpeg"
assert ffmpeg_stderr.pin_ffmpeg_stderr() is True
assert k.GetModuleHandleW(name), "avutil is loaded, so Qt links this copy later"
assert ffmpeg_stderr.pin_ffmpeg_stderr() is False, "once per process"
pinned = ffmpeg_stderr._PINNED
# What --capture=fd does at each phase: dup2 onto fd 2 closes the handle behind it.
for _ in range(20):
    spare = os.open(os.devnull, os.O_RDWR)
    os.dup2(spare, 2)
    os.close(spare)
flags = wintypes.DWORD()
assert k.GetHandleInformation(pinned, ctypes.byref(flags)), "the pinned handle is still open"
print("pinned ok")
"""


def test_the_pinned_handle_outlives_the_swaps_of_fd_capture() -> None:
    proc = subprocess.run(
        [sys.executable, "-c", CHILD, str(ROOT)], capture_output=True, text=True, timeout=120,
        check=False)
    assert proc.returncode == 0 and "pinned ok" in proc.stdout, proc.stdout + proc.stderr


def test_this_test_process_pinned_ffmpegs_stderr_before_anything_loaded_it() -> None:
    """The conftest's pytest_configure ran the pin in this process (each xdist worker)."""
    assert ffmpeg_stderr._PINNED is not None
