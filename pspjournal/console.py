"""Terminal output for the packaged program.

The packaged downloader (``psp_journal.spec``) is a windowed program, so that
double-clicking it opens the app and not a console as well.  Windows starts
such a program without stdout or stderr, even when it is run from a
terminal.  `borrow_console` connects it to that terminal again, so the
command line keeps working in the packaged program.

Nothing here applies to ``python psp_journal.py``.
"""

from __future__ import annotations

import os
import sys

__all__ = ["borrow_console"]

TH32CS_SNAPPROCESS = 0x00000002


def _parent_of(pid: int) -> int:
    """The id of the process that started ``pid``, or 0 if it cannot be told."""
    import ctypes
    from ctypes import wintypes

    class ProcessEntry(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                    ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", wintypes.LONG),
                    ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]

    kernel32 = ctypes.windll.kernel32
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snapshot = wintypes.HANDLE(kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0))
    entry = ProcessEntry(dwSize=ctypes.sizeof(ProcessEntry))
    parent = 0
    more = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
    while more:
        if entry.th32ProcessID == pid:
            parent = entry.th32ParentProcessID
            break
        more = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    kernel32.CloseHandle(snapshot)
    return parent


def borrow_console() -> None:
    """Print to the terminal the packaged program was started from, if any."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return
    if sys.stdout is not None and sys.stderr is not None:
        return                                  # redirected to a file or pipe: already usable
    import ctypes

    kernel32 = ctypes.windll.kernel32
    # The terminal is our parent, or our grandparent: a one-file program is
    # started by a copy of itself, which unpacks it first.
    launcher = os.getppid()
    if not (kernel32.AttachConsole(launcher) or kernel32.AttachConsole(_parent_of(launcher))):
        return                                  # started from Explorer: there is no terminal
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            try:
                setattr(sys, name, open("CONOUT$", "w", buffering=1, encoding="utf-8",
                                        errors="replace"))
            except OSError:
                pass
