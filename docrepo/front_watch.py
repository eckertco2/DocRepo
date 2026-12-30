"""Whether Outlook is the program in front, told each time the front window changes (release 5.332; the design workspace's
``docs/mods/log-progress-outlook-plan.md``, decision 1629). No Qt.

Windows has no hotkey that works in one program only, so DocRepo takes Log progress's keys when Outlook comes to the front
and lets them go when it leaves (``ui/outlook_key.py``). ``SetWinEventHook`` for ``EVENT_SYSTEM_FOREGROUND``, out of
context, tells it: Windows sends DocRepo a message that the front window changed. It isn't a keyboard hook: it sees no key,
loads nothing into Outlook or any other program, and changes no Windows setting. What's in front is then asked of Windows
itself, by its window class and program (``selection.Snapshot.kind``), and Outlook isn't asked anything.

``calls`` is Windows' own only on Windows' own desktop, as ``foreground.desktop`` is: offscreen there are none, so nothing is
watched and nothing is held. The tests set ``CALLS`` to a stand-in.
"""
from __future__ import annotations

import ctypes
import logging
from collections.abc import Callable
from ctypes import wintypes
from typing import Protocol

from docrepo import foreground, selection

log = logging.getLogger(__name__)

EVENT_SYSTEM_FOREGROUND = 0x0003
WINEVENT_OUTOFCONTEXT = 0x0000


class Calls(Protocol):
    """What the watch asks of Windows."""

    def hook(self, heard: Callable[[], None]) -> int: ...

    def unhook(self, handle: int) -> None: ...

    def outlook_in_front(self) -> bool: ...


#: The tests' stand-in, when it's set.
CALLS: Calls | None = None
#: Every callback handed to Windows, kept for good: one freed while Windows may still call it would crash DocRepo.
_KEPT: list[object] = []


def calls() -> Calls | None:
    """The calls to use: ``CALLS`` when it's set, else Windows' own, or None offscreen."""
    if CALLS is not None:
        return CALLS
    return WindowsCalls() if foreground._on_windows() else None


class WindowsCalls:
    """Windows' own. One callback for the object's life, which passes each change on to the last ``heard`` given."""

    def __init__(self) -> None:
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)  # an instance of its own, so its types are too
        proc = ctypes.WINFUNCTYPE(None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND, wintypes.LONG, wintypes.LONG,
                                  wintypes.DWORD, wintypes.DWORD)
        self.user32.SetWinEventHook.argtypes = (wintypes.DWORD, wintypes.DWORD, wintypes.HMODULE, proc, wintypes.DWORD,
                                                wintypes.DWORD, wintypes.DWORD)
        self.user32.SetWinEventHook.restype = wintypes.HANDLE
        self.user32.UnhookWinEvent.argtypes = (wintypes.HANDLE,)
        self.heard: Callable[[], None] | None = None
        self.proc = proc(self._changed)
        _KEPT.append(self.proc)

    def _changed(self, *_event: object) -> None:
        """Windows' callback. Nothing may be raised into Windows."""
        try:
            if self.heard is not None:
                self.heard()
        except Exception:  # noqa: BLE001
            log.exception("the front window's change couldn't be followed")

    def hook(self, heard: Callable[[], None]) -> int:
        """Hear each change of the front window from now on; the hook's handle, or 0 when Windows refuses."""
        self.heard = heard
        return int(self.user32.SetWinEventHook(EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND, None, self.proc, 0, 0,
                                               WINEVENT_OUTOFCONTEXT) or 0)

    def unhook(self, handle: int) -> None:
        self.heard = None  # a change already on its way does nothing
        self.user32.UnhookWinEvent(handle)

    def outlook_in_front(self) -> bool:
        return selection.snapshot(selection.foreground()).kind == "outlook"
