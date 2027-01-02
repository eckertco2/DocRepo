"""Off Today's window (release 5.342, the design workspace's ``docs/mods/work-and-places-plan.md``, decisions 1717 to
1727): what Done, Space, Remove or Delete on an open project's Today row, or its work window's Done for today, opens.
``docrepo.off_today`` works it out and makes the change; this module asks.

The project and its latest update; what brings it back to Today next, or, in the caution colours, that nothing will; every
open task under it, a line each, with its state's circle and its Reminder or Due to change there; a line for a next step; and
the project's own Reminder. The words and the main button follow each change. Nothing changes until OK (Ctrl+Enter): one
save, said with Undo for ten seconds; one that can't be made says why here, and changes nothing.

``run`` is called from ``BrowseWindow.close_today_item`` alone, for the ways in that ask (its ``check``).
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QPoint, QRect, Qt
from PySide6.QtGui import QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import QAbstractButton, QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QScrollArea, QVBoxLayout, QWidget

from docrepo import current, off_today, today_bulk, usage_count, waits
from docrepo.dates import long_date
from docrepo.edits import Outcome
from docrepo.model import AgendaItem, Model
from docrepo.off_today import Back, Found, Line, Step, View
from docrepo.today_bulk import DATES, Edit
from docrepo.ui import tokens
from docrepo.ui.browse_cards import BrowseCards
from docrepo.ui.date_cell import DateCell
from docrepo.ui.dialogs import _Form
from docrepo.ui.icons import tinted
from docrepo.ui.look import paint_focus_ring
from docrepo.ui.state_menu import states_menu
from docrepo.ui.task_tile import lead_of
from docrepo.ui.today_bulk import StateDot, Tell, _Body, _colour, _is_enter, _Mark, card_beside, said
from docrepo.ui.widgets import ElidedLabel

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow

TITLE = off_today.NAME
KEEP, OK, NO_REMINDER = "Keep on Today", "OK, off Today", "Take it off, no reminder"
#: The menu lines' tooltip for a project, in the Today view, the side panel and the work window.
TIP = "Shows what will bring it back to Today first; nothing changes until OK"
ADD, AGAIN = "Add a next step", "Check on this again"
AGAIN_TIP = "The project's own Reminder: it's back on Today that day"
NO_WORDS = "The next step has a day but no words yet. Type it, or set its day to No date."
#: Said after what has changed since the window was opened, once it's up to date again.
AGAIN_OK = "Nothing was saved. The list is up to date now, with your changes in it: look, then press OK again."
#: The room a row's parts take, in pixels: a line, a cell's height, the circle's column, the date's word, its cell, the gap
#: between them, and the window's width and margins.
LINE, CELL_H, LEAD, WORD, CELL, GAP, WIDTH, EDGE = 32, 28, 30, 78, 122, 4, 600, 14
CROSS, NARROW = 24, 480


class Which(QAbstractButton):
    """Which date a row's cell is: "Reminder" or "Due", a menu of the two; only the word where it can be just one."""

    def __init__(self, parent: QWidget, title: str, pick: Callable[[str], None], run_menu: Callable[[QMenu, QPoint], object], fixed: bool = False) -> None:
        super().__init__(parent)
        self.which, self.fixed, self._pick, self._run = "reminder", fixed, pick, run_menu
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus if fixed else Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(f"Which date: {title}")
        if not fixed:
            self.setToolTip("Reminder or Due")
        self.clicked.connect(lambda _=False: self.menu())
        self.show_which("reminder")

    def show_which(self, which: str) -> None:
        self.which = which
        self.setText(DATES[which])
        self.setAccessibleDescription(DATES[which])
        self.update()

    def menu(self) -> None:
        if self.fixed or not self.isEnabled():
            return
        menu = QMenu(self)
        for f in ("reminder", "due"):
            a = menu.addAction(DATES[f])
            a.setCheckable(True)
            a.setChecked(f == self.which)
            a.triggered.connect(lambda _=False, f=f: self._pick(f))
        self._run(menu, self.mapToGlobal(QPoint(0, self.height())))

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        on = self.isEnabled() and not self.fixed
        if on and self.underMouse():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_colour("pressed"))
            p.drawRoundedRect(self.rect().adjusted(0, 3, 0, -3), tokens.RADIUS_S, tokens.RADIUS_S)
        p.setFont(tokens.ui_font(tokens.CAPTION))
        p.setPen(_colour("text2" if self.isEnabled() else "disabled"))
        r = self.rect().adjusted(6, 0, -4, 0)
        p.drawText(r, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        if on:
            size = 12
            p.drawPixmap(r.left() + p.fontMetrics().horizontalAdvance(self.text()) + 4, (self.height() - size) // 2 + 1,
                         tinted("chevron-down", tokens.colour("text2"), size, max(1.0, self.devicePixelRatioF())))
        if self.hasFocus():
            paint_focus_ring(p, self.rect())
        p.end()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if _is_enter(event):
            self.click()
            return
        super().keyPressEvent(event)


class _Days:
    """A row's Reminder and Due, one shown at a time (decision 1722): the word, and the cell that's its date. A day picked for
    one goes with the word when it's changed to the other, as the day is what was meant; so does one that can't be taken."""

    def __init__(self, dialog: OffTodayDialog, parent: QWidget, title: str, values: dict[str, str | None], which: str, *, held: dict[str, str] | None = None,
                 fixed: bool = False, field: bool = False, moved: Callable[[], None]) -> None:
        self.dialog = dialog
        self.word = Which(parent, title, self.pick, dialog.show_menu, fixed)
        self.cells: dict[str, DateCell] = {}
        for f in ("reminder",) if fixed else ("reminder", "due"):
            value = values.get(f)
            cell = DateCell(parent, f"{DATES[f]}: {title}", value, dialog.today, dialog.choices, held=(held or {}).get(f, ""), field=field,
                            late=f == "due" and bool(value) and value < dialog.today.isoformat())  # type: ignore[operator]
            cell.edited.connect(moved)
            cell.opened.connect(lambda c=cell: dialog.cell_opened(c))
            cell.refused.connect(dialog.say)
            self.cells[f] = cell
        self.show_which(which)

    @property
    def cell(self) -> DateCell:
        return self.cells[self.word.which]

    def show_which(self, which: str) -> None:
        self.word.show_which(which)
        for f, c in self.cells.items():
            c.setVisible(f == which)

    def pick(self, which: str) -> None:
        was, to = self.cell, self.cells[which]
        if was is to:
            return
        was.settle()
        day, words, problem = was.value if was.changed() else None, was.words, was.problem()
        if day or problem:
            was.reset()
        self.show_which(which)
        if words:  # what can't be read, or a day that's past, goes too, and is still said
            to.set_words(words)
        elif day:
            to.set_value(day)
        to.focus_closed()
        if (words or day) and to.problem():
            self.dialog.say(to.problem())

    def values(self) -> dict[str, str | None]:
        """Each date changed that can be taken, by name."""
        return {f: c.value for f, c in self.cells.items() if c.changed() and not c.words}

    def place(self, right: int, y: int) -> None:
        for c in self.cells.values():
            c.setGeometry(right - CELL, y + (LINE - CELL_H) // 2, CELL, CELL_H)
        self.word.setGeometry(right - CELL - GAP - WORD, y + (LINE - CELL_H) // 2, WORD, CELL_H)

    def parts(self) -> list[QWidget]:
        return [self.word, *self.cells.values()]


def days_left(width: int) -> int:
    """Where a row's date column starts, in a row ``width`` wide."""
    return width - CELL - GAP - WORD


class RowLine(QWidget):
    """A task under the project. ``edit()`` is what's changed on it. Its title and what it says beside it are painted."""

    def __init__(self, dialog: OffTodayDialog, line: Line) -> None:
        super().__init__(dialog.body)
        self.dialog, self.line, self.row = dialog, line, line.row
        self.state, self.back, self.over = line.row.state, dialog.backs.get(line.row.task, line.back), False
        row = line.row
        self.setMouseTracking(True)
        self.dot = StateDot(self)
        self.dot.clicked.connect(self._states)
        only = row.routine or row.is_project  # neither comes back by a Due
        which = "due" if not only and (line.back.what == "Due" or (line.back.what != "Reminder" and row.due and not row.reminder)) else "reminder"
        self.days = _Days(dialog, self, row.title, {"reminder": row.reminder, "due": row.due}, which, held=dict(row.held), fixed=only, moved=self._edited)
        for w in (self.dot, *self.days.parts()):
            w.installEventFilter(self)
        self.setAccessibleName(row.title)

    def edit(self) -> Edit:
        """Its state, and its dates unless it's being closed."""
        return Edit(self.row.task, self.state if self.state != self.row.state else None, {} if self.closing() else self.days.values())

    def closing(self) -> bool:
        return self.state == "Closed"

    def touched(self) -> bool:
        return self.state != self.row.state or any(c.changed() for c in self.days.cells.values())

    def problem(self) -> DateCell | None:
        """The cell whose date can't be taken."""
        return None if self.closing() else next((c for c in self.days.cells.values() if c.problem()), None)

    # ---- changes ----
    def _edited(self) -> None:
        self.update()
        self.dialog.count()

    def show_back(self, back: Back) -> None:
        """When it's back now: after a change to it, or to a date its own follows."""
        if back != self.back:
            self.back = back
            self.update()

    def rebase(self, line: Line) -> None:
        """The task as it is now, changed elsewhere while the window was open: what's been changed here stays."""
        kept = self.state != self.row.state
        self.line, self.row = line, line.row
        if not kept:
            self.state = line.row.state
        today = self.dialog.today.isoformat()
        for f, c in self.days.cells.items():
            day = getattr(line.row, f)
            c.setAccessibleName(f"{DATES[f]}: {line.row.title}")
            c.rebase(day, line.row.held.get(f, ""), f == "due" and bool(day) and day < today)
        self.days.word.setAccessibleName(f"Which date: {line.row.title}")
        self.setAccessibleName(line.row.title)
        self._state_shown()
        self.update()

    def _states(self) -> None:
        self.dialog.show_menu(states_menu(self, self.state, self.set_state), self.dot.mapToGlobal(QPoint(0, self.dot.height())))

    def set_state(self, state: str) -> None:
        self.state = state
        self._state_shown()
        self._edited()

    def _state_shown(self) -> None:
        self.dot.setToolTip("" if self.state == self.row.state else f"It was {self.row.state}")
        self.dot.setAccessibleDescription(self.state)
        self.dot.update()
        for w in self.days.parts():
            w.setEnabled(not self.closing())

    # ---- what it says beside its title ----
    def words(self) -> str:
        """Whom it waits on, or its state when it's under way (Not started goes unsaid, as the circle has it); and when it's
        back, where the date shown isn't what says so."""
        wait = self.dialog.waits.get(self.row.task)
        out = [f"Waiting on {waits.who(self.dialog.model, wait)}" if wait is not None and (wait.on or wait.on_meeting) and self.state == self.row.state
               else "" if self.state == "Not started" else self.state]
        b, cell = self.back, self.days.cell
        if b.here:
            out.append("on Today now")
        elif b.day is not None and (cell.value != b.day.isoformat() or b.what != DATES[self.days.word.which]):
            day = off_today.day_words(b.day, self.dialog.today)
            out.append(f"{b.what} {day}" if b.key or b.what != DATES[self.days.word.which] else f"back {day}")
        return " · ".join(x for x in out if x)

    def place(self, width: int) -> None:
        self.dot.move(0, (LINE - self.dot.height()) // 2)
        self.days.place(width, 0)

    def title_rect(self) -> QRect:
        return QRect(LEAD, 0, days_left(self.width()) - LEAD - 6, LINE)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.over:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_colour("hover"))
            p.drawRoundedRect(self.rect(), tokens.RADIUS_S, tokens.RADIUS_S)
        fonts = self.dialog.fonts
        draw_title(p, self.title_rect(), self.row.title, self.words(), fonts["struck" if self.closing() else "body"], fonts["caption"], faint=self.closing())
        p.end()

    # ---- the pointer ----
    def enterEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().enterEvent(event)
        self.over = True
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().leaveEvent(event)
        self.over = False
        self.update()
        self.dialog.cards.left(self)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self.title_rect().contains(event.position().toPoint()) and self.dialog.open_cell() is None:
            card_beside(self.dialog, self)
        else:
            self.dialog.cards.left(self)

    def eventFilter(self, _watched, event) -> bool:  # noqa: N802 - Qt's name: its parts' own events
        if event.type() == QEvent.Type.Enter:
            self.dialog.cards.left(self)
        elif event.type() == QEvent.Type.FocusIn:
            self.dialog.see(self)
        return False


def draw_title(p: QPainter, r: QRect, title: str, small: str, body: QFont, caption: QFont, faint: bool = False) -> None:
    """A title with small grey words after it, on one line: the words keep up to two fifths of the room, and the title the rest."""
    left = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
    big, little = QFontMetrics(body), QFontMetrics(caption)
    wide = little.horizontalAdvance(small) + 10 if small else 0
    room = max(r.width() - wide, r.width() * 3 // 5) if wide else r.width()
    words = big.elidedText(title, Qt.TextElideMode.ElideRight, room)
    p.setFont(body)
    p.setPen(_colour("text2" if faint else "text"))
    p.drawText(r, left, words)
    x = big.horizontalAdvance(words) + 10
    if small:
        p.setFont(caption)
        p.setPen(_colour("text2"))
        p.drawText(r.adjusted(x, 1, 0, 0), left, little.elidedText(small, Qt.TextElideMode.ElideRight, max(0, r.width() - x)))


class _Cross(_Mark):
    """Takes a step out again before OK."""

    def draw(self, p: QPainter) -> None:
        if self.underMouse():
            self.back(p, "content", "control")
        self.icon_in(p, "close", "text2", 12)


class StepLine(QWidget):
    """A next step added here, made at OK (decision 1724)."""

    def __init__(self, dialog: OffTodayDialog, title: str, which: str, day: str | None) -> None:
        super().__init__(dialog.body)
        self.dialog, self.title = dialog, title
        self.days = _Days(dialog, self, title, {}, which, field=True, moved=dialog.count)
        if day:
            self.days.cell.set_value(day)
        self.cross = _Cross(self, f"Remove {title}", CROSS)
        self.cross.setToolTip("Remove this step")
        self.cross.clicked.connect(lambda _=False: dialog.drop_step(self))
        for w in (*self.days.parts(), self.cross):
            w.installEventFilter(self)

    def step(self) -> Step:
        return Step(self.title, **{self.days.word.which: self.days.cell.value})

    def problem(self) -> DateCell | None:
        return self.days.cell if self.days.cell.problem() else None

    def place(self, width: int) -> None:
        self.days.place(width, 0)
        self.cross.move(days_left(width) - CROSS - 4, (LINE - CROSS) // 2)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        name, colour = lead_of("Not started")
        p.drawPixmap(6, (LINE - 16) // 2, tinted(name, tokens.colour(colour), 16, max(1.0, self.devicePixelRatioF())))
        fonts = self.dialog.fonts
        draw_title(p, QRect(LEAD, 0, self.cross.x() - LEAD - 6, LINE), self.title, "new", fonts["body"], fonts["caption"])
        p.end()

    def eventFilter(self, _watched, event) -> bool:  # noqa: N802 - Qt's name: its parts' own events
        if event.type() == QEvent.Type.FocusIn:
            self.dialog.see(self)
        return False


class Fold(QAbstractButton):
    """"2 parked: they don't come back", opened by a click (decision 1721)."""

    def __init__(self, dialog: OffTodayDialog, words: str) -> None:
        super().__init__(dialog.body)
        self.setText(words)
        self.setCheckable(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.toggled.connect(lambda _on: dialog.folded())

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.underMouse():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_colour("hover"))
            p.drawRoundedRect(self.rect(), tokens.RADIUS_S, tokens.RADIUS_S)
        size = 14
        p.drawPixmap(7, (self.height() - size) // 2, tinted("chevron-down" if self.isChecked() else "chevron-right", tokens.colour("text2"), size, max(1.0, self.devicePixelRatioF())))
        p.setFont(tokens.ui_font(tokens.CAPTION))
        p.setPen(_colour("text2"))
        p.drawText(self.rect().adjusted(LEAD, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        if self.hasFocus():
            paint_focus_ring(p, self.rect())
        p.end()

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if _is_enter(event):
            self.click()
            return
        super().keyPressEvent(event)


class NextLine(QWidget):
    """What brings the project back next, its day in bold; in the caution colours when nothing does."""

    def __init__(self) -> None:
        super().__init__()
        self.words, self.bold, self.none = "", "", False
        self.setFixedHeight(LINE)

    def show_words(self, words: str, bold: str, none: bool) -> None:
        self.words, self.bold, self.none = words, bold, none
        self.setAccessibleName(words)
        self.setToolTip(words if QFontMetrics(tokens.ui_font(semibold=True)).horizontalAdvance(words) > self.width() - 20 else "")
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_colour("caution_bg" if self.none else "sunken"))
        p.drawRoundedRect(self.rect(), tokens.RADIUS_S, tokens.RADIUS_S)
        p.setPen(_colour("caution" if self.none else "text"))
        r = self.rect().adjusted(10, 0, -10, 0)
        before, _, rest = self.words.partition(self.bold) if self.bold else (self.words, "", "")
        for text, strong in ((before, False), (self.bold, True), (rest, False)):
            if not text or r.width() <= 0:
                continue
            p.setFont(tokens.ui_font(semibold=strong))
            m = p.fontMetrics()
            p.drawText(r, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, m.elidedText(text, Qt.TextElideMode.ElideRight, r.width() + 1))
            r.setLeft(r.left() + m.horizontalAdvance(text))
        p.end()


class _Strip(QWidget):
    """A line under the list with a date at its end: Add a next step, or Check on this again."""

    def __init__(self, dialog: OffTodayDialog) -> None:
        super().__init__(dialog)
        self.setFixedHeight(LINE)
        self.left: QWidget | None = None
        self.days: _Days | None = None

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        self.place()

    def place(self, spare: int = 0) -> None:
        """Its parts under the rows' own, ``spare`` narrower while the list has a scroll bar."""
        w = self.width() - spare
        if self.days is not None and self.left is not None:
            self.days.place(w, 0)
            self.left.setGeometry(LEAD - 8, (LINE - CELL_H) // 2, days_left(w) - LEAD + 2, CELL_H)


class OffTodayDialog(_Form):
    """``view`` is what it shows, and ``answer(remind)`` what's been put in it: the edits and the steps, with the project's
    Reminder set to the main button's day when ``remind``. ``do``, given those, makes the change and answers why not, or ""."""

    KEYS_HINT = "Ctrl+Enter is the main button. Esc puts an open date back, or keeps it on Today, asking first if you've changed something."

    def __init__(self, browse: BrowseWindow, view: View, choices: Sequence[tuple[str, date]], week: date,
                 do: Callable[[list[Edit], list[Step]], str] | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent or browse, TITLE)
        self.browse, self.view, self.choices, self.week, self.do = browse, view, list(choices), week, do
        self.model: Model = browse.model()
        self.today = view.board.today
        self.parked = view.project.state == "Parked"
        self.waits = waits.open_waits(self.model)
        self.setMinimumWidth(NARROW)
        self.setMaximumWidth(WIDTH)
        self.layout_.setContentsMargins(EDGE, 12, EDGE, 12)
        self.layout_.setSpacing(8)
        struck = QFont(tokens.ui_font())
        struck.setStrikeOut(True)
        self.fonts = {"body": tokens.ui_font(), "struck": struck, "caption": tokens.ui_font(tokens.CAPTION)}
        self.cards = BrowseCards(browse, window=self)
        self.run_menu: Callable[[QMenu, QPoint], object] = lambda menu, at: menu.exec(at)

        head = QVBoxLayout()
        head.setSpacing(2)
        self.name = ElidedLabel(view.project.title, objectName="offTitle")
        head.addWidget(self.name)
        self.update_line = ElidedLabel(view.update, objectName="offUpdate")
        self.update_line.setVisible(bool(view.update))
        head.addWidget(self.update_line)
        self.next = NextLine()

        self.body = _Body(objectName="bulkBody")
        self.no_day_fold: Fold | None = None
        self.parked_fold: Fold | None = None
        self._sort_lines()
        #: When each task changed here, or whose date follows one that is, comes back (``off_today.outlook``).
        self.backs: dict[str, Back] = {}
        #: The rows built so far, by task: one is built only once it's near what's in sight, so 1,500 open at once.
        self.rows: dict[str, RowLine] = {}
        self.steps: list[StepLine] = []
        self.entries: list[Line | StepLine | Fold] = []
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scroll.setWidget(self.body)
        self.scroll.viewport().installEventFilter(self)
        self.scroll.verticalScrollBar().valueChanged.connect(self._scrolled)

        self.add = _Strip(self)
        self.step = QLineEdit(self.add, objectName="offStep")
        self.step.setPlaceholderText(ADD)
        self.step.setAccessibleName(ADD)
        self.step.textChanged.connect(lambda _text: self.count())
        self.step.installEventFilter(self)
        self.add.left = self.step
        self.add.days = _Days(self, self.add, ADD, {}, "reminder", field=True, moved=self.count)
        self.add.days.cells["reminder"].entered.connect(self.add_step)
        self.add.days.cells["due"].entered.connect(self.add_step)
        self.again = _Strip(self)
        label = QLabel(AGAIN, self.again, objectName="offAgain")
        label.setToolTip(AGAIN_TIP)
        self.again.left = label
        self.again.days = _Days(self, self.again, AGAIN, {"reminder": view.project.reminder}, "reminder", held=dict(view.project.held), fixed=True, field=True,
                                moved=self.count)
        self.again.days.word.hide()
        self.again.setVisible(not self.parked)  # parked, no Reminder brings it back
        self.layout_.insertLayout(0, head)
        self.layout_.insertWidget(1, self.next)
        self.layout_.insertWidget(2, self.scroll, 1)
        under = QVBoxLayout()
        under.setSpacing(0)
        under.addWidget(self.add)
        under.addWidget(self.again)
        self.layout_.insertLayout(3, under)

        self.cancel_button.setText(KEEP)  # type: ignore[attr-defined]
        self.other = QPushButton(NO_REMINDER)
        self.other.setAutoDefault(False)
        self.other.clicked.connect(lambda _=False: self._finish(remind=False))
        row: QHBoxLayout = self.footer_row  # type: ignore[attr-defined]
        note = row.itemAt(0).widget()  # three buttons leave the keys' hint no room beside them
        row.removeWidget(note)
        self.layout_.insertWidget(self.layout_.count() - 1, note)
        row.insertWidget(row.count() - 1, self.other)
        self.remind = False
        self.moved = False  # the keyboard, off the main button since the window opened
        self.commit_button.installEventFilter(self)  # type: ignore[attr-defined]
        self.count()
        self.mark_clean()
        self.arrange(WIDTH - 2 * EDGE)
        self.scroll.setMinimumHeight(min(self.body.height(), 3 * LINE))
        self._fit(WIDTH)
        self.commit_button.setFocus()  # type: ignore[attr-defined]

    # ---- its layout ----
    def _sort_lines(self) -> None:
        """The view's lines as shown, and those folded, with their folds: again after ``reread``, as open as they were."""
        plain = [x for x in self.view.lines if not x.parked]
        no_day = [x for x in plain if not x.back]
        kept = no_day[off_today.NO_DAY_SHOWN:] if len(no_day) > off_today.NO_DAY_SHOWN else []
        parked = [x for x in self.view.lines if x.parked]
        self.shown, self.kept, self.parked_lines = plain[:len(plain) - len(kept)], kept, parked

        def fold(old: Fold | None, words: str) -> Fold | None:
            new = Fold(self, words) if words else None
            if old is not None:
                if new is not None and old.isChecked():
                    new.blockSignals(True)
                    new.setChecked(True)
                    new.blockSignals(False)
                old.hide()
                old.deleteLater()
            return new
        self.no_day_fold = fold(self.no_day_fold, f"{len(kept)} more with no day" if kept else "")
        self.parked_fold = fold(self.parked_fold, "" if not parked else "1 parked: it doesn't come back" if len(parked) == 1 else f"{len(parked)} parked: they don't come back")

    def reread(self, view: View) -> list[str]:
        """The window brought up to date with ``view``, changed elsewhere while it was open: every change and step made here
        stays, but on a task that's no longer there to change. Returns those tasks' titles."""
        self._settle()
        self.view, self.model = view, self.browse.model()
        self.waits = waits.open_waits(self.model)
        lines, dropped = {x.row.task: x for x in view.lines}, []
        for x, row in list(self.rows.items()):
            line = lines.get(x)
            if line is not None and (line.row.routine or line.row.is_project) == row.days.word.fixed:
                row.rebase(line)
                continue
            if row.touched():
                dropped.append(row.row.title)
            del self.rows[x]
            row.hide()
            row.deleteLater()
        self._sort_lines()
        self.name.setText(view.project.title)
        self.update_line.setText(view.update)
        self.update_line.setVisible(bool(view.update))
        self.parked = view.project.state == "Parked"
        self.again.days.cell.rebase(view.project.reminder, view.project.held.get("reminder", ""))  # type: ignore[union-attr]
        self.again.setVisible(not self.parked)
        self.count()
        self.arrange()
        self._fit()
        return dropped

    def _entries(self) -> list[Line | StepLine | Fold]:
        out: list[Line | StepLine | Fold] = [*self.shown]
        for fold, lines, steps in ((self.no_day_fold, self.kept, self.steps), (self.parked_fold, self.parked_lines, [])):
            if fold is not None:
                out += [fold, *(lines if fold.isChecked() else [])]
            out += steps
        return out

    def arrange(self, width: int = 0) -> None:
        """Every line put in its place, again when the width, the folds or the steps change. The scroll bar's room is kept only
        while there is one."""
        self.entries = self._entries()
        full = len(self.entries) * LINE
        self.body.resize(max(1, width or self.scroll.viewport().width()), full)
        self.body.setMinimumHeight(full)
        self.scroll.setVisible(bool(self.entries))
        for x in self.rows.values():
            x.hide()
        for f in (self.no_day_fold, self.parked_fold):
            if f is not None:
                f.show()
        self._build()
        for strip in (self.add, self.again):
            strip.place(0 if width else self.scroll.width() - self.scroll.viewport().width() if self.entries else 0)

    def _fit(self, width: int = 0) -> None:
        """As tall as its lines need, up to most of the screen; once open it only grows, for a step added or a fold opened, and
        moves up when that would take it off the screen."""
        self.layout_.invalidate()
        room = self.screen().availableGeometry()
        rest = self.layout_.sizeHint().height() - (self.scroll.sizeHint().expandedTo(self.scroll.minimumSizeHint()).height() if self.entries else 0)
        tall = min(int(room.height() * 0.85), rest + (self.body.height() if self.entries else 0))
        if width or tall > self.height():
            self.resize(width or self.width(), tall)
        if not width and self.frameGeometry().bottom() > room.bottom():
            self.move(self.x(), max(room.top(), room.bottom() - self.frameGeometry().height()))

    def folded(self) -> None:
        """A fold opened or closed."""
        self.arrange()
        self._fit()

    def _build(self) -> None:
        """The lines in sight, and a screenful each way, built where they aren't and put in their places."""
        w, top = self.body.width(), self.scroll.verticalScrollBar().value()
        tall = max(self.scroll.viewport().height(), 12 * LINE)
        first, last = max(0, (top - tall) // LINE), (top + 2 * tall) // LINE
        before: QWidget | None = None
        for i, x in enumerate(self.entries):
            if isinstance(x, Line):
                if not first <= i <= last and x.row.task not in self.rows:
                    continue
                line = self.rows.get(x.row.task)
                if line is None:
                    line = self.rows[x.row.task] = RowLine(self, x)
                parts: list[QWidget] = [line.dot, *line.days.parts()]
            else:
                line = x
                parts = [x] if isinstance(x, Fold) else [*x.days.parts(), x.cross]
            line.setGeometry(0, i * LINE, w, LINE)
            if not isinstance(line, Fold):
                line.place(w)
            line.show()
            for part in parts:
                if before is not None:
                    QWidget.setTabOrder(before, part)
                before = part
        for part in (self.step, *self.add.days.parts(), *self.again.days.parts(), self.commit_button, self.other, self.cancel_button) if before is not None else ():  # type: ignore[attr-defined, union-attr]
            QWidget.setTabOrder(before, part)  # type: ignore[arg-type]
            before = part

    def see(self, line: QWidget) -> None:
        self.scroll.ensureWidgetVisible(line, 0, LINE)

    def _scrolled(self) -> None:
        self.cards.hide()
        self._build()
        cell = self.open_cell()
        if cell is not None:
            cell.place_list()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        if watched is getattr(self, "commit_button", None):
            return self._main_key(event)
        if event.type() == QEvent.Type.Resize and hasattr(self, "scroll") and watched is self.scroll.viewport():
            self.arrange()
        elif event.type() == QEvent.Type.KeyPress and watched is getattr(self, "step", None) and _is_enter(event):
            self.add_step()
            return True  # never the main button's, a line's Enter too many
        return super().eventFilter(watched, event)

    def _main_key(self, event) -> bool:
        """The main button's keys: the Space or Enter that opened the window, still held, never presses it, nor a second Space
        until the keyboard has been somewhere else in the window. Enter answers at once."""
        kind = event.type()
        if kind == QEvent.Type.FocusOut and event.reason() not in (Qt.FocusReason.ActiveWindowFocusReason, Qt.FocusReason.PopupFocusReason):
            self.moved = True
        if kind not in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            return False
        space = event.key() == Qt.Key.Key_Space
        return (event.isAutoRepeat() and (space or _is_enter(event))) or (space and not self.moved)

    # ---- its cells ----
    def show_menu(self, menu: QMenu, at: QPoint) -> None:
        self.cards.hide()
        self.run_menu(menu, at)

    def _all_days(self) -> list[_Days]:
        return [*(r.days for r in self.rows.values()), *(s.days for s in self.steps), self.add.days, self.again.days]  # type: ignore[list-item]

    def open_cell(self) -> DateCell | None:
        return next((c for d in self._all_days() for c in d.cells.values() if c.box is not None), None)

    def cell_opened(self, cell: DateCell) -> None:
        self.cards.hide()
        self.say("")
        for d in self._all_days():
            for c in d.cells.values():
                if c is not cell:
                    c.close_box()
        if self.body.isAncestorOf(cell):
            self.see(cell)
        cell.place_list()

    # ---- the next steps ----
    def add_step(self) -> None:
        """The line's step onto the list, and the line ready for another."""
        title = " ".join(self.step.text().split())
        days = self.add.days
        cell = days.cell  # type: ignore[union-attr]
        problem = cell.problem()
        if not title or problem:
            if problem or cell.given and cell.value:
                self.say(problem or NO_WORDS)
            self.step.setFocus()
            return
        line = StepLine(self, title, days.word.which, cell.value)  # type: ignore[union-attr]
        self.steps.append(line)
        self.step.clear()
        cell.reset()
        self.arrange()
        self._fit()
        self.see(line)
        self.step.setFocus()
        self.count()

    def drop_step(self, line: StepLine) -> None:
        self.steps.remove(line)
        line.hide()
        line.deleteLater()
        self.arrange()
        self.step.setFocus()
        self.count()

    def _typed(self) -> Step | None:
        """What's in the line and not entered yet, which OK takes too."""
        title, days = " ".join(self.step.text().split()), self.add.days
        return Step(title, **{days.word.which: days.cell.value}) if title else None  # type: ignore[union-attr]

    # ---- what's in it ----
    def _own(self) -> Edit:
        """The project's own Reminder, when it's changed."""
        cell = self.again.days.cell  # type: ignore[union-attr]
        same = not cell.given or cell.words or cell.value == self.view.project.reminder
        return Edit(self.view.project.task, dates={} if same else {"reminder": cell.value})

    def all_steps(self) -> list[Step]:
        typed = self._typed()
        return [*(s.step() for s in self.steps), *([typed] if typed else [])]

    def answer(self, remind: bool = False) -> tuple[list[Edit], list[Step]]:
        own = Edit(self.view.project.task, dates={"reminder": self.week.isoformat()}) if remind else self._own()
        return [e for e in (*(r.edit() for r in self.rows.values()), own) if e.count], self.all_steps()

    def next_back(self) -> Found | None:
        """What brings it back first, with everything put in here."""
        rows = [self.view.project, *(x.row for x in self.view.lines)]
        backs = [self.view.back, *(x.back for x in self.view.lines)]
        return off_today.soonest([*((r.task, r.title, self.backs.get(r.task, b)) for r, b in zip(rows, backs)), *(("", s.title, s.back(self.today)) for s in self.all_steps())])

    def count(self) -> None:
        """The words and the buttons, after a change (decision 1725), and nothing wrong said any more."""
        if not hasattr(self, "other"):
            return
        self.say("")
        self.backs = off_today.outlook(self.model, self.view, self.answer()[0])
        for x, row in self.rows.items():
            row.show_back(self.backs.get(x, row.line.back))
        found = self.next_back()
        back = found[2].day if found is not None else None
        day = off_today.day_words(back, self.today) if back is not None else ""
        self.next.show_words(off_today.next_words(self.view.project.task, found, self.today, self.parked),
                             day if found is not None else off_today.NOTHING.split(".")[0] + "." if not self.parked else "", found is None)
        self.remind = found is None and not self.parked
        until = f" until {day}" if back is not None and back > self.today else ""
        self.commit_button.setText(f"Remind me {long_date(self.week, self.today)}" if self.remind else OK + until)  # type: ignore[attr-defined]
        self.other.setVisible(self.remind)
        self._room_for_buttons()

    def _room_for_buttons(self) -> None:
        """No narrower than its buttons with all their words, whatever the font and the scaling."""
        buttons = [b for b in (self.cancel_button, self.other, self.commit_button) if not b.isHidden()]  # type: ignore[attr-defined]
        for b in buttons:
            b.ensurePolished()
            b.setMinimumWidth(b.sizeHint().width())
        need = sum(b.minimumWidth() for b in buttons) + (len(buttons) - 1) * self.footer_row.spacing() + 2 * EDGE  # type: ignore[attr-defined]
        self.setMaximumWidth(max(WIDTH, need))
        self.setMinimumWidth(max(NARROW, need))

    def showEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self._room_for_buttons()  # their style's room is known by now
        super().showEvent(event)

    def snapshot(self) -> object:
        """Whether anything's been changed or typed."""
        if not hasattr(self, "again"):
            return False
        cells = [*self.add.days.cells.values(), *self.again.days.cells.values()]  # type: ignore[union-attr]
        return any(r.touched() for r in self.rows.values()) or bool(self.steps or self.step.text().strip()) or any(c.given for c in cells)

    # ---- OK ----
    def say(self, text: str) -> None:
        self.error.setText(text)
        self.error.setVisible(bool(text))

    def _problem(self) -> str:
        wrong = next((c for x in (*self.rows.values(), *self.steps) if (c := x.problem()) is not None), None)
        add, again = self.add.days.cell, self.again.days.cell  # type: ignore[union-attr]
        wrong = wrong or next((c for c in (add, again) if c.problem()), None)
        if wrong is not None:
            wrong.open_box()
            return wrong.problem()
        if add.given and add.value and not self.step.text().strip():
            self.step.setFocus()
            return NO_WORDS
        own = self._own().dates.get("reminder")
        if own and own <= self.today.isoformat():
            again.open_box()
            return off_today.AFTER_TODAY
        return ""

    def _settle(self) -> None:
        cell = self.open_cell()
        if cell is not None:
            cell.settle()

    def reject(self) -> None:
        self._settle()  # a line reached with the arrows is a change to ask about
        super().reject()

    def _accept(self) -> None:
        was = self.commit_button.text()  # type: ignore[attr-defined]
        self._settle()
        if self.commit_button.text() != was:  # type: ignore[attr-defined]
            return  # a day only just reached with the arrows changed what the button does: its new words first
        self._finish(self.remind)

    def _finish(self, remind: bool) -> None:
        self._settle()
        problem = self._problem()
        if not problem and self.do is not None:
            problem = self.do(*self.answer(remind))
        self.say(problem)
        if problem:
            self._fit()  # what it says takes no room from the tasks
        else:
            self.accept()


def run(browse: BrowseWindow, item: AgendaItem, how: str, tell: Tell | None = None) -> None:
    """The window for a project's Today ``item``, about to close as ``how`` ("Done" or "Removed"); then what it did, said with
    Undo for ten seconds, by ``tell`` too (the side panel's line, or the work window's)."""
    from docrepo.ui.work_window import WorkWindow  # it uses the browse window's modules, loaded by now

    ctx, now, m = browse.ctx, browse._now(), browse.model()
    v = off_today.view(m, item.subject, now, ctx.settings, current.stored(browse.conn))  # type: ignore[arg-type]
    done: list[Outcome] = []

    def stopped(why: str, edits: list[Edit]) -> str:
        """Why nothing was changed. Refused as something changed since the window was opened: the window read again, and what."""
        nonlocal v
        m, at = browse.model(), browse._now()
        if not off_today.asks(m, v.project.task) or not any(a.subject == v.project.task for a in m.today_items()) or at.date() != v.board.today:
            return why
        here = off_today.view(m, v.project.task, at, ctx.settings, current.stored(browse.conn))
        what = off_today.changes(m, v, here, edits)
        if not what:
            return why
        v = here
        dropped = dialog.reread(here)
        out = what if len(what) < 4 else [*what[:3], f"{len(what) - 3} more changes"]
        if dropped:
            out.append(f"Your change{'' if len(dropped) == 1 else 's'} to {', '.join(dropped)} {'was' if len(dropped) == 1 else 'were'} dropped")
        return ". ".join([*out, AGAIN_OK])

    def do(edits: list[Edit], steps: list[Step]) -> str:
        told: list[str] = []
        out = browse._do(lambda: off_today.apply(browse.conn, ctx.data_root, ctx.fs, ctx.settings, v, edits, steps, how, browse._now(), browse.model()),
                         browse.sel, say=lambda text, error=False: told.append(text) if error else browse.say(text))
        if not isinstance(out, Outcome):
            return stopped(told[-1] if told else "Nothing was changed.", edits)
        done.append(out)
        return ""

    front, days = QApplication.activeWindow(), browse._workdays()
    dialog = OffTodayDialog(browse, v, today_bulk.choices(v.board.today, days), off_today.in_a_week(v.board.today, days), do,
                            front if isinstance(front, WorkWindow) else None)
    try:
        browse.run_dialog(dialog)
    finally:
        dialog.deleteLater()
    if done:
        usage_count.step("today.done")
        said(browse, tell, done[0], lambda was: off_today.undo(browse.conn, ctx.data_root, ctx.fs, ctx.settings, was, browse._now(), browse.model()))  # type: ignore[arg-type]


__all__ = ["TIP", "TITLE", "OffTodayDialog", "RowLine", "StepLine", "run"]
