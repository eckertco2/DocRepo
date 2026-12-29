"""Listens for what the owner uses, for ``usage_count`` (release 5.322, the design workspace's
``docs/mods/email-notes-2026-12-28-plan.md``, decisions 1586, 1587 and 1590).

It hears the application's events through the one filter there already is (``app.IdleWatch``), so no window needs a line of
its own: a button or a menu's line clicked, a shortcut, a window that opens, something dropped. What it hears is looked up in
``usage_names``' tables, and only a name from there is counted; the words on the button or the line are dropped at once. A
key typed into a box isn't looked at, but for the notes' own Ctrl and Alt chords. It never stops an event.

``begin`` starts it, from ``app.run`` alone: a test or a command that makes an app never counts, nor does Qt offscreen."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QKeySequenceEdit,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QTextEdit,
    QWidget,
)

from docrepo import usage_count, usage_names

if TYPE_CHECKING:
    from docrepo.app import CaptureApp, IdleWatch

log = logging.getLogger(__name__)

#: The events it hears; the filter passes it no others.
HEARD = frozenset({QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick, QEvent.Type.KeyPress,
                   QEvent.Type.ShortcutOverride, QEvent.Type.Shortcut, QEvent.Type.Show, QEvent.Type.Drop})
#: How often the window in front is read, and how long without a key or the mouse before it isn't counted, in seconds.
LOOK_EVERY = 5
IDLE = 60
FLUSH_MINUTES = 10
_CHORD = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier
_ENTER = (Qt.Key.Key_Return, Qt.Key.Key_Enter)
#: Keys that do nothing by themselves.
_HELD = frozenset({Qt.Key.Key_Shift, Qt.Key.Key_Control, Qt.Key.Key_Alt, Qt.Key.Key_AltGr, Qt.Key.Key_Meta, Qt.Key.Key_CapsLock,
                   Qt.Key.Key_NumLock, Qt.Key.Key_ScrollLock, Qt.Key.Key_unknown})


def is_box(w: QWidget) -> bool:
    """Whether typing goes into it: its letters are the owner's words, and are passed over."""
    if isinstance(w, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)):
        return not w.isReadOnly()
    return isinstance(w, QKeySequenceEdit) or isinstance(w, QComboBox) and w.isEditable()


def kind_of(widget: QObject | None) -> tuple[str, str]:
    """The kind of window ``widget`` is in, and what opening that window counts, by class: a menu, the palette or a
    question is its parent's."""
    w = widget.window() if isinstance(widget, QWidget) else None
    for _ in range(8):
        if w is None:
            break
        kind, opens = usage_names.class_of(c.__name__ for c in type(w).__mro__)
        if kind:
            return kind, opens
        parent = w.parentWidget()
        w = parent.window() if parent is not None else None
    return usage_names.OTHER, ""


def where() -> str:
    """The kind of the window in front, or "outside" when it isn't one of DocRepo's."""
    w = QApplication.activeWindow()
    return kind_of(w)[0] if w is not None else "outside"


class UsageWatch:
    """The counter that's running, its timers, and the ears of ``IdleWatch``."""

    def __init__(self, app: CaptureApp, idle: IdleWatch) -> None:
        self.app, self.idle = app, idle
        self.counter = usage_count.Counter(lambda: app.ctx.now().date(), where=where)
        self.last_look = self.counter.clock()
        #: The key press heard last, by Qt's time for it: one its widget leaves goes to the widget it's in, and is heard again.
        self.last_key = (0, 0)
        #: A shortcut's key is held down: Qt runs the shortcut again, and says so only just before.
        self.held = False
        self.look_timer = QTimer()
        self.look_timer.setInterval(LOOK_EVERY * 1000)
        self.look_timer.timeout.connect(self.look)
        self.flush_timer = QTimer()
        self.flush_timer.setInterval(FLUSH_MINUTES * 60_000)
        self.flush_timer.timeout.connect(self.flush)

    def start(self) -> None:
        try:
            usage_count.tidy(self.app.ctx.fs, self.app.ctx.data_root)
        except (OSError, ValueError) as e:
            self.counter.trouble("the usage counts weren't tidied", e)
        browse = getattr(self.app, "browse", None)
        if browse is not None:  # the view already there wasn't opened by the next press
            self.counter.view = browse.view
        usage_count.active = self.counter
        self.idle.listener = self.heard
        self.look_timer.start()
        self.flush_timer.start()

    def stop(self) -> None:
        self.look()
        self.idle.listener = None
        usage_count.active = None
        self.look_timer.stop()
        self.flush_timer.stop()
        self.flush()

    def flush(self) -> None:
        try:
            self.counter.flush(self.app.ctx.fs, self.app.ctx.data_root)
        except Exception as e:  # noqa: BLE001 - counting never stops DocRepo
            self.counter.trouble("the usage counts weren't written", e)

    # ---- the window in front ----
    def look(self) -> None:
        """The seconds since the last look go to the window in front, unless there's been no key or mouse for a minute. A
        gap longer than two looks (the computer asleep) counts as one."""
        try:
            now = self.counter.clock()
            gone, self.last_look = now - self.last_look, now
            w = QApplication.activeWindow()
            if w is not None and self.idle.idle_for() < IDLE:
                self.counter.in_front(kind_of(w)[0], min(gone, LOOK_EVERY * 2))
        except Exception as e:  # noqa: BLE001
            self.counter.trouble("the window in front wasn't counted", e)

    # ---- what's heard ----
    def heard(self, watched: QObject, event: QEvent) -> None:
        try:
            self._heard(watched, event)
        except Exception as e:  # noqa: BLE001 - nothing it hears is ever stopped by it
            self.counter.trouble("a press wasn't counted", e)

    def _heard(self, watched: QObject, event: QEvent) -> None:
        kind = event.type()
        c = self.counter
        if kind == QEvent.Type.ShortcutOverride:
            self.held = event.isAutoRepeat()
            return
        if kind == QEvent.Type.Shortcut:
            if not event.isAmbiguous() and not self.held:
                window = where()
                c.begin("key", window)
                keys = QKeySequence(event.key()).toString(QKeySequence.SequenceFormat.PortableText)
                self._count(usage_names.key_feature(window, keys))
            return
        if not isinstance(watched, QWidget):  # the window's own copy of an event, before its widget's
            return
        if kind == QEvent.Type.Show:
            if watched.isWindow() and not event.spontaneous():
                opens = usage_names.class_of(x.__name__ for x in type(watched).__mro__)[1]
                if opens:
                    c.opened(opens)
        elif kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            c.begin("click", kind_of(watched)[0])
        elif kind == QEvent.Type.MouseButtonRelease:
            if isinstance(watched, QMenu):
                self._menu(watched, watched.actionAt(event.position().toPoint()))
            elif isinstance(watched, QAbstractButton) and event.button() == Qt.MouseButton.LeftButton and watched.isDown():
                self._button(watched)
        elif kind == QEvent.Type.KeyPress:
            self._key(watched, event)
        elif kind == QEvent.Type.Drop:
            c.begin("drop", kind_of(watched)[0])  # what it did is counted where it's taken: it can be refused, or be words

    def _count(self, feature: str | None) -> None:
        if feature is not None:
            self.counter.count(feature)

    def _button(self, b: QAbstractButton) -> None:
        if not b.isEnabled():
            return
        window = kind_of(b)[0]
        self.counter.begin("button", window)
        own = b.property("usage")  # a button whose words change (a chip with its count) names its feature itself (5.330)
        self._count(own if own in usage_names.FEATURES else usage_names.button_feature(window, b.text() or b.accessibleName()))

    def _menu(self, menu: QMenu, action: QAction | None) -> None:
        if action is None or not action.isEnabled() or action.isSeparator() or action.menu() is not None:
            return
        self.counter.begin("menu", kind_of(menu)[0])
        self._count(usage_names.menu_feature(self.counter.gesture.window, menu.title(), action.text()))

    def _key(self, w: QWidget, event: QEvent) -> None:
        key, mods = event.key(), event.modifiers()
        if event.isAutoRepeat() or key in _HELD:
            return
        now = (event.timestamp(), int(key))
        again, self.last_key = now[0] and now == self.last_key, now
        if again:
            return
        if isinstance(w, QMenu):
            if key in (*_ENTER, Qt.Key.Key_Space):
                self._menu(w, w.activeAction())
            return
        if isinstance(w, QAbstractButton) and (key == Qt.Key.Key_Space or key in _ENTER and isinstance(w, QPushButton)
                                               and (w.autoDefault() or w.isDefault())):  # Enter presses no other
            self._button(w)
            return
        if isinstance(w, QTextEdit) and mods & _CHORD and not w.isReadOnly():
            chord = QKeySequence(event.keyCombination()).toString(QKeySequence.SequenceFormat.PortableText)
            feature = usage_names.EDITOR.get(chord)
            self.counter.begin("key", kind_of(w)[0])
            self._count(feature)
            return
        if not is_box(w) or key in _ENTER or mods & _CHORD:
            # not what's typed in a box: only a key that could do something, so what follows it is reached by a key
            self.counter.begin("key", kind_of(w)[0])


#: The one that's running, and whether ``app.run`` has allowed any.
_running: UsageWatch | None = None
_app: CaptureApp | None = None


def begin(app: CaptureApp) -> None:
    """DocRepo has started (``app.run``): counts from now on, when the switch is on, and at quit writes what's left."""
    global _app
    if QApplication.platformName() in ("offscreen", "minimal"):
        return
    _app = app
    app.qt.aboutToQuit.connect(end)
    follow(app)


def follow(app: CaptureApp) -> None:
    """The switch in Settings: counting starts or stops at once, what's counted already written first."""
    global _running
    if app is not _app:
        return
    on = app.ctx.settings.count_usage
    if on and _running is None:
        _running = UsageWatch(app, app.idle)
        _running.start()
    elif not on and _running is not None:
        stopping, _running = _running, None
        stopping.stop()


def end() -> None:
    global _running, _app
    if _running is not None:
        stopping, _running = _running, None
        stopping.stop()
    _app = None


def flush() -> None:
    """What's counted so far written, for the page that reads it."""
    if _running is not None:
        _running.flush()
