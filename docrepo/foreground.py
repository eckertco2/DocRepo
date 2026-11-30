"""Another program's window brought to the front, on the monitor you're on (release 5.198, the design workspace's
``docs/mods/fixes-2026-11-20-plan.md``, decisions 875 to 877). No Qt.

Windows lets only the program in front say what comes to the front next. After the owner's click DocRepo is in front, so
when Outlook is asked to show a window (``Display``, ``Activate``), Outlook's own request to come forward is refused: its
window opens behind DocRepo's, and its taskbar button flashes. So, around each of those calls (``docrepo.outlook``):

- **before**, DocRepo lets Outlook's process take the foreground (``allow``, Windows' ``AllowSetForegroundWindow``),
  which it may do while it's in front itself (decision 875);
- **after**, it finds the window's handle (``window_of``: through the window's own ``IOleWindow``, as
  ``selection._tab_of`` reads File Explorer's tabs, else Outlook's window class and the window's caption) and brings it
  forward itself (``bring_forward``): restored if it was minimised, moved onto the monitor you're on when it opened on
  another (decision 876: its size kept, shrunk to fit, and a maximised window maximised there), then ``BringWindowToTop``
  and ``SetForegroundWindow``, with decision 771's ``AttachThreadInput`` only when that's refused (``attach_and_set``,
  which ``ui.front`` uses too).

A file Windows opens in its own program (``opener.start``) is let take the foreground as well (``allow_any``, decision
877); there's no window of its to move.

Every call to Windows goes through one ``Desktop``, ``WindowsDesktop`` on Windows, which the tests replace (``FRONT``), as
``docrepo.appbar``'s ``api`` is. Unset, Windows' own is used only on Windows' own Qt platform (``desktop``), as
``ui.front``'s fallback is: never offscreen and never without Qt, so no test touches this computer's desktop. Each step
that Windows refuses raises ``ForegroundError``, for the caller to keep for the troubleshooting report; nothing here is
ever raised past it. The monitor's own calls (``monitor_of``, ``work_area_of``) came from ``docrepo.selection``.
"""
from __future__ import annotations

import ctypes
import logging
import os
import sys
from ctypes import wintypes
from dataclasses import dataclass
from typing import Protocol

from docrepo.appbar import Box

log = logging.getLogger(__name__)

SW_MAXIMIZE, SW_RESTORE = 3, 9  # ShowWindow's commands
SWP_NOZORDER, SWP_NOACTIVATE = 0x0004, 0x0010
MONITOR_DEFAULTTONULL, MONITOR_DEFAULTTONEAREST = 0, 2
ASFW_ANY = 0xFFFFFFFF  # AllowSetForegroundWindow's "any process": the one Windows starts for a file (decision 877)
#: IOleWindow's interface ID, for when pywin32's own constant can't be had.
IID_IOLE_WINDOW = "{00000114-0000-0000-C000-000000000046}"


class ForegroundError(Exception):
    """A step Windows refused, in words safe to keep: the call, and Windows' error code when it gave one."""


class Desktop(Protocol):
    """What touches Windows' windows: each a single call, answering as Windows does."""

    def find(self, window_class: str, caption: str | None) -> int: ...

    def process_of(self, hwnd: int) -> int: ...

    def allow(self, pid: int) -> bool: ...

    def last_error(self) -> int: ...

    def foreground_window(self) -> int: ...

    def is_minimised(self, hwnd: int) -> bool: ...

    def is_maximised(self, hwnd: int) -> bool: ...

    def show(self, hwnd: int, how: int) -> None: ...

    def rect(self, hwnd: int) -> Box: ...

    def move(self, hwnd: int, box: Box) -> bool: ...

    def work_area_of(self, hwnd: int) -> Box | None: ...

    def cursor_work_area(self) -> Box | None: ...

    def bring_to_top(self, hwnd: int) -> None: ...

    def set_foreground(self, hwnd: int) -> bool: ...

    def attach_and_set(self, hwnd: int) -> bool: ...


#: Where every call goes when it's set: the tests' stand-in, or the try-out's own (``outlook-try``). Unset, ``desktop``
#: decides.
FRONT: Desktop | None = None


def desktop() -> Desktop | None:
    """The desktop to call: ``FRONT`` when it's set, else Windows' own, only on Windows' own Qt platform (as
    ``ui.front``): None offscreen, without Qt (the fast run) and off Windows, so nothing is done there at all."""
    if FRONT is not None:
        return FRONT
    return WindowsDesktop() if _on_windows() else None


def _on_windows() -> bool:
    """Windows' own Qt platform, asked without importing Qt: a module that never loaded it isn't on a desktop."""
    if os.name != "nt":
        return False
    gui = sys.modules.get("PySide6.QtGui")
    if gui is None or gui.QGuiApplication.instance() is None:
        return False
    return gui.QGuiApplication.platformName() == "windows"


# ---- the steps (decisions 875 to 877) ----
def allow(pid: int, desk: Desktop) -> None:
    """Let process ``pid`` take the foreground (``AllowSetForegroundWindow``), which DocRepo may do while it's in front.
    Raises ForegroundError when there's no process or Windows refuses."""
    if not pid:
        raise ForegroundError("no process to let come to the front (its window wasn't found)")
    if not desk.allow(pid):
        raise ForegroundError(f"Windows refused AllowSetForegroundWindow (error {desk.last_error()})")


def allow_window(window_class: str, desk: Desktop) -> int:
    """Let the process of the first window of ``window_class`` take the foreground (Outlook's, by its windows' class).
    Returns its process id; raises ForegroundError as ``allow`` does."""
    pid = desk.process_of(desk.find(window_class, None))
    allow(pid, desk)
    return pid


def allow_any(desk: Desktop) -> None:
    """Let whichever program Windows starts next take the foreground (decision 877): a file opened in its own program."""
    if not desk.allow(ASFW_ANY):
        raise ForegroundError(f"Windows refused AllowSetForegroundWindow for any process (error {desk.last_error()})")


def _iid_ole_window() -> object:
    try:
        import pythoncom  # noqa: PLC0415 - pywin32's, only where Windows has it

        return pythoncom.IID_IOleWindow
    except (ImportError, AttributeError):
        return IID_IOLE_WINDOW


def window_of(com_window: object, window_class: str, desk: Desktop) -> tuple[int, str]:
    """The handle of a COM window (an Outlook Inspector or Explorer), and how it was found: "IOleWindow" (the window's
    own), else "caption" (the first window of ``window_class`` with its caption); (0, "") when neither gives one."""
    try:
        hwnd = int(com_window._oleobj_.QueryInterface(_iid_ole_window()).GetWindow())  # type: ignore[attr-defined]
        if hwnd:
            return hwnd, "IOleWindow"
    except Exception:  # noqa: BLE001, S110 - COM raises its own errors; the caption is next
        pass
    try:
        caption = com_window.Caption  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - COM
        caption = ""
    if isinstance(caption, str) and caption:
        hwnd = desk.find(window_class, caption)
        if hwnd:
            return hwnd, "caption"
    return 0, ""


def fit(box: Box, here: Box | None, there: Box) -> Box:
    """``box`` moved from the work area ``here`` onto the work area ``there`` (decision 876): as far from its top left as it
    was from ``here``'s (centred when ``here`` isn't known), kept inside it, its size kept and shrunk to fit."""
    width, height = min(box.width, there.width), min(box.height, there.height)
    if here is not None:
        left, top = there.left + box.left - here.left, there.top + box.top - here.top
    else:
        left, top = there.left + (there.width - width) // 2, there.top + (there.height - height) // 2
    left = max(there.left, min(left, there.right - width))
    top = max(there.top, min(top, there.bottom - height))
    return Box(left, top, left + width, top + height)


@dataclass(frozen=True)
class Brought:
    """What ``bring_forward`` did: whether the window is in front, and how ("already", "set", "attached", or "refused"),
    whether it was restored from minimised, and whether it was moved onto the target monitor."""

    in_front: bool
    how: str
    restored: bool = False
    moved: bool = False


def bring_forward(hwnd: int, desk: Desktop, target: Box | None = None) -> Brought:
    """Bring ``hwnd`` to the front (decision 875): restored if minimised; onto the work area ``target`` when it's on another
    monitor (decision 876; None never moves it); then on top and in front, by ``SetForegroundWindow``, else decision 771's
    ``AttachThreadInput`` fallback. Nothing is raised: a refusal comes back as ``Brought(False, "refused")``."""
    restored = moved = False
    if desk.is_minimised(hwnd):
        desk.show(hwnd, SW_RESTORE)
        restored = True
    if target is not None:
        here = desk.work_area_of(hwnd)
        if here is not None and here != target:
            maximised = desk.is_maximised(hwnd)
            if maximised:  # restored, moved, maximised again: Windows maximises a window on the monitor it's on
                desk.show(hwnd, SW_RESTORE)
            moved = desk.move(hwnd, fit(desk.rect(hwnd), here, target))
            if maximised:
                desk.show(hwnd, SW_MAXIMIZE)
    if desk.foreground_window() == hwnd:
        return Brought(True, "already", restored, moved)
    desk.bring_to_top(hwnd)
    if desk.set_foreground(hwnd):
        return Brought(True, "set", restored, moved)
    if desk.attach_and_set(hwnd):
        return Brought(True, "attached", restored, moved)
    return Brought(False, "refused", restored, moved)


# ---- Windows' own ----
class _MonitorInfo(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


def _box(r: wintypes.RECT) -> Box:
    return Box(int(r.left), int(r.top), int(r.right), int(r.bottom))


def _monitor_info(monitor: int) -> tuple[Box, Box] | None:
    """A monitor's whole rectangle and its work area (the screen less the taskbar), in Windows' pixels."""
    if not monitor:
        return None
    info = _MonitorInfo()
    info.cbSize = ctypes.sizeof(_MonitorInfo)
    if not ctypes.windll.user32.GetMonitorInfoW(wintypes.HANDLE(monitor), ctypes.byref(info)):  # type: ignore[attr-defined]
        return None
    return _box(info.rcMonitor), _box(info.rcWork)


def _monitor_from_window(hwnd: int, default: int) -> int:
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    user32.MonitorFromWindow.restype = wintypes.HANDLE
    return int(user32.MonitorFromWindow(wintypes.HWND(hwnd), default) or 0)


def monitor_of(hwnd: int) -> Box | None:
    """The monitor holding ``hwnd`` (moved here from ``selection.monitor_of``, release 5.198); None off Windows or when no
    monitor holds it."""
    if os.name != "nt" or not hwnd:
        return None
    found = _monitor_info(_monitor_from_window(hwnd, MONITOR_DEFAULTTONULL))
    return found[0] if found else None


def attach_and_set(hwnd: int) -> bool:
    """Windows' own way past its foreground lock (decision 771; moved here from ``ui.front``, release 5.198): share the
    foreground window's input for a moment, set the foreground, and let go. Nothing changes when the window is in front
    already."""
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32  # type: ignore[attr-defined]
    front = int(user32.GetForegroundWindow() or 0)
    if not hwnd or front == hwnd:
        return True
    theirs = int(user32.GetWindowThreadProcessId(ctypes.c_void_p(front), None) or 0) if front else 0
    mine = int(kernel32.GetCurrentThreadId())
    attached = bool(theirs and theirs != mine and user32.AttachThreadInput(theirs, mine, True))
    try:
        user32.BringWindowToTop(ctypes.c_void_p(hwnd))
        done = bool(user32.SetForegroundWindow(ctypes.c_void_p(hwnd)))
    finally:
        if attached:
            user32.AttachThreadInput(theirs, mine, False)
    if not done:
        log.info("Windows kept another program in front")
    return done


class WindowsDesktop:
    """The one object that calls Windows (user32, through ctypes) for this module. Only made on Windows' own platform
    (``desktop``), or by the try-out."""

    def __init__(self) -> None:
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)  # type: ignore[attr-defined]
        self.user32.FindWindowW.restype = wintypes.HWND
        self.user32.GetForegroundWindow.restype = wintypes.HWND
        self.user32.MonitorFromPoint.restype = wintypes.HANDLE

    def find(self, window_class: str, caption: str | None) -> int:
        return int(self.user32.FindWindowW(window_class, caption) or 0)

    def process_of(self, hwnd: int) -> int:
        if not hwnd:
            return 0
        pid = wintypes.DWORD(0)
        self.user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
        return int(pid.value)

    def allow(self, pid: int) -> bool:
        return bool(self.user32.AllowSetForegroundWindow(wintypes.DWORD(pid & 0xFFFFFFFF)))

    def last_error(self) -> int:
        return int(ctypes.get_last_error())  # type: ignore[attr-defined]

    def foreground_window(self) -> int:
        return int(self.user32.GetForegroundWindow() or 0)

    def is_minimised(self, hwnd: int) -> bool:
        return bool(self.user32.IsIconic(wintypes.HWND(hwnd)))

    def is_maximised(self, hwnd: int) -> bool:
        return bool(self.user32.IsZoomed(wintypes.HWND(hwnd)))

    def show(self, hwnd: int, how: int) -> None:
        self.user32.ShowWindow(wintypes.HWND(hwnd), how)

    def rect(self, hwnd: int) -> Box:
        r = wintypes.RECT()
        self.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
        return _box(r)

    def move(self, hwnd: int, box: Box) -> bool:
        return bool(self.user32.SetWindowPos(wintypes.HWND(hwnd), None, box.left, box.top, box.width, box.height,
                                             SWP_NOZORDER | SWP_NOACTIVATE))

    def work_area_of(self, hwnd: int) -> Box | None:
        found = _monitor_info(_monitor_from_window(hwnd, MONITOR_DEFAULTTONEAREST))
        return found[1] if found else None

    def cursor_work_area(self) -> Box | None:
        point = wintypes.POINT()
        if not self.user32.GetCursorPos(ctypes.byref(point)):
            return None
        found = _monitor_info(int(self.user32.MonitorFromPoint(point, MONITOR_DEFAULTTONEAREST) or 0))
        return found[1] if found else None

    def bring_to_top(self, hwnd: int) -> None:
        self.user32.BringWindowToTop(wintypes.HWND(hwnd))

    def set_foreground(self, hwnd: int) -> bool:
        return bool(self.user32.SetForegroundWindow(wintypes.HWND(hwnd)))

    def attach_and_set(self, hwnd: int) -> bool:
        return attach_and_set(hwnd)
