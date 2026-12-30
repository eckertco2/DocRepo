"""New dates… (release 5.335, the design workspace's ``docs/mods/work-and-places-plan.md``, decisions 1645 to 1647 and
1652): the window that gives the dates on Today that are today or past a new one, all in one go, and Today's line about the
first day's overdue tasks. ``docrepo.new_dates`` makes the change; this module asks.

One line a date, the latest first: what it's on, its date now, **Tomorrow**, **Monday** and **In a week**, and a box for a
date typed in words (``due_edit.DueEdit``, as a tile's Due). Picking one of the three again takes it off, and typing a date
does too. A line left alone keeps its date and its place on Today. Nothing changes until OK (Ctrl+Enter): one save, said
with Undo for ten seconds. Enter in a box goes to the next line's.

``run`` is called from the Today view's **Today** heading (its right-click menu), the Today side panel's top-line menu, the
line about the first day's overdue tasks in both, and the command palette.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QWidget

from docrepo import new_dates
from docrepo.dates import long_date
from docrepo.edits import DUE_FIRST, Outcome
from docrepo.new_dates import NAME, Line, NewDate
from docrepo.ui import tokens
from docrepo.ui.dialogs import _Form
from docrepo.ui.due_edit import DueEdit
from docrepo.ui.icons import icon, icon_size
from docrepo.ui.widgets import fit_dialog
from docrepo.views import late_words

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow

TIP = "Every date on Today that's today or past, each given a new one in one go"
NOTHING = "Nothing on Today is due today or overdue."
PICK_ONE = "Pick a new date for at least one line, or Cancel."
CANT_READ = "A date can't be read. Type one such as fri, 15 dec or next week, or leave the box blank."
HIDE_TIP = "Don't show this line again"
Tell = Callable[[str, "Callable[[], None] | None"], None]


class _Words(QLabel):
    """A line cut off to fit, with all of it in its tooltip."""

    def __init__(self, text: str, name: str = "") -> None:
        super().__init__(text, objectName=name)
        self.full = text
        self.setToolTip(text)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        self.setText(QFontMetrics(self.font()).elidedText(self.full, Qt.TextElideMode.ElideRight, max(0, self.width())))


class _Row(QObject):
    """One date's widgets: ``picks``, a button for each quick choice, and ``box``, the date typed."""

    def __init__(self, dialog: NewDatesDialog, grid: QGridLayout, at: int, line: Line, today: date, choices: Sequence[tuple[str, date]]) -> None:
        super().__init__(dialog)
        self.dialog, self.line = dialog, line
        late = (today - line.day).days
        name = QWidget()
        lay = QHBoxLayout(name)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        title = _Words(line.title)
        lay.addWidget(title, 1)
        if line.key_date is not None:  # which of the task's dates it is; the task's own is the plain line
            what = _Words("Key date" if line.what == "Key date" else f"Key date: {line.what}", "newDatesWhat")
            what.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)  # its words before the title's end
            what.setMinimumWidth(60)
            what.setMaximumWidth(200)
            lay.addWidget(what)
        grid.addWidget(name, at, 0)
        self.now = QLabel(f"{long_date(line.day, today)} · {late_words(late, line.starts)}",
                          objectName="newDatesLate" if late and not line.starts else "newDatesWhat")
        self.now.setToolTip("Its Deadline, which stays as it is: the new date becomes its Due" if line.what == "Deadline"
                            else "The key date moves, not the task's Due" if line.key_date is not None else "Its Due")
        grid.addWidget(self.now, at, 1)
        said = f"{line.title}, {line.what}" if line.key_date is not None else line.title
        self.picks: list[tuple[QPushButton, date]] = []
        for i, (label, day) in enumerate(choices):
            b = QPushButton(label, objectName="newDatesPick")
            b.setCheckable(True)
            b.setAutoDefault(False)
            b.setToolTip(long_date(day, today))
            b.setAccessibleName(f"{label}: {said}")
            b.clicked.connect(lambda on, b=b: self._picked(b, on))
            grid.addWidget(b, at, 2 + i)
            self.picks.append((b, day))
        self.box = DueEdit(today)
        self.box.setPlaceholderText("or a date")
        self.box.setAccessibleName(f"A date in words: {said}")
        self.box.setFixedWidth(210)
        self.box.textEdited.connect(self._typed)
        self.box.installEventFilter(self)
        grid.addWidget(self.box, at, 2 + len(choices))

    def _picked(self, button: QPushButton, on: bool) -> None:
        for b, _ in self.picks:
            if b is not button:
                b.setChecked(False)
        if on:
            self.box.clear()
        self.dialog.changed_one()

    def _typed(self, text: str) -> None:
        if text.strip():
            for b, _ in self.picks:
                b.setChecked(False)
        self.dialog.changed_one()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt's name
        """Enter in the box goes to the next line's, not to OK, which Ctrl+Enter is."""
        if (event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and not event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            self.dialog.next_box(self)
            return True
        return False

    def day(self) -> date | None:
        """The new date, or None for a line left alone."""
        picked = next((d for b, d in self.picks if b.isChecked()), None)
        return picked if picked is not None else date.fromisoformat(self.box.value()) if self.box.value() else None


class NewDatesDialog(_Form):
    """``rows``, one for each date; ``answer()``, the new dates picked."""

    def __init__(self, parent: QWidget | None, lines: Sequence[Line], today: date, choices: Sequence[tuple[str, date]]) -> None:
        super().__init__(parent, NAME.rstrip("…"))
        self.today = today
        self.commit_button.setText("OK")  # type: ignore[attr-defined]
        n = len(lines)
        note = QLabel(f"{n} date{'' if n == 1 else 's'} on Today {'is' if n == 1 else 'are'} today or past. A line you leave alone stays as it "
                      "is, and nothing changes until OK.", objectName="hint")
        note.setWordWrap(True)
        self.layout_.insertWidget(0, note)
        body = QWidget(objectName="newDatesBody")
        grid = QGridLayout(body)
        grid.setContentsMargins(0, 0, 8, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(0, 1)
        grid.setColumnMinimumWidth(0, 300)
        self.rows = [_Row(self, grid, i, line, today, choices) for i, line in enumerate(lines)]
        grid.setRowStretch(len(lines), 1)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(body)
        self.layout_.insertWidget(1, self.scroll, 1)
        self.check = self._problem
        self.mark_clean()
        fit_dialog(self, body, max(1000, body.sizeHint().width() + 72), chrome=170)  # 72: the margins and the scroll bar
        if self.rows:
            self.rows[0].picks[0][0].setFocus()

    def changed_one(self) -> None:
        """A date picked or typed: what was wrong isn't said any more."""
        self.error.hide()

    def next_box(self, row: _Row) -> None:
        i = self.rows.index(row) + 1
        (self.rows[i].box if i < len(self.rows) else self.commit_button).setFocus()  # type: ignore[attr-defined]
        if i < len(self.rows):
            self.scroll.ensureWidgetVisible(self.rows[i].box)

    def _problem(self) -> str | None:
        bad = next((r for r in self.rows if not r.box.said()[0]), None)
        days = [r.day() for r in self.rows]
        early = next((r for r, d in zip(self.rows, days, strict=True) if d is not None and d < self.today), None)
        if bad is not None or early is not None:
            row = bad or early
            row.box.setFocus()
            self.scroll.ensureWidgetVisible(row.box)
            return CANT_READ if bad is not None else new_dates.BEFORE_TODAY
        return None if any(days) else PICK_ONE

    def answer(self) -> list[NewDate]:
        return [NewDate(r.line.task, r.line.key_date, r.line.day, d) for r in self.rows if (d := r.day()) is not None]


def run(browse: BrowseWindow, tell: Tell | None = None) -> None:
    """The window, then the change, said with Undo for ten seconds; ``tell`` says it in the Today side panel too."""
    def say(text: str, undo: Callable[[], None] | None = None) -> None:
        if tell is not None:
            tell(text, undo)
        if undo is not None:
            browse.say_undo(text, undo)
        else:
            browse.say(text)

    def failed(text: str, error: bool = False) -> None:
        browse.say(text, error=error)
        if tell is not None and error:
            tell(text, None)

    ctx, today = browse.ctx, browse.today()
    lines = new_dates.lines(browse.model(), today)
    if not lines:
        say(NOTHING)
        return
    dialog = NewDatesDialog(browse, lines, today, new_dates.choices(today, browse._workdays()))
    try:
        if not browse.run_dialog(dialog):
            return
        answer = dialog.answer()
    finally:
        dialog.deleteLater()
    out = browse._do(lambda: new_dates.change(browse.conn, ctx.data_root, ctx.fs, ctx.settings, answer, browse._now(), browse.model(),
                                               listed=[x.task for x in lines if x.key_date is None]),
                     browse.sel, say=failed)
    if not isinstance(out, Outcome):
        return
    line = out.message + (" Problems: " + " ".join(out.problems) if out.problems else "")
    was = out.undo
    if not isinstance(was, new_dates.Undo):
        say(line)
        return
    undone: list[bool] = []

    def undo() -> None:
        if undone:
            return
        undone.append(True)
        back = browse._do(lambda: new_dates.undo(browse.conn, ctx.data_root, ctx.fs, ctx.settings, was, browse._now(), browse.model()),
                          browse.sel, say=failed)
        if isinstance(back, Outcome) and tell is not None:
            tell(back.message, None)

    say(line, undo)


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
    words = new_dates.first_words(browse.conn, browse.model(), browse.today())
    return FirstLine(words, open_it, hide) if words else None


def add_first_line(browse: BrowseWindow) -> None:
    """The line at the Today view's top, under its title. Not a row of the list: its rows all have one height, so a line
    wrapped in a narrow pane would make every row as tall."""
    line = first_line(browse, lambda: run(browse), browse.hide_first_due)
    if line is not None:
        browse.head.chip_rows.addWidget(line)  # emptied at each render, as the view's other controls are
        browse.head.chip_rows.addSpacing(8)
