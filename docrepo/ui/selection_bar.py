"""A bar over the words selected (release 5.282, the design workspace's docs/mods/notes-tasks-plan.md, release L, decisions
1314 and 1316: board E).

In the notes' windows (the notes page, a work window's, the capture window's text), selecting a character or more puts a
small bar over the selection's first line: Bold, Italic, Highlight (its colours on a menu), Link (Ctrl+K's box), then
Checklist, Heading (Heading 1, Heading 2, Text) and ⋯ (Underline, Strikethrough, the two lists and Make it a task). It floats
in the editor's window, as a floating surface does: over the line whenever the window has room above it, past the text's
own top edge if need be, and under the line only when the window hasn't. A selection whose first line is out of sight has
it by the caret, and with neither in sight it sits at the top of the text that is; it never leaves the window. It moves with
the editor (a page scrolled round it, a window resized) and shows once the selection is still: as the left button is let go,
or 400 ms after the last Shift with an arrow; it rises the last 6 px into place (``motion``). It goes when the selection
empties, a key is typed, the text scrolls, a right-click opens a menu, the editor is hidden or loses the caret (not to its own
menu); Esc hides it, so the first Esc in the capture window hides the bar and the window stays, and an Esc with no bar on
screen is the window's. Never in a read-only view, nor while a tile's bubbles are open. Its buttons take no focus, and run the
editor's own commands, whose keys are unchanged and named in their tooltips.

The fixed format bars it took the place of come back with Show the format bar (``config`` ``format_bar``, off by default),
in the Notes ⋯ menu and the capture window's More: ``set_fixed_bars``, which every window following it (``follow``) hears.
"""
from __future__ import annotations

import logging
import weakref
from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QTextCursor
from PySide6.QtWidgets import QApplication, QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QMenu, QToolButton, QWidget
from shiboken6 import isValid

from docrepo import markup
from docrepo.ui import motion, tokens
from docrepo.ui.icons import icon

log = logging.getLogger(__name__)

#: How long after the last Shift with an arrow the bar shows: the selection is still (decision 1314).
STILL_MS = 400
#: Board E's sizes: the bar's height, a button's, and the room between the bar and the selection's line.
HEIGHT = 36
BUTTON_W, BUTTON_H = 30, 28
GAP = 8
#: The shadow of a bar drawn in a window (board E's): 8 px down, 22 px of blur, the ``shadow`` colour at 14%.
SHADOW_Y, SHADOW_BLUR, SHADOW_ALPHA = 8, 22, 0.14
#: Keys that only hold: they never hide the bar.
_HELD = (Qt.Key.Key_Shift, Qt.Key.Key_Control, Qt.Key.Key_Alt, Qt.Key.Key_Meta, Qt.Key.Key_AltGr)
_ARROWS = (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Home, Qt.Key.Key_End,
           Qt.Key.Key_PageUp, Qt.Key.Key_PageDown)

# ---- Show the format bar (decision 1314): one switch for every window, from Settings as DocRepo starts ----
_fixed = [False]
#: Each window following the switch, to a reference to its ``apply``: a bound method held as a ``weakref.WeakMethod``, so
#: the follower (whose method it usually is) isn't kept alive by its own entry (release 5.309, decision 1492: every closed
#: work window had stayed in memory with its Model); anything else, a function or a lambda, held as it was.
_followers: weakref.WeakKeyDictionary[QObject, Callable[[], Callable[[bool], None] | None]] = weakref.WeakKeyDictionary()


def fixed_bars() -> bool:
    """Whether the fixed format bars show (Show the format bar)."""
    return _fixed[0]


def set_fixed_bars(on: bool) -> None:
    """Show the format bar on or off, at once in every window that follows it."""
    _fixed[0] = on
    for owner, ref in list(_followers.items()):
        apply = ref()
        if apply is not None and isValid(owner):
            apply(on)


def set_format_bar(ctx, on: bool) -> None:
    """Show the format bar turned on or off by the owner: at once in every window, and kept in Settings (``format_bar``)."""
    set_fixed_bars(on)
    ctx.settings.format_bar = on
    try:
        ctx.settings.save(ctx.fs, ctx.data_root)
    except OSError as e:
        log.warning("Couldn't keep Show the format bar in settings.json: %s", e)


def follow(owner: QObject, apply: Callable[[bool], None]) -> None:
    """``apply(on)`` now, and whenever Show the format bar changes, while ``owner`` lives."""
    _followers[owner] = _held(apply)
    apply(_fixed[0])


def _held(apply: Callable[[bool], None]) -> Callable[[], Callable[[bool], None] | None]:
    """A reference to ``apply`` that gives it back while it lives: a bound method weakly (its object may go), anything else
    strongly."""
    if getattr(apply, "__self__", None) is not None and hasattr(apply, "__func__"):
        return weakref.WeakMethod(apply)
    return lambda: apply


class SelectionBar(QFrame):
    """The bar over ``edit``'s selection. ``buttons`` by the format bar's keys, with "link" and "more"; ``more_menu`` and
    ``heading_menu`` its two menus, ``mark_menu`` the highlight's."""

    def __init__(self, edit) -> None:
        super().__init__(edit.window())  # the editor's window, where it's shown (``show_now``); it goes with the editor
        self.setObjectName("selectionBar")
        self.edit = edit
        self.setFixedHeight(HEIGHT)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 0, 4, 0)
        lay.setSpacing(2)
        self.buttons: dict[str, QToolButton] = {}
        self._add("b", "Bold (Ctrl+B)", edit.toggle_bold, words="B")
        self._add("i", "Italic (Ctrl+I)", edit.toggle_italic, words="I")
        self.mark_menu = QMenu(self)
        for name in markup.HIGHLIGHTS:
            self.mark_menu.addAction(name.capitalize() + ("\tCtrl+Alt+H" if name == "yellow" else ""),
                                     lambda n=name: self._run(lambda: edit.set_highlight(n)))
        self.mark_menu.addAction("No highlight", lambda: self._run(lambda: edit.set_highlight(None)))
        self._add("mark", "Highlight (Ctrl+Alt+H): yellow, green or pink", None, icon_name="highlight", menu=self.mark_menu)
        self._add("link", "Link (Ctrl+K)", edit.edit_link, icon_name="link", checkable=False)
        rule = QFrame(objectName="selectionBarRule")
        rule.setFixedSize(1, 18)
        lay.addWidget(rule)
        self._add("check", "Checklist (Ctrl+1)", edit.toggle_checklist, icon_name="checklist")
        self.heading_menu = QMenu(self)
        if edit.takes_headings:
            for level, name in ((1, "Heading 1"), (2, "Heading 2"), (0, "Text")):
                self.heading_menu.addAction(f"{name}\tCtrl+Alt+{level}", lambda n=level: self._run(lambda: edit.set_heading(n)))
            self._add("heading", "Heading (Ctrl+Alt+1 for a topic, 2 for a subtopic; Ctrl+Alt+0 for text)", None, words="H",
                      menu=self.heading_menu)
        self.more_menu = QMenu(self)
        self.more_menu.addAction("Underline\tCtrl+U", lambda: self._run(edit.toggle_underline))
        self.more_menu.addAction("Strikethrough\tCtrl+-", lambda: self._run(edit.toggle_strike))
        self.more_menu.addAction("Bulleted list\tCtrl+.", lambda: self._run(lambda: edit.toggle_list(False)))
        self.more_menu.addAction("Numbered list\tCtrl+/", lambda: self._run(lambda: edit.toggle_list(True)))
        if edit.takes_tiles:
            self.more_menu.addAction("Make it a task\tCtrl+T", lambda: self._run(edit.ctrl_t))
        self._add("more", "More: underline, strikethrough, lists, and make it a task", None, icon_name="more", checkable=False,
                  menu=self.more_menu)
        shadow = QGraphicsDropShadowEffect(self)
        shade = QColor(tokens.colour("shadow"))
        shade.setAlphaF(SHADOW_ALPHA)
        shadow.setColor(shade)
        shadow.setBlurRadius(SHADOW_BLUR)
        shadow.setOffset(0, SHADOW_Y)
        self.setGraphicsEffect(shadow)
        self.hide()
        self._mouse = False
        self._still = QTimer(self)
        self._still.setSingleShot(True)
        self._still.setInterval(STILL_MS)
        self._still.timeout.connect(self.show_now)
        self._follow = QTimer(self)  # the editor moved in its window, or was resized: placed again, once
        self._follow.setSingleShot(True)
        self._follow.setInterval(0)
        self._follow.timeout.connect(self._place_again)
        self._watched: list[QWidget] = []  # the widgets round the editor heard while the bar shows (``_watch``)
        self._viewport = edit.viewport()
        edit.selectionChanged.connect(self._selection_changed)
        edit.formatting.connect(self.sync)
        edit.verticalScrollBar().valueChanged.connect(lambda _v: self.hide_bar())
        edit.destroyed.connect(self._edit_gone)
        edit.installEventFilter(self)
        edit.viewport().installEventFilter(self)

    def _add(self, key: str, tip: str, action, words: str = "", icon_name: str = "", checkable: bool = True, menu=None) -> None:
        b = QToolButton()
        if icon_name:
            b.setIcon(icon(icon_name))
        else:
            b.setText(words)
            f = b.font()
            if key in ("b", "heading"):
                f.setBold(True)
            elif key == "i":
                f = tokens.notes_font(f.pointSizeF() if f.pointSizeF() > 0 else tokens.BODY)
                f.setItalic(True)
            b.setFont(f)
        b.setFixedSize(BUTTON_W, BUTTON_H)
        b.setToolTip(tip)
        b.setAccessibleName(tip.split(" (")[0].split(":")[0])
        b.setCheckable(checkable)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # the caret stays in the text
        b.setAutoRaise(True)
        if menu is not None:
            b.setMenu(menu)
            b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            menu.aboutToHide.connect(self.sync)  # a checkable button with a menu would stay down as it opened
        if action is not None:
            b.clicked.connect(lambda _=False, a=action: self._run(a))
        self.layout().addWidget(b)
        self.buttons[key] = b

    def _run(self, action) -> None:
        """A button's or a menu's command, as its key runs it, then the buttons' states again."""
        action()
        self.edit.formatting.emit()
        self.sync()
        if not self.edit.textCursor().hasSelection():
            self.hide_bar()

    def sync(self) -> None:
        """The buttons' states, as the format bar's: which formatting the caret is in."""
        from docrepo.ui.rich_edit import format_states

        for key, on in format_states(self.edit).items():
            if key in self.buttons:
                self.buttons[key].setChecked(bool(on))

    # ---- when it shows ----
    def can_show(self) -> bool:
        """A selection of a character or more, in an editor with the caret that can be edited, with no tile's bubbles open."""
        e = self.edit
        if not isValid(e) or e.isReadOnly() or not e.hasFocus() or not e.textCursor().hasSelection():
            return False
        return not (e.bubbles is not None and e.bubbles.block() is not None)

    def show_now(self) -> None:
        """Over the selection's first line, rising the last 6 px into place (decision 1316)."""
        self._still.stop()
        if not self.can_show():
            self.hide_bar()
            return
        host = self.edit.window()
        if self.parentWidget() is not host:  # the editor was put in a window after its bar was made, or moved to another
            self.setParent(host)
        self._watch()
        self.sync()
        self.adjustSize()
        x, y = self.place()
        self.move(x, y)
        self.show()
        self.raise_()
        motion.animate(self, "rise", float(motion.POPUP_RISE), 0.0, motion.POPUP_MS, lambda v: self.move(x, y + int(round(v))))

    def seen(self) -> QRect:
        """The part of the editor's text in sight, on its viewport: the viewport cut by each widget it's inside (a page
        scrolled in a window shows only some of it)."""
        w = self.edit.viewport()
        rect, at = w.rect(), QPoint(0, 0)
        while not w.isWindow() and w.parentWidget() is not None:
            at += w.pos()
            w = w.parentWidget()
            rect = rect.intersected(w.rect().translated(-at))
        return rect

    def place(self) -> tuple[int, int]:
        """Where it goes, on its window: its left at the selection's start, kept over the text in sight; over the selection's
        first line whenever the window has room above it, else under it. A first line out of sight gives way to the caret's;
        with neither in sight, the bar is at the top of the text in sight. Always inside the window."""
        e = self.edit
        host = self.parentWidget() or e.window()
        seen = self.seen()
        if seen.isEmpty():
            seen = e.viewport().rect()
        c = QTextCursor(e.document())
        c.setPosition(e.textCursor().selectionStart())
        r = e.cursorRect(c)

        def in_sight(rect: QRect) -> bool:
            return seen.top() <= rect.top() and rect.bottom() <= seen.bottom()

        if not in_sight(r):
            r = e.cursorRect()  # the caret's line
        width = self.sizeHint().width()
        origin = e.viewport().mapTo(host, QPoint(0, 0))
        x = max(seen.left(), min(r.left(), seen.right() + 1 - width))
        if not in_sight(r):
            y = seen.top() + GAP
        else:
            y = r.top() - HEIGHT - GAP
            if origin.y() + y < 0:  # no room above in the window: under the line
                y = r.bottom() + GAP
        x = max(0, min(origin.x() + x, host.width() - width))
        y = max(0, min(origin.y() + y, host.height() - HEIGHT))
        return x, y

    def on_screen(self) -> bool:
        """Whether it's shown and in its window, where the owner sees it."""
        host = self.parentWidget()
        return self.isVisible() and host is not None and self.geometry().intersects(host.rect())

    def hide_bar(self) -> None:
        self._still.stop()
        self._follow.stop()
        motion.stop(self, "rise")
        if not self.isHidden():
            self.hide()
        self._unwatch()

    def _watch(self) -> None:
        """While it shows, hear each widget round the editor, up to its window, moving or being resized (a page scrolled, a
        section opened above it, the window resized), so the bar goes with the text. The editor it hears always."""
        self._unwatch()
        w = self.edit.parentWidget()
        while w is not None and not w.isWindow():
            w.installEventFilter(self)
            self._watched.append(w)
            w = w.parentWidget()

    def _unwatch(self) -> None:
        if self._watched:
            for w in self._watched:
                if isValid(w):
                    w.removeEventFilter(self)
            self._watched = []

    def _place_again(self) -> None:
        if self.isHidden():
            return
        if not self.can_show():
            self.hide_bar()
            return
        motion.stop(self, "rise")
        self.move(*self.place())

    def _edit_gone(self, *_args) -> None:
        self._still.stop()
        self._follow.stop()
        self.deleteLater()

    def _selection_changed(self) -> None:
        if self._mouse and not QApplication.mouseButtons() & Qt.MouseButton.LeftButton:
            self._mouse = False  # the left button let go where the bar didn't hear it: a drag of the words takes its release
        if not self.edit.textCursor().hasSelection():
            self.hide_bar()
        elif not self._mouse:  # Shift with an arrow, Ctrl+A: shown again once the selection has been still a moment
            self.hide_bar()
            self._still.start()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        t = event.type()
        if watched is self.edit:
            if t in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) and event.key() == Qt.Key.Key_Escape \
                    and not event.modifiers() and self.on_screen():
                if t == QEvent.Type.KeyPress:
                    self.hide_bar()
                event.accept()
                return True  # the first Esc is the bar's, not the window's
            if t == QEvent.Type.KeyPress and event.key() not in _HELD:
                ctrl = event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)
                if not ctrl or event.key() in _ARROWS:  # typing, or the caret moving; the formatting keys keep it
                    self.hide_bar()
            elif t == QEvent.Type.FocusOut and event.reason() != Qt.FocusReason.PopupFocusReason:
                self.hide_bar()
            elif t == QEvent.Type.FocusIn and not QApplication.mouseButtons() & Qt.MouseButton.LeftButton:
                self._mouse = False
            elif t in (QEvent.Type.Hide, QEvent.Type.ContextMenu):
                self.hide_bar()
            elif t in (QEvent.Type.Move, QEvent.Type.Resize) and not self.isHidden():
                self._follow.start()
        elif watched is self._viewport:
            if t in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
                if event.button() == Qt.MouseButton.LeftButton:
                    self._mouse = True
                self.hide_bar()  # a right-click's menu has the words, not the bar
            elif t == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                self._mouse = False
                QTimer.singleShot(0, self._released)
            elif t == QEvent.Type.Drop:
                self._mouse = False  # the words dragged and let go here: the drag had the button's release
            elif t == QEvent.Type.ContextMenu:
                self.hide_bar()
            elif t == QEvent.Type.Resize and not self.isHidden():
                self._follow.start()
        elif t in (QEvent.Type.Move, QEvent.Type.Resize) and not self.isHidden():
            self._follow.start()  # a widget round the editor: a page scrolled, a window resized
        return False

    def _released(self) -> None:
        if isValid(self) and isValid(self.edit) and self.edit.textCursor().hasSelection():
            self.show_now()
