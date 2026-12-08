"""The Today side panel docked at its edge (release 5.178, the design workspace's ``docs/mods/today-docked-plan.md``,
decisions 833 to 835): the panel's half of it, beside ``docrepo/appbar.py``, which talks to Windows.

**Dock at this edge**, a ticked line on the panel's top-line menu (kept in ``app_state`` as ``today_panel_docked``, off to
start), registers the panel as an app bar on its side of its screen, for its width at rest and the screen's full height:
maximised and snapped windows stop at it, and the panel fills the strip. Under the pointer it still widens over the other
windows; the strip stays the width at rest. The grip's drag, a drag to the other side and Move to next screen move the
strip; closing the panel, unticking the line and quitting give it back (and ``atexit``, should Python end another way).
While another program is full screen the panel hides and the strip stays, as Windows lets a full-screen window cover an
app bar. A refusal at any step floats the panel, unticks the line and says so. Not on Windows, or offscreen, docking does
nothing and the line is greyed.

Every Windows call goes through one ``api`` object (``appbar.WindowsApi``); ``API``, here, is the stand-in tests put in its
place. Nothing here ever docks on this computer: the tests run offscreen, with the stand-in.

Release 5.241 (the design workspace's ``docs/mods/group-b-2026-12-03-plan.md``, decisions 1071 and 1072, amending 833's
strip for this case): **Stay wide while docked**, a ticked line right under Dock at this edge (``today_panel_docked_wide``
in ``app_state``, off to start; greyed unless the panel is docked or can be), asks Windows for a strip the panel's width
widened, and pins the panel wide (``Hover.pin``): windows stop at its wide edge and it never narrows, Esc and closing
included. The grip then sets the width widened and moves the strip. A refusal of the wider strip is a refusal as any:
the panel floats and Dock at this edge is unticked, while Stay wide keeps its tick for next time. Undocked, the tick does
nothing. Decision 1074: the two Resets on the top line's menu move a docked strip too.
"""
from __future__ import annotations

import atexit
import contextlib
import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import QRect
from PySide6.QtGui import QGuiApplication

from docrepo import appbar, db
from docrepo.panel_rules import Rect, dock_rect
from docrepo.ui import look

if TYPE_CHECKING:
    from docrepo.ui.today_panel import TodayPanel

log = logging.getLogger(__name__)

#: Whether the owner ticked Dock at this edge (decision 833), in ``app_state``.
DOCKED_KEY = "today_panel_docked"
LINE = "Dock at this edge"
REFUSED = "Couldn't dock here, so it's floating."
#: Whether the owner ticked Stay wide while docked (release 5.241, decision 1071), in ``app_state``.
WIDE_KEY = "today_panel_docked_wide"
WIDE_LINE = "Stay wide while docked"
WIDE_TIP = "Docked at its wide width: windows stop at it, and it doesn't narrow. Drag its edge to set the width."
#: Dock at this edge's tooltip, since release 5.241 saying when it doesn't widen over them.
DOCK_TIP = ("Maximised windows stop at the panel, as at the taskbar. It still widens over them under the pointer, unless "
            "it stays wide.")
#: The stand-in for Windows that tests put here. None: Windows' own, where there is one (``appbar.system_api``).
API: appbar.Api | None = None


def api() -> appbar.Api | None:
    """What talks to Windows, or None where docking does nothing (decision 835)."""
    return API if API is not None else appbar.system_api(QGuiApplication.platformName())


class Dock:
    """One panel's strip: whether it's wanted, the app bar, and the strip Windows gave (in Windows' pixels)."""

    def __init__(self, panel: TodayPanel) -> None:
        self.panel = panel
        self.bar: appbar.AppBar | None = None
        self.strip: appbar.Box | None = None
        self._atexit = False

    # ---- the owner's tick ----
    def wanted(self) -> bool:
        return db.get_state(self.panel.ctx.conn, DOCKED_KEY) == "1"

    def can(self) -> bool:
        """Whether the line can be ticked: on Windows' own desktop only."""
        return api() is not None

    def set_wanted(self, on: bool) -> None:
        """The line ticked or unticked: docked at once, or the strip given back, and the panel placed again."""
        self.panel.ctx.keep_state(DOCKED_KEY, "1" if on else "0")
        if on:
            self.dock()
        else:
            self.undock()
        self.panel.place_window(animate=False)

    # ---- Stay wide while docked (release 5.241, decisions 1071 and 1072) ----
    def wide_wanted(self) -> bool:
        """Whether the owner ticked Stay wide while docked. It does nothing until the panel is docked."""
        return db.get_state(self.panel.ctx.conn, WIDE_KEY) == "1"

    def stays_wide(self) -> bool:
        """Docked, with Stay wide ticked: the strip is the width widened and the panel is pinned wide."""
        return self.strip is not None and self.wide_wanted()

    def width(self) -> int:
        """The strip's width in Qt's pixels: the width widened while it stays wide, else the width at rest (decision 833)."""
        return self.panel.wide_width() if self.wide_wanted() else self.panel.rest_width()

    def set_wide(self, on: bool) -> None:
        """Stay wide ticked or unticked: kept; docked, the strip asked for again at the new width, which pins the panel
        wide or lets it narrow; then the panel placed again."""
        self.panel.ctx.keep_state(WIDE_KEY, "1" if on else "0")
        if self.strip is not None:
            self.dock()
        self.panel.place_window(animate=False)

    # ---- Windows ----
    def dock(self) -> bool:
        """Ask Windows for the strip at the panel's side of its screen, its width at rest, or its width widened while it
        stays wide (release 5.241): registered once, moved after. True when it's docked, the panel then pinned wide or not
        as Stay wide says; a refusal floats the panel, unpinned and with its round corners back, unticks the line and says
        so (decision 835)."""
        if not self.wanted() or not self.panel.user_open:
            return False
        talk = api()
        if talk is None:
            return False
        screen = self.panel._screen()
        ratio = screen.devicePixelRatio()
        g = screen.geometry()
        native = Rect(g.x(), g.y(), round(g.width() * ratio), round(g.height() * ratio))
        r = dock_rect(native, self.panel.place_.side, round(self.width() * ratio))
        if self.bar is None:
            self.bar = appbar.AppBar(int(self.panel.winId()), talk)
            if not self._atexit:
                atexit.register(self.undock)  # should Python end without aboutToQuit (decision 835)
                self._atexit = True
        got = self.bar.dock(appbar.Box(r.x, r.y, r.right, r.bottom), self.panel.place_.side)
        if got is None:
            self.strip = None
            self.panel.ctx.keep_state(DOCKED_KEY, "0")
            look.square(self.panel, False)  # floating, its corners round again (release 5.241; 5.178 left them square)
            self.panel.pin_wide(False)  # floating, it widens and narrows as before (release 5.241)
            self.panel.tell_state(REFUSED, None)
            log.info("Today panel: docking refused; floating")
            return False
        self.strip = got
        look.square(self.panel, True)  # square against the screen's edge (release 5.187)
        self.panel.pin_wide(self.wide_wanted())  # wide for good while it stays wide (release 5.241, decision 1072)
        return True

    def undock(self) -> None:
        """Give the strip back, and let the panel narrow again (release 5.241); nothing when there's none."""
        if self.bar is not None:
            self.bar.undock()
            with contextlib.suppress(RuntimeError):  # at exit the panel may be gone already
                look.square(self.panel, False)
                self.panel.pin_wide(False)
        self.strip = None

    def rect(self) -> QRect | None:
        """The strip in Qt's pixels, for the panel's place: Qt keeps a screen's top left and scales its size."""
        if self.strip is None:
            return None
        screen = self.panel._screen()
        g, ratio = screen.geometry(), screen.devicePixelRatio()
        s = self.strip

        def back(value: int, origin: int) -> int:
            return origin + round((value - origin) / ratio)

        left, top = back(s.left, g.x()), back(s.top, g.y())
        return QRect(left, top, back(s.right, g.x()) - left, back(s.bottom, g.y()) - top)

    def moved(self) -> None:
        """The panel's place or width at rest changed, or its width widened while it stays wide (release 5.241): the strip
        moves with it, at the width now wanted."""
        if self.strip is not None or (self.wanted() and self.panel.user_open):
            self.dock()
