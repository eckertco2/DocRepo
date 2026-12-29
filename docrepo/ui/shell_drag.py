"""A file or a folder dragged out as File Explorer drags it (release 5.321, the design workspace's
``docs/mods/email-notes-2026-12-28-plan.md``, decision 1582): on Windows the drag carries the shell's own data object for
the path, the very one File Explorer makes, rather than the plainer one Qt makes from a URL. Qt's also offers the path as
text, and a program that looks for text first takes that instead of the file (likely what Outlook did, not proved here).

- **The object** (``data_object``): the path's shell item, asked of its folder (``IShellFolder.GetUIObjectOf``) through
  pywin32. It holds the file in Explorer's formats (``CF_HDROP`` and the shell's own), and no text. DocRepo's mark is put
  on it, so the window a drag came from still refuses it (``file_drag.came_from``).
- **The drag** (``drag``): ``DoDragDrop`` offering the copy only, ended by ``DropSource``: Esc or the right button cancels,
  and letting go of the left button drops. What the target says it did isn't read.
- **When it can't** (not Windows, no pywin32, a path the shell doesn't know): ``drag`` says so before anything starts, and
  ``file_drag.start`` drags as it did, through Qt.

- **It never waits on the network** (``items_of``): the shell looks at a path as it makes its item, and a server that's gone
  holds that for most of a minute. A network path is looked at on a thread of its own, for ``WAIT_S`` at most; a file that
  hasn't answered goes by its name alone, still with no text. When the button came up meanwhile, no drag starts.

Nothing here writes, opens or moves a file, and the clipboard isn't touched. ``available`` is False offscreen, so no test
starts a real drag; ``do_drag`` is the one call that would, and tests replace it.
"""
from __future__ import annotations

import logging
import ntpath
import sys
import threading
from collections.abc import Callable, Sequence

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QCursor, QGuiApplication, QMouseEvent
from PySide6.QtWidgets import QApplication, QWidget

try:
    import pythoncom
except ImportError:  # not Windows, or no pywin32: Qt's own drag is used
    pythoncom = None

log = logging.getLogger(__name__)

#: OLE's answers to "does the drag go on?" and "which pointer?" (winerror's DRAGDROP_S_…), and the buttons' key states.
S_OK, S_DROP, S_CANCEL, S_DEFAULT_CURSORS = 0, 0x40100, 0x40101, 0x40102
MK_LBUTTON, MK_RBUTTON = 0x1, 0x2
#: The longest a drag waits for a server to say a file is there, in seconds.
WAIT_S = 0.3
#: OLE's copy effect: the one this offers (decision 1081's rule, a copy and never a move).
DROPEFFECT_COPY = 1


def available() -> bool:
    """Whether a drag can go through the shell: Windows' own desktop (never offscreen) and pywin32."""
    return sys.platform == "win32" and pythoncom is not None and QGuiApplication.platformName() == "windows"


def on_network(path: str) -> bool:
    """Whether a path may be on another computer: a server's (``\\\\server\\share``), or a drive letter Windows maps to one, or
    maps to nothing now. Read from Windows' own table of names, so no server is asked."""
    import win32file

    for _ in range(8):  # a letter may stand for a folder on another (subst)
        if path.startswith(("\\\\?\\", "\\??\\")):
            path = path[4:]
            if path[:4].upper() == "UNC\\":
                return True
        if path.startswith("\\\\"):
            return True
        if path[1:2] != ":":
            return True
        try:
            path = win32file.QueryDosDevice(path[:2]).split("\0")[0]
        except win32file.error:
            return True
        if not path.startswith("\\??\\"):
            return ";" in path or "redirector" in path.lower() or path.lower().startswith("\\device\\mup")
    return True


def parse(path: str) -> list[bytes]:
    """A path as the shell knows it, its folders and itself. It looks at the disk, so a server that's gone can hold it for most
    of a minute: a network path is only parsed on ``_asked``'s thread."""
    from win32com.shell import shell

    return shell.SHParseDisplayName(path, 0)[0]


def parse_unseen(path: str) -> list[bytes]:
    """A file's path as the shell knows it without looking at any disk or server (``SHSimpleIDListFromPath``): its name only,
    with no size or date, and always as a file."""
    import ctypes

    from win32com.shell import shell

    windows, ole = ctypes.WinDLL("shell32"), ctypes.WinDLL("ole32")
    windows.SHSimpleIDListFromPath.argtypes, windows.SHSimpleIDListFromPath.restype = [ctypes.c_wchar_p], ctypes.c_void_p
    windows.ILGetSize.argtypes = ole.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    at = windows.SHSimpleIDListFromPath(path)
    if not at:
        raise OSError("The shell can't name that path.")
    try:
        return shell.StringAsPIDL(ctypes.string_at(at, windows.ILGetSize(at)))
    finally:
        ole.CoTaskMemFree(at)


#: The thread asking a server, kept so a second drag doesn't wait on one that's already not answering.
_asking: threading.Thread | None = None


def _asked(paths: Sequence[str]) -> list[list[bytes]] | None:
    """``parse`` of network paths on a thread of their own, or None when they don't answer within ``WAIT_S``. Only names (bytes)
    come back from it, never a COM object."""
    global _asking
    if _asking is not None and _asking.is_alive():
        return None
    out: list[list[bytes]] = []

    def ask() -> None:
        pythoncom.CoInitialize()
        try:
            out.extend([parse(p) for p in paths])
        except Exception as e:  # noqa: BLE001 - pywin32's com_error: not there, or not reached
            log.info("A network path didn't parse (%s).", type(e).__name__)
        finally:
            pythoncom.CoUninitialize()

    _asking = threading.Thread(target=ask, name="drag-path", daemon=True)
    _asking.start()
    _asking.join(WAIT_S)
    return out if not _asking.is_alive() and len(out) == len(paths) else None


def items_of(paths: Sequence[str], folder: bool = False) -> list[list[bytes]]:
    """Each path as the shell knows it, never waiting on a server for more than ``WAIT_S``. A server's file that doesn't
    answer goes by its name alone; a folder, or a mapped drive's, that doesn't raises."""
    if not any(on_network(p) for p in paths):
        return [parse(p) for p in paths]
    found = _asked(paths)
    if found is not None:
        return found
    if folder or not all(p.startswith("\\\\") for p in paths):
        raise TimeoutError("The network didn't answer in time.")
    return [parse_unseen(p) for p in paths]


def data_object(paths: Sequence[str], marks: dict[str, bytes] | None = None, folder: bool = False):
    """The shell's own data object for files or folders in one folder, with ``marks`` (a format's name and its bytes) put
    on it; ``folder`` when they're folders. Raises when the shell can't make one: a path on this computer that isn't there,
    one that didn't answer (``items_of``), or paths in different folders."""
    import win32clipboard
    from win32com.shell import shell

    items = items_of(paths, folder)
    parent = items[0][:-1]
    # by the paths too: the shell's name for a folder holds the time it last changed, so one that changes between two looks
    # (a file just saved beside them) seems to be two folders
    homes = {ntpath.dirname(ntpath.normcase(ntpath.normpath(p))) for p in paths}
    if len(homes) > 1 and any(i[:-1] != parent for i in items):
        raise ValueError("The shell drags files from one folder at a time.")
    desktop = shell.SHGetDesktopFolder()
    folder = desktop.BindToObject(parent, None, shell.IID_IShellFolder) if parent else desktop
    made = folder.GetUIObjectOf(0, [i[-1:] for i in items], pythoncom.IID_IDataObject, 0)
    obj = made[1] if isinstance(made, tuple) else made
    for name, raw in (marks or {}).items():
        medium = pythoncom.STGMEDIUM()
        medium.set(pythoncom.TYMED_HGLOBAL, raw)
        # RegisterClipboardFormat only gives the name its number: the clipboard itself isn't opened
        obj.SetData((win32clipboard.RegisterClipboardFormat(name), None, pythoncom.DVASPECT_CONTENT, -1,
                     pythoncom.TYMED_HGLOBAL), medium, True)
    return obj


class DropSource:
    """OLE's ``IDropSource``, as Windows asks a drag's owner whether it goes on. ``dropped``: let go, not cancelled."""

    _com_interfaces_ = [pythoncom.IID_IDropSource] if pythoncom else []
    _public_methods_ = ["QueryContinueDrag", "GiveFeedback"]

    def __init__(self) -> None:
        self.dropped = False

    def QueryContinueDrag(self, escape: int, keys: int) -> int:  # noqa: N802 - OLE's name
        if escape or keys & MK_RBUTTON:
            return S_CANCEL
        if not keys & MK_LBUTTON:
            self.dropped = True
            return S_DROP
        return S_OK

    def GiveFeedback(self, effect: int) -> int:  # noqa: N802 - OLE's name
        return S_DEFAULT_CURSORS


def do_drag(obj, source: DropSource) -> None:
    """Windows' own drag loop, until it's let go or cancelled; a copy only. Tests replace it: it's a real drag."""
    from win32com.server.util import wrap

    pythoncom.DoDragDrop(obj, wrap(source, pythoncom.IID_IDropSource), DROPEFFECT_COPY)


def _button_down() -> bool:
    """Whether the main mouse button is down now, on whichever side Windows has it."""
    import win32api
    import win32con

    swapped = win32api.GetSystemMetrics(win32con.SM_SWAPBUTTON)
    return bool(win32api.GetAsyncKeyState(win32con.VK_RBUTTON if swapped else win32con.VK_LBUTTON) & 0x8000)


#: Asked just before a drag starts: a drag begun after the button came up would drop at once, wherever the pointer is. Tests
#: replace it.
button_down: Callable[[], bool] = _button_down


def _let_go(widget: QWidget) -> None:
    """The left button's release, which Windows' loop kept: given to the window the drag began in, as Qt's own drag does,
    so the widget pressed isn't left waiting for it."""
    window = widget.window().windowHandle()
    if window is None:
        return
    at = QCursor.pos()
    QApplication.postEvent(window, QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(window.mapFromGlobal(at)), QPointF(at),
                                               Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))


def drag(widget: QWidget, paths: Sequence[str], marks: dict[str, bytes] | None = None, folder: bool = False) -> bool:
    """Drag files or folders out as File Explorer does. False when the shell made no object for them, with nothing
    started, so the caller can drag another way; True once a drag has run, whatever came of it, or when the button came up
    before one could start, so none should."""
    if not paths or not available():
        return False
    try:
        obj = data_object(paths, marks, folder)
    except Exception as e:  # noqa: BLE001 - pywin32's com_error, or a pidl it can't read: Qt's drag instead
        log.info("The shell made no drag for a file (%s); Qt's is used.", type(e).__name__)
        return not button_down()
    if not button_down():
        return True
    source = DropSource()
    try:
        do_drag(obj, source)
    except Exception as e:  # noqa: BLE001 - the target failed, or the loop did: the drag is over, and isn't tried again
        log.warning("A drag out ended with an error (%s).", type(e).__name__)
    if source.dropped:
        try:
            _let_go(widget)
        except RuntimeError:  # the window was closed while the drag ran
            pass
    return True
