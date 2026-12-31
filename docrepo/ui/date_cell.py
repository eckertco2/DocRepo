"""A date in a table's cell, picked from a list or typed at once (release 5.339, the design workspace's
docs/mods/today-bulk-edit-plan.md, decisions 1699, 1707 and 1711): Bulk today edit's Reminder, Due, Deadline and key dates.

At rest it's plain words: the date ("Mon 28 Dec", red when it's late), "–" for none, with a border under the pointer and,
once it's changed, the selected fill and an accent edge. A click, or Tab, opens it: the words become a box
(``due_edit.DueEdit``) with all of them selected, and the list opens under it: the quick choices, and No date. So the next
thing typed replaces the date with no other click, and Down and Enter take one from the list. What's typed counts as it's
read, each key, and a line reached with the arrows counts once the cell is left, however it's left, so nothing is lost by
leaving it. Escape puts the date back.

Drawn, not built of widgets, until it's opened, so a hundred rows of them open at once. The list is a child of the window,
so the box keeps the keyboard; it keeps it too while the cell is moved, resized or scrolled.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QKeySequence, QPainter, QPen
from PySide6.QtWidgets import QWidget

from docrepo.dates import long_date
from docrepo.due_words import DueWords, read_due
from docrepo.today_bulk import BEFORE_TODAY
from docrepo.ui import tokens
from docrepo.ui.due_edit import CANT, DueEdit
from docrepo.ui.look import paint_focus_ring

NONE = "–"
NO_DATE = "No date"
PAD = 8
CANT_READ = "A date can't be read. Type one such as fri, 15 dec or next week, or press Esc to put it back."


def _days(text: str) -> str:
    """"mon", "wed", "sat" and "sun" as days: in a note's words they're left alone (``docrepo.parse``), but here only a date is typed."""
    return re.sub(r"\b(?:mon|wed|sat|sun)\b", lambda m: m.group().title(), text)


class _Box(DueEdit):
    """The cell's box: it says what it reads only once something's typed, as it opens on the date it says."""

    def __init__(self, today: date, parent: QWidget) -> None:
        self.typed = False
        super().__init__(today, parent)
        self.setObjectName("dateCellBox")
        self.setPlaceholderText("fri, 15 dec")

    def _read(self, text: str) -> tuple[bool, str]:
        return super()._read(_days(text)) if self.typed else (True, "")

    def reading(self) -> DueWords:
        return read_due(_days(self.text()), self.today())


class Choices(QWidget):
    """The open cell's list: each choice's words, with its day in grey at the right. ``at`` is the one the arrows are on, which
    Enter takes; ``over``, the one under the pointer, which only a click does."""

    ROW, EDGE = 30, 4
    picked = Signal(int)

    def __init__(self, parent: QWidget, lines: Sequence[tuple[str, str]]) -> None:
        super().__init__(parent)
        self.lines, self.at, self.over = list(lines), -1, -1
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.setAccessibleName("Quick dates")
        self.resize(self.sizeHint())

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        body, small = QFontMetrics(tokens.ui_font()), QFontMetrics(tokens.ui_font(tokens.CAPTION))
        wide = max((body.horizontalAdvance(a) + (small.horizontalAdvance(b) + 24 if b else 0) for a, b in self.lines), default=0)
        return QSize(wide + 2 * (self.EDGE + 10), len(self.lines) * self.ROW + 2 * self.EDGE)

    def move_to(self, at: int) -> None:
        self.at = at % len(self.lines) if self.lines else -1
        self.update()

    def _row(self, i: int) -> QRect:
        return QRect(self.EDGE, self.EDGE + i * self.ROW, self.width() - 2 * self.EDGE, self.ROW)

    def _hit(self, pos: QPoint) -> int:
        return next((i for i in range(len(self.lines)) if self._row(i).contains(pos)), -1)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(tokens.colour("stroke_strong")), 1))
        p.setBrush(QColor(tokens.colour("content")))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), tokens.RADIUS, tokens.RADIUS)
        for i, (words, day) in enumerate(self.lines):
            r = self._row(i)
            if i in (self.at, self.over):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(tokens.colour("selected" if i == self.at else "hover")))
                p.drawRoundedRect(r, tokens.RADIUS_S, tokens.RADIUS_S)
            inner = r.adjusted(10, 0, -10, 0)
            p.setFont(tokens.ui_font())
            p.setPen(QColor(tokens.colour("text")))
            p.drawText(inner, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, words)
            p.setFont(tokens.ui_font(tokens.CAPTION))
            p.setPen(QColor(tokens.colour("text2")))
            p.drawText(inner, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, day)
        p.end()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self.over = self._hit(event.position().toPoint())
        self.update()

    def leaveEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        self.over = -1
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        i = self._hit(event.position().toPoint())
        if i >= 0 and event.button() == Qt.MouseButton.LeftButton:
            self.picked.emit(i)


class DateCell(QWidget):
    """``value``: the date now ("2026-12-28", or None); ``changed()``, whether that isn't the date it was given, or, for a
    ``field`` (one that starts with nothing, the bar's), whether anything's been picked. ``problem()``, why it can't be taken.

    ``rest``: what it says at rest in place of a date it hasn't ("used today"). ``plain``: words only, never opened, with why
    as its tooltip. ``held``: why its date can't be taken off, "" when it can. ``none``: the list's line for that."""

    edited = Signal()        # its date changed, or what's typed can't be read any more
    opened = Signal()
    entered = Signal()       # Enter took it
    closed = Signal()        # its box went
    refused = Signal(str)    # Enter, or Delete, couldn't take it, and why

    def __init__(self, parent: QWidget, name: str, value: str | None, today: date, choices: Sequence[tuple[str, date]], *, rest: str = "",
                 plain: str = "", held: str = "", none: str = NO_DATE, late: bool = False, field: bool = False) -> None:
        super().__init__(parent)
        self.was, self.value, self.today, self.choices = value, value, today, choices
        self.rest, self.plain, self.held, self.none, self.late, self.field = rest, plain, held, none, late, field
        self.words = ""                              # what's typed that can't be read, kept once the cell is left
        self.given = False                           # something picked or typed since it was made, for a ``field``
        self.box: _Box | None = None
        self.list: Choices | None = None
        self._before: tuple[str | None, str, bool] = (value, "", False)
        self._quiet = False                          # focus given back to the cell itself, which stays closed
        self.setAccessibleName(name)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus if plain else Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self._say()

    # ---- what it holds ----
    def changed(self) -> bool:
        return self.given if self.field else bool(self.words) or self.value != self.was

    def problem(self) -> str:
        """Why it can't be taken, or "". A date before today is refused only when it's a new one."""
        if self.words:
            return CANT_READ
        if self.changed() and self.value and self.value < self.today.isoformat():
            return BEFORE_TODAY
        return self.held if self.held and self.value is None and self.was is not None else ""

    def set_value(self, value: str | None) -> None:
        """A date from outside: the bar's, or one put back."""
        self.close_box(take=False)
        self._take(value)

    def set_words(self, words: str) -> None:
        """What's typed that can't be read, from another cell."""
        self.close_box(take=False)
        self._take(None, words)

    def rebase(self, value: str | None, held: str = "", late: bool = False) -> None:
        """``value`` is the date now, as it was changed elsewhere while this was open: what's been picked here stays."""
        kept = self.changed()
        self.close_box(take=False)
        self.was, self.held, self.late = value, held, late
        if not kept:
            self.value = value
        self._say()

    def reset(self) -> None:
        """Nothing picked: the date it was given."""
        self.close_box(take=False)
        self.value, self.words, self.given = self.was, "", False
        self._say()
        self.edited.emit()

    def _take(self, value: str | None, words: str = "", given: bool = True) -> None:
        self.value, self.words, self.given = value, words, given
        self._say()
        self.edited.emit()

    def shown(self) -> str:
        """Its words at rest."""
        if self.words:
            return self.words
        if self.value:
            return long_date(date.fromisoformat(self.value), self.today)
        if self.field:
            return NO_DATE if self.given else "Date"
        return self.rest if self.rest and self.value == self.was else NONE

    def _say(self) -> None:
        was = long_date(date.fromisoformat(self.was), self.today) if self.was else "no date"
        tip = self.plain or (self.problem() if self.changed() else self.held)
        if self.changed() and not self.field and not tip:
            tip = f"It was {was}" if self.was else "It had no date"
        self.setToolTip(tip)
        self.setAccessibleDescription(self.shown())
        self.update()

    # ---- drawn at rest ----
    def _ink(self) -> str:
        if not self.isEnabled():
            return "disabled"
        if self.words:
            return "critical"
        if self.value is None or self.plain:
            return "text2"
        return "critical" if self.late and self.value == self.was else "text"

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        if self.box is not None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        edge = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        on, over = self.changed() and not self.field and self.isEnabled(), self.underMouse() and self.isEnabled() and not self.plain
        if on or over or self.field:
            bad = bool(self.problem())
            line = "critical" if bad else "accent" if on else "stroke_strong" if self.field and not over else "control"
            p.setPen(QPen(QColor(tokens.colour(line)), 1))
            p.setBrush(QColor(tokens.colour("selected" if on and not bad else "content")))
            p.drawRoundedRect(edge, tokens.RADIUS_S, tokens.RADIUS_S)
        r = self.rect().adjusted(PAD, 0, -PAD, 0)
        if self.words:
            p.setFont(tokens.ui_font(tokens.CAPTION, semibold=True))
            p.setPen(QColor(tokens.colour("critical")))
            p.drawText(r, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, CANT)
            r.setRight(r.right() - p.fontMetrics().horizontalAdvance(CANT) - PAD)
        p.setFont(tokens.ui_font())
        p.setPen(QColor(tokens.colour("text" if self.words else self._ink())))
        p.drawText(r, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   p.fontMetrics().elidedText(self.shown(), Qt.TextElideMode.ElideRight, max(0, r.width())))
        if self.hasFocus():
            paint_focus_ring(p, self.rect())
        p.end()

    # ---- opened ----
    def _text(self) -> str:
        """Its date as the box can read it back: with its year when it's before today, which the words alone read as next year's."""
        if self.words or not self.value:
            return self.words
        day = date.fromisoformat(self.value)
        words = long_date(day, self.today)
        return f"{words} {day.year}" if day < self.today and day.year == self.today.year else words

    def open_box(self, typed: str | None = None) -> None:
        """The box, its words all selected, and the list under it. ``typed``: a key pressed on the closed cell, in their place."""
        if self.box is not None or self.plain or not self.isEnabled():
            return
        self._quiet = False
        # what Escape puts back: this date, but the first one when this can't be taken, and nothing in the bar's
        self._before = (self.was, "", False) if self.field or self.problem() else (self.value, self.words, self.given)
        box = _Box(self.today, self)
        box.typed = bool(self.words)
        box.setText(self._text())
        box.setAccessibleName(self.accessibleName())
        box.setGeometry(self.rect())
        box.installEventFilter(self)
        QWidget.setTabOrder(self, box)
        self.box = box
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # so Shift+Tab leaves the cell, not from its box to itself
        box.show()
        box.end(False)
        box.home(True)  # all selected, its start showing
        box.setFocus(Qt.FocusReason.OtherFocusReason)
        box.textEdited.connect(self._typed)
        self._open_list()
        self.opened.emit()
        if typed is not None:
            box.insert(typed)
            self._typed(box.text())

    def _lines(self) -> list[tuple[str, str]]:
        out = [(words, long_date(day, self.today)) for words, day in self.choices]
        if not self.held and (self.field or self.was or self.value):
            out.append((self.none, ""))
        return out

    def _open_list(self) -> None:
        window = self.window()
        self.list = Choices(window, self._lines())
        self.list.picked.connect(self._pick)
        self.list.resize(self.list.size().expandedTo(QSize(self.width(), 0)))
        self.place_list()
        self.list.show()
        self.list.raise_()

    def place_list(self) -> None:
        """The list under the cell, or over it where there's no room, again once what's round it has moved; hidden while the
        cell is scrolled out of sight."""
        if self.list is None:
            return
        self.list.setVisible(not self.visibleRegion().isEmpty() or not self.isVisible())
        window, size = self.window(), self.list.size()
        under = self.mapTo(window, QPoint(0, self.height() + 2))
        over = self.mapTo(window, QPoint(0, -2 - size.height()))
        x = max(4, min(under.x(), window.width() - size.width() - 4))
        self.list.move(x, over.y() if under.y() + size.height() > window.height() - 4 and over.y() >= 4 else under.y())

    def settle(self) -> None:
        """Take the line the arrows are on, as leaving the cell does: OK, Cancel and the window's × ask before the box goes."""
        if self.list is not None and self.list.at >= 0:
            i, self.list.at = self.list.at, -1
            self._take(self._day_of(i))

    def _day_of(self, i: int) -> str | None:
        return self.choices[i][1].isoformat() if i < len(self.choices) else None

    def close_box(self, keep_focus: bool = False, take: bool = True) -> None:
        """Back to plain words, the line the arrows are on taken unless not ``take``. ``keep_focus``: the cell itself has the
        keyboard, closed; so it has whenever its box did, so the keyboard never goes on by itself to something else."""
        if take:
            self.settle()
        box, self.box = self.box, None
        if self.list is not None:
            self.list.hide()
            self.list.deleteLater()
            self.list = None
        if box is None:
            return
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if keep_focus or (box.hasFocus() and self.isVisible() and self.isEnabled()):
            self.focus_closed()
        box.hide()
        box.deleteLater()
        self.update()
        self.closed.emit()

    def focus_closed(self) -> None:
        """The keyboard on the cell, its list not open: what's typed next opens it. A window being shown tells the widget it
        starts on that Tab came to it, which isn't the owner's Tab."""
        self._quiet = True
        self.setFocus(Qt.FocusReason.OtherFocusReason)

    def _typed(self, text: str) -> None:
        box = self.box
        if box is None:
            return
        if not box.typed:
            box.typed = True
            box._reread(text)
        if self.list is not None:
            self.list.at = -1
            self.list.update()
        read = box.reading()
        self._take(read.iso or None, "" if read.ok else text.strip(), given=bool(text.strip()) or not self.field)  # the bar's, emptied, is none given

    def _pick(self, i: int) -> None:
        """A line of the list, clicked or taken with Enter."""
        self._take(self._day_of(i))
        self.close_box(keep_focus=True, take=False)

    def put_back(self) -> None:
        """Escape: the date it had when it was opened, or its first, when that couldn't be taken."""
        self.value, self.words, self.given = self._before
        self.close_box(keep_focus=True, take=False)
        self._say()
        self.edited.emit()

    def _refuse(self) -> bool:
        """Whether its date can't be taken, saying why."""
        problem = self.problem()
        if problem:
            self.refused.emit(problem)
        return bool(problem)

    # ---- keys and the pointer ----
    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        if watched is not self.box or self.box is None:
            return False
        if event.type() == QEvent.Type.FocusOut and event.reason() not in (Qt.FocusReason.ActiveWindowFocusReason, Qt.FocusReason.PopupFocusReason):
            self.close_box()
            return False
        if event.type() == QEvent.Type.ShortcutOverride and event.key() == Qt.Key.Key_Escape:
            event.accept()
            return True
        if event.type() != QEvent.Type.KeyPress or event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            return False
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.put_back()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.list is not None and self.list.at >= 0:
                self._pick(self.list.at)
            elif self._refuse():
                return True  # it stays open; Escape puts the date back
            else:
                self.close_box(keep_focus=True)
            self.entered.emit()
        elif key in (Qt.Key.Key_Down, Qt.Key.Key_Up) and self.list is not None:
            if not self.list.isVisible():
                self.opened.emit()  # scrolled out of sight: the window brings it back
            self.list.move_to(self.list.at + (1 if key == Qt.Key.Key_Down else -1 if self.list.at >= 0 else 0))
        else:
            return False
        return True

    def focusInEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().focusInEvent(event)
        if not self._quiet and event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason, Qt.FocusReason.ShortcutFocusReason):
            self.open_box()
        self.update()

    def focusOutEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().focusOutEvent(event)
        self._quiet = False
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if event.button() == Qt.MouseButton.LeftButton and not self.plain:
            self.open_box()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """On the closed cell: a character typed replaces its date, Enter, F2 or Down opens it, Delete takes the date off. Of
        one that can't be taken, or the bar's, Delete and Escape put back what it had."""
        text, undoes = event.text(), self.given if self.field else bool(self.problem())
        if event.matches(QKeySequence.StandardKey.Paste):
            self.open_box()
            if self.box is not None:
                self.box.paste()
                self._typed(self.box.text())
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_F2, Qt.Key.Key_Down) and not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.open_box()
        elif undoes and event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace, Qt.Key.Key_Escape):
            self.reset()
        elif event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            if self.held and self.value:
                self.refused.emit(self.held)
            elif self.value and not self.field:
                self._take(None)
        elif text and text.isprintable() and not text.isspace() and not event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            self.open_box(text)
        else:
            super().keyPressEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        if self.box is not None and self.list is not None:
            self.box.setGeometry(self.rect())
            self.list.resize(self.list.sizeHint().expandedTo(QSize(self.width(), 0)))
            self.place_list()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().hideEvent(event)
        self.close_box()

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().changeEvent(event)
        if event.type() == QEvent.Type.EnabledChange:
            self.close_box()
            self.update()
