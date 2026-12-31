"""Bulk today edit's window (release 5.339, the design workspace's ``docs/mods/today-bulk-edit-plan.md``, decisions 1696 to
1716, in place of release 5.335's New dates…), and Today's line about the first day's overdue tasks (decision 1647).
``docrepo.today_bulk`` makes the change; this module asks.

Every task on Today, in Today's groups and order, a row each: its state's circle, why it's on Today, its Reminder, Due and
Deadline as ``date_cell.DateCell``, a line for each open key date, and Discard under the pointer. Ticked rows are set all at
once from the bar. Nothing changes until OK (Ctrl+Enter): one save, said with Undo for ten seconds; one that can't be made
says why here, and changes nothing. Resting on a title shows the lists' own preview card, beside the window.

``run`` is called from the button at the Today view's top and its **Today** heading's menu, the Today side panel's button and
top-line menu, the line about the first day's overdue tasks in both, and the command palette.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QScrollArea, QStackedWidget, QWidget

from docrepo import current, today_bulk
from docrepo.edits import DUE_FIRST, Outcome
from docrepo.lists import BEFORE_REMINDER, before_reminder
from docrepo.model import Model
from docrepo.today_bulk import DATES, NAME, Edit, Group, KeyLine, Row
from docrepo.ui import tokens
from docrepo.ui.browse_cards import BrowseCards
from docrepo.ui.date_cell import DateCell
from docrepo.ui.dialogs import _Form
from docrepo.ui.icons import icon, icon_size, tinted
from docrepo.ui.look import paint_focus_ring
from docrepo.ui.meeting_workspace_parts import draw_tick
from docrepo.ui.state_menu import states_menu
from docrepo.ui.task_tile import lead_of
from docrepo.ui.today_bins import colour_of, ground_of, ink_of
from docrepo.ui.widgets import DropButton, fit_dialog

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow

TITLE = NAME.rstrip("…")
#: The palette finds a command by its words alone, so its line there says what it does too (decision 1715).
PALETTE = "Bulk today edit: new dates, states and discards…"
TIP = "Every task on Today in one window: change dates, states or discard, all in one go"
NOTHING = "There are no tasks on Today to edit."
HIDE_TIP = "Don't show this line again"
UNSET = "The date at the top isn't on any task yet. Press Enter or Set to put it on the ticked ones, or Esc to clear it."
NONE_TICKED = "Tick the tasks to set it on first."
SPACE = "Press Space to discard."
HOW = "Click a date, or Tab to it, then pick from its list or just type. Nothing changes until OK."
Tell = Callable[[str, "Callable[[], None] | None"], None]
#: The room a row's parts take, in pixels.
LINE, CELL_H, NOTE, HEAD, TICK, LEAD, BIN, WHY, CELL, GAP, INSET, BAR = 34, 28, 18, 34, 32, 28, 32, 124, 144, 6, 8, 34
CELL_LEAST, WHY_LEAST, TITLE_LEAST = 122, 100, 200


def _colour(name: str | QColor) -> QColor:
    return QColor(name if isinstance(name, QColor) else tokens.colour(name))


class Columns:
    """Where a row's parts are across it, the same in every row and in the names over them."""

    def __init__(self, width: int) -> None:
        short = max(0, TICK + LEAD + 320 + WHY + 3 * (CELL + GAP) + BIN + 2 * INSET - width)
        cell = max(CELL_LEAST, CELL - (short + 2) // 3)
        why = WHY if short < 60 else WHY_LEAST
        self.width = width
        self.bin = width - INSET - BIN
        self.cells = {f: (self.bin - (3 - i) * (cell + GAP), cell) for i, f in enumerate(DATES)}
        self.why = (self.cells["reminder"][0] - why - GAP, why)
        self.tick, self.lead, self.title = INSET, INSET + TICK, INSET + TICK + LEAD
        self.title_width = self.why[0] - self.title - 12


def _is_enter(event) -> bool:
    return event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.modifiers() & Qt.KeyboardModifier.ControlModifier


class _Mark(QAbstractButton):
    """A small painted button on a row: drawn, not styled, so a hundred rows open at once."""

    def __init__(self, parent: QWidget, name: str, size: int = 28) -> None:
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setAccessibleName(name)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def draw(self, p: QPainter) -> None:
        raise NotImplementedError

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.draw(p)
        if self.hasFocus():
            paint_focus_ring(p, self.rect())
        p.end()

    def back(self, p: QPainter, fill: str, line: str = "") -> None:
        p.setPen(QPen(_colour(line), 1) if line else Qt.PenStyle.NoPen)
        p.setBrush(_colour(fill))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5), tokens.RADIUS_S, tokens.RADIUS_S)

    def icon_in(self, p: QPainter, name: str, colour: str, size: int = 16) -> None:
        at = (self.width() - size) // 2
        p.drawPixmap(at, at, tinted(name, tokens.colour(colour), size, max(1.0, self.devicePixelRatioF())))

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """Enter presses it too, as Space does, rather than the window's OK."""
        if _is_enter(event):
            self.enter()
            return
        super().keyPressEvent(event)

    def enter(self) -> None:
        self.click()


class Tick(_Mark):
    """A row's tick box, or a group's: ``some`` when only some of its rows are ticked."""

    BOX = 18

    def __init__(self, parent: QWidget, name: str) -> None:
        super().__init__(parent, name)
        self.setCheckable(True)
        self.some = False

    def draw(self, p: QPainter) -> None:
        at = (self.width() - self.BOX) // 2
        box = QRect(at, at, self.BOX, self.BOX)
        draw_tick(p, box, self.isChecked(), self.isEnabled())
        if self.some and not self.isChecked():
            p.setPen(QPen(_colour("accent"), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(box.left() + 5, box.center().y() + 1, box.right() - 4, box.center().y() + 1)


class StateDot(_Mark):
    """The task's circle, as every task tile has it: a click opens the state menu. Changed, it has the changed cells' look."""

    def __init__(self, line: RowLine) -> None:
        super().__init__(line, f"State of {line.row.title}")
        self.line = line

    def draw(self, p: QPainter) -> None:
        if self.line.state != self.line.row.state and self.isEnabled():
            self.back(p, "selected", "accent")
        elif self.underMouse() and self.isEnabled():
            self.back(p, "content", "control")
        name, colour = lead_of(self.line.state, self.line.row.is_project)
        self.icon_in(p, name, colour if self.isEnabled() else "disabled")


class Bin(_Mark):
    """Discard, at a row's end: there only under the pointer, with the keyboard, or once the row is to be discarded."""

    def __init__(self, line: RowLine) -> None:
        super().__init__(line, f"Discard {line.row.title}")
        self.line = line
        self.setToolTip("Discard")

    def enter(self) -> None:
        """Not Enter's: that's typed to take dates one after another, so one too many must never discard a task."""
        self.line.dialog.say(SPACE if not self.line.discard else "Press Space to take it back.")

    def draw(self, p: QPainter) -> None:
        on = self.line.discard
        if not (on or self.line.over or self.hasFocus()):
            return
        if self.underMouse():
            self.back(p, "content", "control")
        self.icon_in(p, "undo" if on else "discarded", "accent" if on else "critical" if self.underMouse() else "text2")


class RowLine(QWidget):
    """One task. ``edit()`` is what's changed on it. Its words are painted; its tick, circle, cells and Discard are its
    children, each placed by the window's ``Columns``."""

    def __init__(self, dialog: BulkTodayDialog, zone: Zone, row: Row) -> None:
        super().__init__(zone)
        self.dialog, self.zone, self.row = dialog, zone, row
        self.state, self.discard, self.stuck, self.over = row.state, False, "", False
        self.columns: Columns | None = None
        self.setMouseTracking(True)
        today, title = dialog.today, row.title
        self.tick = Tick(self, title)
        self.tick.toggled.connect(lambda _on: dialog.ticked())
        self.dot = StateDot(self)
        self.dot.clicked.connect(self._states)
        self.cells: dict[str, DateCell] = {}
        for f, name in DATES.items():
            value = getattr(row, f)
            plain = today_bulk.ROUTINE if row.routine and f == "due" else ""
            late = f != "reminder" and bool(value) and value < today.isoformat() and row.state != "Closed" and not row.routine
            rest = today_bulk.used_words(row, today) if f == "reminder" and row.used else ""
            self.cells[f] = DateCell(self, f"{name}: {title}", value, today, dialog.choices, rest=rest, plain=plain, held=row.held.get(f, ""), late=late)
        self.keys: list[tuple[KeyLine, DateCell]] = []
        for k in row.keys:
            cell = DateCell(self, f"{k.words}: {title}", k.day.isoformat(), today, dialog.choices, none="Remove this key date",
                            late=k.day < today and not k.starts)
            self.keys.append((k, cell))
        for cell in self.all_cells():
            cell.edited.connect(self._edited)
            cell.opened.connect(lambda c=cell: dialog.cell_opened(c))
            cell.entered.connect(lambda c=cell: dialog.next_row(self, c))
            cell.refused.connect(dialog.say)
        self.bin = Bin(self)
        self.bin.clicked.connect(lambda _=False: dialog.set_discards([self], not self.discard))
        for w in (self.tick, self.dot, *self.all_cells(), self.bin):
            w.installEventFilter(self)
        self.setAccessibleName(f"{title}, on Today: {', '.join(row.why)}")
        self.said = self.said_note()

    def all_cells(self) -> list[DateCell]:
        return [*self.cells.values(), *(c for _k, c in self.keys)]

    def edit(self) -> Edit:
        if self.discard:
            return Edit(self.row.task, discard=True)
        return Edit(self.row.task, self.state if self.state != self.row.state else None,
                    {f: c.value for f, c in self.cells.items() if c.changed() and not c.words},
                    {k.id: c.value for k, c in self.keys if c.changed() and not c.words})

    def touched(self) -> bool:
        """Whether anything on it is changed, words that can't be read too."""
        return self.discard or self.state != self.row.state or any(c.changed() for c in self.all_cells())

    # ---- changes ----
    def said_note(self) -> tuple[str, str]:
        """The line under its title, and its colour: why it can't be discarded, or that its date is before its Reminder."""
        if self.stuck:
            return self.stuck, "critical"
        due, deadline = ("", self.cells["deadline"].value) if self.row.routine else (self.cells["due"].value, self.cells["deadline"].value)
        reminder = self.cells["reminder"]
        if not self.discard and reminder.changed() and not self.row.held.get("reminder") and before_reminder(reminder.value, due, deadline):
            return BEFORE_REMINDER, "caution"
        return "", ""

    def refresh(self) -> None:
        said = self.said_note()
        if bool(said[0]) != bool(self.said[0]):
            self.said = said
            self.dialog.arrange()
        self.said = said
        self.update()

    def _edited(self) -> None:
        self.stuck = ""
        self.refresh()
        self.dialog.count()

    def _states(self) -> None:
        menu = states_menu(self, self.state, self.set_state)
        self.dialog.cards.hide()
        self.dialog.run_menu(menu, self.dot.mapToGlobal(QPoint(0, self.dot.height())))

    def set_state(self, state: str) -> None:
        self.state = state
        self.dot.setToolTip("" if state == self.row.state else f"It was {self.row.state}")
        self.dot.setAccessibleDescription(state)
        self.dot.update()
        self._edited()

    def set_discard(self, on: bool, why: str = "") -> None:
        self.stuck = why
        if on != self.discard:
            self.discard = on
            if on and any(w.hasFocus() for w in (self.dot, *self.all_cells(), *(c.box for c in self.all_cells() if c.box is not None))):
                self.bin.setFocus()  # rather than on to whatever Tab comes to next
            for w in (self.dot, *self.all_cells()):
                w.setEnabled(not on)
            self.bin.setToolTip("Take it back: don't discard it" if on else "Discard")
        self.refresh()

    # ---- its place ----
    def height_for(self) -> int:
        return LINE + (NOTE if self.said[0] else 0) + len(self.keys) * LINE

    def _keys_top(self) -> int:
        return LINE + (NOTE if self.said[0] else 0)

    def place(self, c: Columns) -> None:
        self.columns = c
        up, mark = (LINE - CELL_H) // 2, (LINE - 28) // 2
        self.tick.move(c.tick, mark)
        self.dot.move(c.lead - 6, mark)
        for f, cell in self.cells.items():
            x, w = c.cells[f]
            cell.setGeometry(x, up, w, CELL_H)
        for i, (_k, cell) in enumerate(self.keys):
            x, w = c.cells["due"]
            cell.setGeometry(x, self._keys_top() + i * LINE + up, w, CELL_H)
        self.bin.move(c.bin + 2, mark)

    def title_rect(self) -> QRect:
        c = self.columns
        return QRect(c.title, 0, c.title_width, LINE) if c is not None else QRect()

    def why_words(self) -> str:
        return " · ".join(self.row.why)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        c = self.columns
        if c is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.over:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_colour("hover"))
            p.drawRoundedRect(self.rect().adjusted(4, 0, -4, 0), tokens.RADIUS_S, tokens.RADIUS_S)
        left = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        r, fonts = self.title_rect(), self.dialog.fonts
        body, caption = fonts["struck" if self.discard else "body"], fonts["caption"]
        room, project = r.width(), self.row.project
        wide = QFontMetrics(body).horizontalAdvance(self.row.title)
        beside = room - wide - 10
        if project and beside < 60:  # its title comes first; the project only where there's room for some of it
            project = ""
        p.setFont(body)
        p.setPen(_colour("text2" if self.discard else "text"))
        p.drawText(r, left, QFontMetrics(body).elidedText(self.row.title, Qt.TextElideMode.ElideRight, room))
        p.setFont(caption)
        small = QFontMetrics(caption)
        p.setPen(_colour("text2"))
        if project:
            p.drawText(QRect(r.left() + wide + 10, 1, beside, LINE), left, small.elidedText(project, Qt.TextElideMode.ElideRight, beside))
        x, w = c.why
        p.drawText(QRect(x, 0, w, LINE), left, small.elidedText(self.why_words(), Qt.TextElideMode.ElideRight, w))
        if self.said[0]:
            p.setPen(_colour(self.said[1]))
            p.drawText(QRect(c.title, LINE - 6, c.bin - c.title, NOTE), left, small.elidedText(self.said[0], Qt.TextElideMode.ElideRight, c.bin - c.title))
        for i, (k, _cell) in enumerate(self.keys):
            y = self._keys_top() + i * LINE
            size = 14
            p.drawPixmap(c.title, y + (LINE - size) // 2, tinted("calendar", tokens.colour("text3"), size, max(1.0, self.devicePixelRatioF())))
            p.setPen(_colour("text2"))
            words = k.words if k.words == "Key date" else f"Key date: {k.words}"
            room = c.cells["due"][0] - c.title - size - 6 - 12
            p.drawText(QRect(c.title + size + 6, y, room, LINE), left, small.elidedText(words, Qt.TextElideMode.ElideRight, room))
        p.end()

    # ---- the pointer ----
    def _pointer(self, over: bool) -> None:
        if over != self.over:
            self.over = over
            self.update()
            self.bin.update()

    def enterEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().enterEvent(event)
        self._pointer(True)

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().leaveEvent(event)
        self._pointer(False)
        self.dialog.cards.left(self)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        r = self.title_rect()
        if r.contains(event.position().toPoint()) and self.dialog.open_cell() is None:
            self.dialog.show_card(self)
        else:
            self.dialog.cards.left(self)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """A click on the title ticks the row, as on its tick box."""
        if event.button() == Qt.MouseButton.LeftButton and self.title_rect().contains(event.position().toPoint()):
            self.dialog.cards.left(self)
            self.tick.toggle()

    def eventFilter(self, _watched, event) -> bool:  # noqa: N802 - Qt's name: its parts' own events
        if event.type() == QEvent.Type.Enter:  # over a cell, the card goes, so it never covers one
            self.dialog.cards.left(self)
        return False


class Zone(QWidget):
    """Now, or a priority band: its ground under all of it, its head with a tick for the whole group, then its rows."""

    def __init__(self, dialog: BulkTodayDialog, body: QWidget, group: Group) -> None:
        super().__init__(body)
        self.dialog, self.group = dialog, group
        now = group.key == today_bulk.NOW
        self.ground, self.ink, self.dot = ("now", "accent", "accent") if now else (ground_of(group.key), ink_of(group.key), colour_of(group.key))
        self.tick = Tick(self, f"Every task in {group.name}")
        self.tick.setToolTip("Tick every task here")
        self.tick.clicked.connect(self._all)
        self.rows = [RowLine(dialog, self, r) for r in group.rows]

    def _all(self, on: bool) -> None:
        for r in self.rows:
            r.tick.blockSignals(True)
            r.tick.setChecked(on)
            r.tick.blockSignals(False)
            r.tick.update()
        self.dialog.ticked()

    def show_ticks(self) -> None:
        n = sum(r.tick.isChecked() for r in self.rows)
        self.tick.setChecked(n == len(self.rows))
        self.tick.some = 0 < n < len(self.rows)
        self.tick.update()

    def place(self, c: Columns) -> int:
        self.tick.move(c.tick, (HEAD - 28) // 2)
        y = HEAD
        for r in self.rows:
            r.setGeometry(0, y, c.width, r.height_for())
            r.place(c)
            y += r.height()
        return y + 6

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_colour(self.ground))
        p.drawRoundedRect(self.rect(), tokens.RADIUS_L, tokens.RADIUS_L)
        x = INSET + TICK
        p.setBrush(_colour(self.dot))
        p.drawEllipse(QRectF(x + 4, HEAD / 2 - 4, 8, 8))
        p.setPen(_colour(self.ink))
        p.setFont(self.dialog.fonts["head"])
        name = QRect(x + LEAD, 0, self.width() - x - LEAD, HEAD)
        p.drawText(name, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.group.name)
        wide = p.fontMetrics().horizontalAdvance(self.group.name)
        p.setFont(self.dialog.fonts["caption"])
        p.setPen(_colour("text2"))
        p.drawText(name.adjusted(wide + 8, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, str(len(self.rows)))
        p.end()


class Names(QWidget):
    """The columns' names, once, over the scrolling part."""

    def __init__(self, dialog: BulkTodayDialog) -> None:
        super().__init__(dialog)
        self.dialog = dialog
        self.columns: Columns | None = None
        self.setFixedHeight(20)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        c = self.columns
        if c is None:
            return
        p = QPainter(self)
        p.setFont(self.dialog.fonts["label"])
        p.setPen(_colour("text2"))
        places = [("Task", c.title, c.title_width), ("On Today because", *c.why), *((name, c.cells[f][0] + 8, c.cells[f][1]) for f, name in DATES.items())]
        for words, x, w in places:
            p.drawText(QRect(x, 0, w, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, words)
        p.end()


class Bar(QWidget):
    """What the ticked rows are all set to (decision 1703): a date, a state, or Discard."""

    def __init__(self, dialog: BulkTodayDialog) -> None:
        super().__init__(dialog)
        self.dialog = dialog
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.words = QLabel(objectName="bulkTicked")
        lay.addWidget(self.words)
        lay.addSpacing(8)
        self.which = "due"
        self.kind = DropButton("Due")
        self.kind.setToolTip("Which date to set")
        self.kind.clicked.connect(self._kinds)
        self.cell = DateCell(self, "The date for every ticked task", None, dialog.today, dialog.choices, field=True)
        self.cell.setFixedSize(CELL, BAR - 2)
        self.cell.opened.connect(lambda: dialog.cell_opened(self.cell))
        self.cell.entered.connect(self.set_date)
        self.cell.refused.connect(dialog.say)
        self.cell.edited.connect(self._edited)
        self.cell.closed.connect(lambda: QTimer.singleShot(0, self, dialog.show_bar))
        self.set = QPushButton("Set")
        self.set.setEnabled(False)
        self.set.clicked.connect(lambda _=False: self.set_date())
        self.states = DropButton("State")
        self.states.clicked.connect(self._states)
        self.discard = QPushButton("Discard")
        self.discard.clicked.connect(lambda _=False: self._discard())
        self.said = QLabel(objectName="bulkSaid")
        self.clear = QPushButton("Clear ticks", objectName="link")
        self.clear.clicked.connect(lambda _=False: dialog.clear_ticks())
        for w in (self.kind, self.cell, self.set, self.states, self.discard, self.said):
            if isinstance(w, QPushButton):
                w.setAutoDefault(False)
                w.installEventFilter(self)
            lay.addWidget(w)
        self.clear.installEventFilter(self)
        lay.addStretch()
        self.clear.setAutoDefault(False)
        lay.addWidget(self.clear)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        """Enter on one of its buttons is that button's, as Space is, not the window's OK; but Discard's is only Space."""
        if event.type() == QEvent.Type.KeyPress and _is_enter(event):
            if watched is self.discard:
                self.dialog.say(SPACE)
            else:
                watched.click()
            return True
        return False

    def _edited(self) -> None:
        self.set.setEnabled(self.cell.given)
        self.dialog.say("")
        if self.cell.given:
            self.said.clear()

    def show_count(self, n: int) -> None:
        self.words.setText(f"{n} ticked")
        self.said.clear()
        for w in (self.states, self.discard):
            w.setEnabled(n > 0)

    def problem(self) -> str:
        """Why OK can't be taken yet: what's typed here isn't on any task until Set, so it would be lost."""
        return (self.cell.problem() or UNSET) if self.cell.given else ""

    def _tell(self, done: int, skipped: list[str]) -> None:
        self.said.setText(f"Set on {done}" + (f" · {len(skipped)} skipped" if skipped else ""))
        self.said.setToolTip("\n".join(skipped))

    def _kinds(self) -> None:
        menu = QMenu(self)
        for f, name in DATES.items():
            a = menu.addAction(name)
            a.triggered.connect(lambda _=False, f=f: self.pick_kind(f))
        self.dialog.run_menu(menu, self.kind.mapToGlobal(QPoint(0, self.kind.height())))

    def pick_kind(self, f: str) -> None:
        self.which = f
        self.kind.setText(DATES[f])
        self.kind.updateGeometry()

    def set_date(self) -> None:
        """Set: each ticked row's date of that kind, but where it can't be. The bar's own is empty again, so a date there is
        always one not set yet."""
        self.cell.settle()
        value, f = self.cell.value, self.which
        if not self.cell.given:
            return
        wrong = self.cell.problem() or ("" if self.dialog.ticked_rows() else NONE_TICKED)
        self.dialog.say(wrong)
        if wrong:
            return
        self.cell.reset()
        self.cell.focus_closed()
        done, skipped = 0, []
        for r in self.dialog.ticked_rows():
            cell = r.cells[f]
            why = "it's being discarded" if r.discard else cell.plain or (cell.held if value is None else "")
            if why:
                skipped.append(f"{r.row.title}: {why}")
                continue
            if value != cell.value or cell.words:
                cell.set_value(value)
            done += 1
        self._tell(done, skipped)

    def _states(self) -> None:
        self.dialog.run_menu(states_menu(self, "", self.set_state), self.states.mapToGlobal(QPoint(0, self.states.height())))

    def set_state(self, state: str) -> None:
        rows = self.dialog.ticked_rows()
        skipped = [f"{r.row.title}: it's being discarded" for r in rows if r.discard]
        for r in rows:
            if not r.discard:
                r.set_state(state)
        self._tell(len(rows) - len(skipped), skipped)

    def _discard(self) -> None:
        rows = self.dialog.ticked_rows()
        self.dialog.set_discards(rows, True)
        self._tell(sum(r.discard for r in rows), [f"{r.row.title}: {r.stuck}" for r in rows if r.stuck])


class _Body(QWidget):
    """The scrolling part, as tall as its rows, which are placed by hand."""

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        return self.size()


def card_beside(dialog, line) -> None:
    """The lists' own card for a row (decision 1706), beside the window, level with the row; or, on a screen with no room
    there, under the row's title, short of its dates. ``dialog`` has ``cards`` and ``open_cell``, and ``line`` ``row`` and
    ``title_rect``: this window's, and Off Today's (``ui/off_today.py``)."""
    def anchor() -> QRect | None:
        if not line.isVisible() or dialog.open_cell() is not None:
            return None
        r = line.title_rect()
        at = QRect(line.mapToGlobal(r.topLeft()), r.size())
        frame, screen = dialog.frameGeometry(), dialog.screen().availableGeometry()
        room = tokens.SIZE["preview_width"] + tokens.SIZE["preview_gap"]
        if frame.left() - room >= screen.left() or frame.right() + room <= screen.right():
            return QRect(frame.left(), at.top(), frame.width(), at.height())
        return QRect(at.left() - tokens.SIZE["preview_gap"] - 1, at.bottom() + 2, 1, 1)
    dialog.cards.spot(line, anchor, line.row.task)


class BulkTodayDialog(_Form):
    """``zones`` and their ``rows``; ``answer()``, what's changed. ``do``, given the changes, makes them and answers why not,
    or "" once they're made: the window closes only then."""

    KEYS_HINT = "Enter takes a date and goes to the next row's. Ctrl+Enter is OK. Esc puts an open date back, or closes, asking first if you've changed something."

    def __init__(self, browse: BrowseWindow, groups: Sequence[Group], today: date, choices: Sequence[tuple[str, date]],
                 do: Callable[[list[Edit]], str] | None = None, late: bool = False) -> None:
        super().__init__(browse, TITLE)
        self.today, self.choices, self.do, self.browse = today, list(choices), do, browse
        self.model: Model = browse.model()
        self.layout_.setSpacing(10)
        self.commit_button.setText("OK")  # type: ignore[attr-defined]
        struck = QFont(tokens.ui_font())
        struck.setStrikeOut(True)
        self.fonts = {"body": tokens.ui_font(), "struck": struck, "caption": tokens.ui_font(tokens.CAPTION),
                      "label": tokens.ui_font(tokens.LABEL, semibold=True), "head": tokens.ui_font(semibold=True)}
        self.cards = BrowseCards(browse, window=self)
        self.run_menu: Callable[[QMenu, QPoint], object] = lambda menu, at: menu.exec(at)
        n = sum(len(g.rows) for g in groups)
        self.top = QStackedWidget()
        self.top.setFixedHeight(BAR)
        self.how = QLabel(f"{n} task{'' if n == 1 else 's'} on Today. {HOW}", objectName="bulkHow")
        self.how.setMinimumWidth(1)
        self.bar = Bar(self)
        self.top.addWidget(self.how)
        self.top.addWidget(self.bar)
        self.names = Names(self)
        self.body = _Body(objectName="bulkBody")
        self.zones = [Zone(self, self.body, g) for g in groups]
        self.rows = [r for z in self.zones for r in z.rows]
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scroll.setWidget(self.body)
        self.scroll.viewport().installEventFilter(self)
        self.scroll.verticalScrollBar().valueChanged.connect(self._scrolled)
        self.layout_.insertWidget(0, self.top)
        self.layout_.insertWidget(1, self.names)
        self.layout_.insertWidget(2, self.scroll, 1)
        self.foot = QLabel(objectName="bulkFoot")
        self.footer_row.insertWidget(0, self.foot)  # type: ignore[attr-defined]
        self.setMinimumSize(TICK + LEAD + TITLE_LEAST + WHY_LEAST + 3 * (CELL_LEAST + GAP) + BIN + 2 * INSET + 80, 380)
        self.check = self._problem
        if self.rows:  # after the rows, OK then Cancel
            QWidget.setTabOrder(self.rows[-1].bin, self.commit_button)  # type: ignore[attr-defined]
        self.mark_clean()
        self.ticked()
        self.arrange(1100)
        room = self.screen().availableGeometry()
        fit_dialog(self, self.body, max(self.minimumWidth(), min(1160, room.width() - 40)), chrome=self._chrome())
        self._start(late)

    def _start(self, late: bool) -> None:
        """The keyboard starts on the first row's date that brought it here, closed, so what's typed is that date; ``late``:
        the first overdue row's (decision 1715)."""
        row = next((r for r in self.rows if r.row.late(self.today)), None) if late else None
        row = row or next(iter(self.rows), None)
        if row is None:
            return
        cell = next((c for k, c in row.keys if k.come), None) if row.row.why == ("Key date",) else None
        cell = cell or row.cells["deadline" if "Deadline" in row.row.why else "due"]
        if cell.plain:
            cell = row.cells["reminder"]
        cell.focus_closed()
        self.scroll.ensureWidgetVisible(cell, 0, 60)

    # ---- its layout ----
    def _chrome(self) -> int:
        """The height of everything but its rows."""
        return self.layout_.sizeHint().height() - self.scroll.sizeHint().height()

    def arrange(self, width: int = 0) -> None:
        """Every zone and row put in its place; again when the width or a row's height changes. The scroll bar's room is kept
        whether or not it shows, so the dates stay the same width as rows come and go under them."""
        c = Columns((width or self.scroll.width()) - self.scroll.verticalScrollBar().sizeHint().width())
        y = 0
        for z in self.zones:
            z.setGeometry(0, y, c.width, z.place(c))
            y += z.height() + 8
        self.body.resize(c.width, max(0, y - 8))
        self.body.setMinimumHeight(max(0, y - 8))
        self.names.columns = c
        self.names.update()
        cell = self.open_cell()
        if cell is not None:
            cell.place_list()

    def _scrolled(self) -> None:
        self.cards.hide()
        cell = self.open_cell()
        if cell is not None:
            cell.place_list()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        if event.type() == QEvent.Type.Resize and hasattr(self, "scroll") and watched is self.scroll.viewport():
            self.arrange()
        return super().eventFilter(watched, event)

    # ---- its cells ----
    def _cells(self) -> list[DateCell]:
        return [self.bar.cell, *(c for r in self.rows for c in r.all_cells())]

    def open_cell(self) -> DateCell | None:
        return next((c for c in self._cells() if c.box is not None), None)

    def cell_opened(self, cell: DateCell) -> None:
        self.cards.hide()
        self.say("")
        for c in self._cells():
            if c is not cell:
                c.close_box()
        if cell is not self.bar.cell:
            self.scroll.ensureWidgetVisible(cell, 0, 40)
        cell.place_list()

    def next_row(self, line: RowLine, cell: DateCell) -> None:
        """Enter's: the same date on the next row; from a key date, the next key date, then the next row's Due."""
        name = next((f for f, c in line.cells.items() if c is cell), "")
        at = self.rows.index(line)
        if not name:
            mine = [c for _k, c in line.keys]
            if mine.index(cell) + 1 < len(mine):
                mine[mine.index(cell) + 1].open_box()
                return
        for r in self.rows[at + 1:]:
            to = r.cells[name or "due"]
            if not to.plain and to.isEnabled():
                to.open_box()
                return
        self.commit_button.setFocus()  # type: ignore[attr-defined]

    def show_card(self, line: RowLine) -> None:
        card_beside(self, line)

    # ---- its rows ----
    def ticked_rows(self) -> list[RowLine]:
        return [r for r in self.rows if r.tick.isChecked()]

    def ticked(self) -> None:
        n = len(self.ticked_rows())
        for z in self.zones:
            z.show_ticks()
        self.bar.show_count(n)
        self.show_bar()

    def show_bar(self) -> None:
        """The bar while anything's ticked, or typed in it. Before it goes, the keyboard goes back to the rows."""
        stays = bool(self.ticked_rows()) or self.bar.cell.given or self.bar.cell.box is not None
        if not stays and self.top.currentWidget() is self.bar and self.bar.isAncestorOf(self.focusWidget() or self):
            to = next((c for r in self.rows for c in (r.cells["due"], r.cells["reminder"]) if not c.plain and c.isEnabled()), None)
            (to.focus_closed if to is not None else self.commit_button.setFocus)()  # type: ignore[attr-defined]
        self.top.setCurrentWidget(self.bar if stays else self.how)

    def clear_ticks(self) -> None:
        for r in self.rows:
            r.tick.blockSignals(True)
            r.tick.setChecked(False)
            r.tick.blockSignals(False)
            r.tick.update()
        self.bar.cell.reset()
        self.ticked()

    def set_discards(self, lines: Sequence[RowLine], on: bool) -> None:
        """Discard, or not, on some rows: a row whose subtasks stay can't go, so it says why and stays (decision 1713)."""
        ids = {r.row.task for r in lines}
        wanted = {r.row.task for r in self.rows if (on if r.row.task in ids else r.discard)}
        going, why = today_bulk.discardable(self.model, wanted, self.today)
        for r in self.rows:
            task = r.row.task
            if task in wanted or r.discard or r.stuck:
                r.set_discard(task in going, why.get(task, ""))
        self.count()

    def answer(self) -> list[Edit]:
        return [e for r in self.rows if (e := r.edit()).count]

    def count(self) -> None:
        """The foot's words, and nothing wrong said any more."""
        self.say("")
        edits = {r: e for r in self.rows if (e := r.edit()).count}
        n, off = sum(e.count for e in edits.values()), sum(today_bulk.leaves(r.row, e, self.today) for r, e in edits.items())
        self.foot.setText((f"{n} change{'' if n == 1 else 's'}" + (f" · {off} leave{'s' if off == 1 else ''} Today" if off else "")) if n else "")

    def snapshot(self) -> object:
        return any(r.touched() for r in getattr(self, "rows", ())) or self.bar.cell.given

    # ---- OK ----
    def say(self, text: str) -> None:
        self.error.setText(text)
        self.error.setVisible(bool(text))

    def _problem(self) -> str | None:
        for r in self.rows:
            if r.discard:
                continue
            for c in r.all_cells():
                problem = c.problem()
                if problem:
                    c.open_box()
                    return problem
        problem = self.bar.problem()
        if problem:
            self.bar.cell.open_box()
        return problem or None

    def _settle(self) -> None:
        cell = self.open_cell()
        if cell is not None:
            cell.settle()

    def reject(self) -> None:
        self._settle()  # a line reached with the arrows is a change to ask about
        super().reject()

    def _accept(self) -> None:
        self._settle()
        problem = self.check()
        if problem is None and self.do is not None and (edits := self.answer()):
            problem = self.do(edits)
        self.say(problem or "")
        if not problem:
            self.accept()


def run(browse: BrowseWindow, tell: Tell | None = None, late: bool = False) -> None:
    """The window, then what it did, said with Undo for ten seconds; ``tell`` says it in the Today side panel too. ``late``:
    it opens at the first overdue row."""
    ctx, today = browse.ctx, browse.today()
    m = browse.model()
    groups = today_bulk.groups(m, current.listed(browse.conn, m), today, browse._workdays())
    if not groups:
        if tell is not None:
            tell(NOTHING, None)
        browse.say(NOTHING)
        return
    shown = [r for g in groups for r in g.rows]
    done: list[Outcome] = []

    def do(edits: list[Edit]) -> str:
        said: list[str] = []
        out = browse._do(lambda: today_bulk.apply(browse.conn, ctx.data_root, ctx.fs, ctx.settings, shown, edits, browse._now(), browse.model()),
                         browse.sel, say=lambda text, error=False: said.append(text) if error else browse.say(text))
        if not isinstance(out, Outcome):
            return said[-1] if said else "Nothing was changed."
        done.append(out)
        return ""

    dialog = BulkTodayDialog(browse, groups, today, today_bulk.choices(today, browse._workdays()), do, late)
    try:
        browse.run_dialog(dialog)
    finally:
        dialog.deleteLater()
    if not done:
        return
    said(browse, tell, done[0], lambda was: today_bulk.undo(browse.conn, ctx.data_root, ctx.fs, ctx.settings, was, browse._now(), browse.model()))


def said(browse: BrowseWindow, tell: Tell | None, out: Outcome, put_back: Callable[[object], Outcome]) -> None:
    """What a window's OK did, on the browse window's line and by ``tell``, with Undo for ten seconds, once: ``put_back``,
    given the outcome's ``undo``, puts it all back."""
    line = out.message + (" Problems: " + " ".join(out.problems) if out.problems else "")
    was, undone = out.undo, []
    if was is None:
        if tell is not None:
            tell(line, None)
        browse.say(line)
        return

    def failed(text: str, error: bool = False) -> None:
        browse.say(text, error=error)
        if tell is not None and error:
            tell(text, None)

    def undo() -> None:
        if undone:
            return
        undone.append(True)
        back = browse._do(lambda: put_back(was), browse.sel, say=failed)
        if isinstance(back, Outcome) and tell is not None:
            tell(back.message, None)

    if tell is not None:
        tell(line, undo)
    browse.say_undo(line, undo)


# ---- Today's line about the first day's overdue tasks (decision 1647) ----
def hide_first(browse: BrowseWindow) -> None:
    """Its ×: the line is gone for good."""
    browse.ctx.keep_state(DUE_FIRST, "")


class FirstLine(QWidget):
    """"14 overdue tasks were added. Give them new dates…", wrapped where it's narrow, with its ×."""

    def __init__(self, words: str, open_it: Callable[[], None], hide: Callable[[], None]) -> None:
        super().__init__(objectName="firstDue")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 4, 4, 4)
        lay.setSpacing(4)
        self.words = QLabel(objectName="firstDueWords")
        self.words.setTextFormat(Qt.TextFormat.RichText)
        self.words.setWordWrap(True)
        self.words.setText(f'{words} <a href="new-dates" style="color:{tokens.colour("accent")}; text-decoration:none">Give them new dates…</a>')
        self.words.setToolTip(TIP)
        self.words.linkActivated.connect(lambda _href: open_it())
        lay.addWidget(self.words, 1)
        self.cross = QPushButton(objectName="firstDueHide")
        self.cross.setIcon(icon("close", tokens.colour("text2")))
        self.cross.setIconSize(icon_size(14))
        self.cross.setFixedSize(24, 24)
        self.cross.setToolTip(HIDE_TIP)
        self.cross.setAccessibleName(HIDE_TIP)
        self.cross.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.cross.clicked.connect(lambda _=False: hide())
        lay.addWidget(self.cross, 0, Qt.AlignmentFlag.AlignTop)


def first_line(browse: BrowseWindow, open_it: Callable[[], None], hide: Callable[[], None]) -> FirstLine | None:
    """The line, or None when there's nothing to say."""
    words = today_bulk.first_words(browse.conn, browse.model(), browse.today())
    return FirstLine(words, open_it, hide) if words else None


def add_first_line(browse: BrowseWindow) -> None:
    """The line at the Today view's top, under its title. Not a row of the list: its rows all have one height, so a line
    wrapped in a narrow pane would make every row as tall."""
    line = first_line(browse, lambda: run(browse, late=True), browse.hide_first_due)
    if line is not None:
        browse.head.chip_rows.addWidget(line)  # emptied at each render, as the view's other controls are
        browse.head.chip_rows.addSpacing(8)
