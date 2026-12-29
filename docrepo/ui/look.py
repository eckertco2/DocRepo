"""Which look the windows wear, and the parts of it that come and go: help text and key tips.

The visual overhaul (releases 5.10 to 5.16) made the look DocRepo wears; release 5.179 retired the one it replaced (the
redesign's decision 840). Help text, the ⓘ buttons and key badges show only with Show hints on (decision 7). Keys live in
tooltips, menus, F1 and the command palette; holding Alt shows each control's letter key, and holding Ctrl for half a
second shows the Ctrl shortcuts (decision 5).
"""
from __future__ import annotations

import ctypes
import sys
import weakref
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QApplication, QDialog, QLabel, QMenu, QWidget
from shiboken6 import isValid

from docrepo.ui import tokens, window_kinds


@dataclass
class Look:
    hints: bool = False    # Show hints: help text, ⓘ buttons and key badges
    app_sheet: bool = False  # the style sheet is set on the application, so windows needn't set it again

    @property
    def show_help(self) -> bool:
        """Whether help text, ⓘ buttons and key badges show: Show hints alone (release 5.179)."""
        return self.hints


LOOK = Look()
_gated: "weakref.WeakSet[QWidget]" = weakref.WeakSet()


def configure(hints: bool) -> None:
    """Set Show hints from Settings, before any window is made."""
    LOOK.hints = hints


def set_hints(on: bool) -> None:
    """Show hints, at once, in every window.

    A gated widget whose window Qt has deleted can still be held by Python a while, so it's still in the set: it's let
    go, not touched (release 5.236).
    """
    LOOK.hints = on
    for w in list(_gated):
        if isValid(w):
            w.apply_gate()
        else:
            _gated.discard(w)


class _Gate:
    """A widget that shows only when help is shown. Its code still shows and hides it as before; that's remembered, and
    applied whenever help is on."""

    def _init_gate(self) -> None:
        self._wanted = True
        _gated.add(self)  # type: ignore[arg-type]

    def setVisible(self, visible: bool) -> None:  # noqa: N802 - Qt's name
        self._wanted = visible
        super().setVisible(visible and LOOK.show_help)  # type: ignore[misc]

    def apply_gate(self) -> None:
        super().setVisible(self._wanted and LOOK.show_help)  # type: ignore[misc]


class Help(_Gate, QLabel):
    """Help text: what a field is for, what to type, which keys do what. Shown only with Show hints on (decision 7)."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("help")
        self.setWordWrap(True)
        self._init_gate()
        if not LOOK.show_help:
            QLabel.setVisible(self, False)


class KeyBadge(_Gate, QLabel):
    """A key printed beside a control, such as "Alt+N". Shown only with Show hints on."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("hotkey")
        self._init_gate()
        if not LOOK.show_help:
            QLabel.setVisible(self, False)


def tip(widget: QWidget, text: str, key: str = "") -> None:
    """A control's tooltip: what it does, then its key, such as "Save (Ctrl+Enter)"."""
    widget.setToolTip(f"{text} ({key})" if key else text)


def paint_focus_ring(p: QPainter, rect: QRect) -> None:
    """The keyboard's focus ring (decision 11, release 5.57): a 2 px accent ring with a 1 px white line inside it, as Windows
    draws its own, so it also shows on a button filled with the accent."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(Qt.BrushStyle.NoBrush)
    box = QRectF(rect)
    p.setPen(QPen(QColor(tokens.colour("accent")), 2))
    p.drawRoundedRect(box.adjusted(1, 1, -1, -1), tokens.RADIUS, tokens.RADIUS)
    p.setPen(QPen(QColor(tokens.colour("content")), 1))
    p.drawRoundedRect(box.adjusted(2.5, 2.5, -2.5, -2.5), tokens.RADIUS - 2, tokens.RADIUS - 2)
    p.restore()


class FocusRing(QWidget):
    """The ring on one control: a child that lies over it and lets the mouse through. Its own small widget, not a style's, so
    painting everything else costs nothing extra."""

    def __init__(self, target: QWidget) -> None:
        super().__init__(target)
        self.setObjectName("focusRing")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        target.installEventFilter(self)
        self.setGeometry(target.rect())
        self.show()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt's name
        if event.type() == QEvent.Type.Resize:
            self.setGeometry(watched.rect())  # type: ignore[attr-defined]
        elif event.type() == QEvent.Type.MouseButtonPress:  # the mouse has taken over
            self.hide()
        return False

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        paint_focus_ring(p, self.rect())
        p.end()


class _FocusWatcher(QObject):
    """Puts the ring on a button or tick box that the keyboard gave focus to. Qt marks a window when its focus moves by Tab or a
    shortcut, but never takes that mark off, so a click takes it off here and shows no ring. A control that paints its own (the
    property ``paintsFocus``) is left alone, and text boxes have their accent edge."""

    def __init__(self, app: QApplication) -> None:
        super().__init__(app)
        self.ring: FocusRing | None = None
        app.focusChanged.connect(self.changed)

    def changed(self, _old: QWidget | None, now: QWidget | None) -> None:
        if self.ring is not None:
            try:
                self.ring.hide()
                self.ring.deleteLater()
            except RuntimeError:  # its control has gone, and took it along
                pass
            self.ring = None
        if now is not None and QApplication.mouseButtons() != Qt.MouseButton.NoButton:
            now.window().setAttribute(Qt.WidgetAttribute.WA_KeyboardFocusChange, False)
        if (isinstance(now, QAbstractButton) and not now.property("paintsFocus")
                and now.window().testAttribute(Qt.WidgetAttribute.WA_KeyboardFocusChange)):
            self.ring = FocusRing(now)


_watcher: list[_FocusWatcher] = []


def watch_focus(app: QApplication) -> None:
    """Show the keyboard's focus ring in every window, from now on."""
    if not _watcher:
        _watcher.append(_FocusWatcher(app))
    _TipsHub.start(app)  # and it dresses each window as it shows


_KEYS = (QEvent.Type.KeyPress, QEvent.Type.KeyRelease, QEvent.Type.WindowDeactivate, QEvent.Type.ApplicationDeactivate)
#: Windows 11's desktop window manager: a window's corners, and its title bar's colour. Windows 10 refuses both, and nothing changes.
DWMWA_WINDOW_CORNER_PREFERENCE, DWMWA_CAPTION_COLOR = 33, 35
#: A window's frame and title bar drawn dark by Windows (release 5.194, the dark theme), Windows 11 and Windows 10's later builds.
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
#: The corners asked for (release 5.181, the redesign's decision 846): a popup's are Windows' full round ones, as anything
#: that floats is rounded at 12 px; ``DWMWCP_ROUNDSMALL`` is kept for whoever needs the small ones.
DWMWCP_ROUND, DWMWCP_ROUNDSMALL = 2, 3
#: A floating surface's edge, in Windows' own colour field, and the square corners of a strip docked at the screen's edge
#: (release 5.187, decision 862).
DWMWA_BORDER_COLOR, DWMWCP_DONOTROUND = 34, 1


def dwm_set(window: QWidget, attribute: int, value: int) -> bool:
    """Ask Windows to set one of a window's attributes. Whether it did, which only the look depends on."""
    if sys.platform != "win32" or QGuiApplication.platformName() != "windows" or window.testAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen):
        return False
    number = ctypes.c_int(value)
    return ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(int(window.winId())), attribute, ctypes.byref(number), ctypes.sizeof(number)) == 0


def _colorref(name: str) -> int:
    """A token's colour as Windows takes it: red in the low byte."""
    c = QColor(tokens.colour(name))
    return c.red() | c.green() << 8 | c.blue() << 16


def floating(window: QWidget) -> None:
    """Mark a window as a floating surface (release 5.187, decision 862, one floating design): something that lies over
    another window for a moment or stays on top of it, such as the pinned window, the Today panel, Quick edit or a
    confirmation. As it shows, ``dress_window`` asks Windows for its round corners and an edge in ``stroke_strong``, as it
    does for popups and menus, which it knows by their window type. Its style rule keeps a square 1 px edge, which Windows
    clips where it rounds."""
    window.setProperty("floating", True)


def square(window: QWidget, on: bool) -> None:
    """Square a floating window's corners, or round them again: the Today panel docked against the screen's edge is square."""
    dwm_set(window, DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_DONOTROUND if on else DWMWCP_ROUND)


def dress_window(window: QWidget) -> None:
    """As a window shows (release 5.59): a popup, a menu or a window marked ``floating`` gets Windows 11's round corners (the
    full ones since release 5.181, decision 846) and an edge in ``stroke_strong`` (release 5.187, decision 862); any other
    window a title bar in the base colour, so there's no seam between it and the toolbar under it. Every window's frame is
    Windows' dark one in the dark theme (release 5.194, decision 869)."""
    dwm_set(window, DWMWA_USE_IMMERSIVE_DARK_MODE, 1 if tokens.theme() == "dark" else 0)
    if (window.windowType() in (Qt.WindowType.Popup, Qt.WindowType.ToolTip, Qt.WindowType.SplashScreen)
            or isinstance(window, QMenu) or window.property("floating")):
        dwm_set(window, DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_ROUND)
        dwm_set(window, DWMWA_BORDER_COLOR, _colorref("stroke_strong"))
    else:
        dwm_set(window, DWMWA_CAPTION_COLOR, _colorref("base"))
        if isinstance(window, QDialog):
            window_kinds.follow(window)  # the icon and line of the window it's over (release 5.323, decision 1594)


class _TipsHub(QObject):
    """One application-wide watcher for the key tips, whatever the number of windows: it hands key events to the tips of
    the window that has the keyboard, and lets every other event straight through."""

    _instance: "_TipsHub | None" = None

    def __init__(self) -> None:
        super().__init__()
        self.tips: "weakref.WeakSet[KeyTips]" = weakref.WeakSet()

    @classmethod
    def join(cls, tips: "KeyTips") -> None:
        app = QApplication.instance()
        if app is None:
            return
        cls.start(app)
        cls._instance.tips.add(tips)

    @classmethod
    def start(cls, app: QApplication) -> None:
        if cls._instance is None:
            cls._instance = _TipsHub()
            app.installEventFilter(cls._instance)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        kind = event.type()
        if kind == QEvent.Type.Show:
            # isinstance, not isWidgetType: PySide can hand over a stale wrapper of another type (a layout's QWidgetItem)
            # when a new window takes the address of something gone, and the filter mustn't raise (release 5.236).
            if isinstance(watched, QWidget) and watched.isWindow():
                dress_window(watched)
                from docrepo.ui import motion

                motion.rise(watched)  # a popup's rise (release 5.195, decision 870): nothing when motion is off
            return False
        if kind not in _KEYS:
            return False
        active = QApplication.activeWindow()
        for tips in list(self.tips):
            if tips.window is active or tips._shown:
                tips.key_event(event)
        return False


class KeyTips(QObject):
    """The key tips over one window (decision 5): holding Alt shows each registered control's letter key, Windows-style,
    and holding Ctrl for half a second shows the Ctrl shortcuts. Only visible controls get a tip."""

    CTRL_DELAY_MS = 500

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self.window = window
        self.alt: list[tuple[QWidget, str, str]] = []
        self.ctrl: list[tuple[QWidget, str, str]] = []
        self._labels: list[QLabel] = []
        self._shown = ""
        self._ctrl_timer = QTimer(self)
        self._ctrl_timer.setSingleShot(True)
        self._ctrl_timer.setInterval(self.CTRL_DELAY_MS)
        self._ctrl_timer.timeout.connect(lambda: self.show_tips("ctrl"))
        _TipsHub.join(self)

    def add(self, widget: QWidget, key: str, ctrl: bool = False, group: str = "") -> None:
        (self.ctrl if ctrl else self.alt).append((widget, key, group))

    def clear(self, group: str) -> None:
        """Forget a group's tips, such as the detail pane's commands when it's drawn again."""
        self.alt = [x for x in self.alt if x[2] != group]
        self.ctrl = [x for x in self.ctrl if x[2] != group]

    def show_tips(self, kind: str) -> None:
        if not self.window.isVisible() or not self.window.isActiveWindow():
            return
        self.hide_tips()
        self._shown = kind
        for widget, key, _group in self.alt if kind == "alt" else self.ctrl:
            if not widget.isVisible() or not widget.isVisibleTo(self.window):
                continue
            label = QLabel(key, self.window)
            label.setObjectName("keyTip")
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            label.adjustSize()
            corner = widget.mapTo(self.window, QPoint(widget.width(), 0))
            label.move(max(0, corner.x() - label.width() + 4), max(0, corner.y() - label.height() // 2))
            label.show()
            label.raise_()
            self._labels.append(label)

    def hide_tips(self) -> None:
        for label in self._labels:
            label.deleteLater()
        self._labels.clear()
        self._shown = ""

    def key_event(self, event) -> None:
        """A key event while this window has the keyboard (from ``_TipsHub``)."""
        kind = event.type()
        if kind == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Alt and not event.isAutoRepeat():
                self.show_tips("alt")
            elif key == Qt.Key.Key_Control and not event.isAutoRepeat():
                self._ctrl_timer.start()
            elif key not in (Qt.Key.Key_Alt, Qt.Key.Key_Control):
                self._ctrl_timer.stop()
                if self._shown == "ctrl":
                    self.hide_tips()
        elif kind == QEvent.Type.KeyRelease:
            if event.key() in (Qt.Key.Key_Alt, Qt.Key.Key_Control) and not event.isAutoRepeat():
                self._ctrl_timer.stop()
                if self._shown:
                    self.hide_tips()
        elif self._shown:  # the window or the app lost the keyboard
            self._ctrl_timer.stop()
            self.hide_tips()
