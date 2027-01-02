"""The Today row while Log progress waits on a meeting (release 5.345, the design workspace's ``docs/mods/log-invite-plan.md``,
decisions 1770 to 1772), in place of ``ui.back_row``'s: **On the day**, picked at first, then T-1, T-2, T-3 and T-7, each with
its date, and **Other…**, a number of days before it; **Stays** too with the item on Today. A meeting today has no day to
pick, so a line says what happens instead. The days are ``meeting_log``'s; this module draws the chips and reads the pick."""
from __future__ import annotations

from collections.abc import Collection
from datetime import date

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from docrepo import meeting_log
from docrepo.dates import long_date
from docrepo.meeting_log import THE_DAY, Meeting
from docrepo.ui.back_row import OTHER, STAYS
from docrepo.ui.widgets import FlowLayout

OTHER_HINT = "Days before it, 1 to 365"
NOT_DAYS = "Type a whole number of days before the meeting in Other…, 1 to 365, that comes after today."
TODAY_STAYS, TODAY_PUT = "The meeting is today: it stays on Today.", "The meeting is today: it goes on Today."


class MeetingRow(QWidget):
    """The chips and Other…'s box. ``changed`` is sent on every pick and every key typed in Other…."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setStyleSheet("QPushButton#today { padding: 3px 7px; min-width: 0px; }")  # as ``BackRow``'s
        self.key = THE_DAY
        self.meeting = Meeting()
        self.now = date.min
        self.workdays: Collection[int] = ()
        self.on_today = False
        self.choices: list[meeting_log.Choice] = []
        self._drawn: tuple = ()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.holder = QWidget()
        self.flow = FlowLayout(self.holder, spacing=4)
        lay.addWidget(self.holder)
        self.group = QButtonGroup(self)
        self.buttons: dict[str, QPushButton] = {}
        self.other_row = QWidget()
        row = QHBoxLayout(self.other_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.other = QLineEdit(objectName="progressOther")
        self.other.setPlaceholderText(OTHER_HINT)
        self.other.setAccessibleName("Days before the meeting")
        self.other.setMaximumWidth(200)
        self.other.textEdited.connect(self._typed)
        self.other_day = QLabel(objectName="hint")
        row.addWidget(self.other)
        row.addWidget(self.other_day, 1)
        lay.addWidget(self.other_row)
        self.line = QLabel(objectName="hint")
        lay.addWidget(self.line)

    # ---- what's shown ----
    def show_for(self, meeting: Meeting, on_today: bool, today: date, workdays: Collection[int]) -> None:
        """The days there are for this meeting; a pick that's no longer one of them goes to the meeting's day."""
        self.meeting, self.on_today, self.now, self.workdays = meeting, on_today, today, workdays
        self.choices = meeting_log.choices(meeting, today, workdays)
        kept = {c.key for c in self.choices} | ({OTHER} if self.choices else set()) | ({STAYS} if on_today else set())
        if self.key not in kept:
            self.key = THE_DAY
        drawn = (tuple(self.choices), on_today)
        if drawn != self._drawn:
            self._drawn = drawn
            self._draw()
        for key, b in self.buttons.items():
            b.blockSignals(True)
            b.setChecked(key == self.key)
            b.blockSignals(False)
        self.holder.setVisible(bool(self.choices))
        self.other_row.setVisible(bool(self.choices) and self.key == OTHER)
        self.line.setVisible(not self.choices)
        self.line.setText(TODAY_STAYS if on_today else TODAY_PUT)
        self._say_other()

    def _draw(self) -> None:
        while (item := self.flow.takeAt(0)) is not None:
            if (w := item.widget()) is not None:
                self.group.removeButton(w)  # type: ignore[arg-type]
                w.hide()
                w.deleteLater()
        self.buttons = {}
        if not self.choices:
            return
        first = [(STAYS, "Stays", "It stays on Today; the meeting's day still brings it back")] if self.on_today else []
        off = "Off Today now, and back on it that day" if self.on_today else "On Today that day"
        for key, label, tip in (*first, *((c.key, c.label, off) for c in self.choices), (OTHER, "Other…", "A number of days before the meeting")):
            b = QPushButton(label, objectName="today")
            b.setCheckable(True)
            b.setToolTip(tip)
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            b.toggled.connect(lambda on, k=key: self._toggled(k, on))
            self.group.addButton(b)
            self.flow.addWidget(b)
            self.buttons[key] = b

    def _toggled(self, key: str, on: bool) -> None:
        if not on:
            return
        self.key = key
        self.other_row.setVisible(key == OTHER)
        if key == OTHER:
            self.other.setFocus()
        self.changed.emit()

    def _typed(self) -> None:
        self._say_other()
        self.changed.emit()

    def _say_other(self) -> None:
        day = self._other()
        self.other_day.setText(f"T-{meeting_log.read_days(self.other.text())}, {long_date(day, self.now)}" if day else "")

    def pick(self, key: str, other: str = "") -> None:
        """Pick a chip without sending ``changed``; ``other`` is Other…'s words."""
        self.key = key
        self.other.setText(other if key == OTHER else "")
        if self.meeting.start is not None:
            self.show_for(self.meeting, self.on_today, self.now, self.workdays)

    # ---- what it means ----
    def _other(self) -> date | None:
        n = meeting_log.read_days(self.other.text())
        day = self.meeting.day
        return meeting_log.t_day(day, n, self.now, self.workdays) if n is not None and day is not None else None

    def remind(self) -> date | None:
        """The day before the meeting picked for its reminder (``waits.remind``); None for the meeting's own day and for Stays."""
        if not self.choices:
            return None
        if self.key == OTHER:
            return self._other()
        return next((c.day for c in self.choices if c.key == self.key and c.key != THE_DAY), None)

    def back(self) -> date | None:
        """The day it comes back on Today, off it now; None when it stays, or the meeting is today."""
        if not self.choices or self.key == STAYS:
            return None
        return self.remind() or (self.meeting.day if self.key == THE_DAY else None)

    def problem(self) -> str:
        """Other…'s words that aren't a day, or ""."""
        return NOT_DAYS if self.choices and self.key == OTHER and self._other() is None else ""

    def words(self) -> str:
        """What the pick does, in a line."""
        if not self.choices:
            return self.line.text()
        if self.key == STAYS:
            return "It stays on Today, and the meeting's day still brings it back."
        day = self.back()
        if day is None:
            return NOT_DAYS
        when = long_date(day, self.now)
        then = "" if day == self.meeting.day else ", then on the meeting's day"
        return f"Off Today now, back {when}{then}." if self.on_today else f"On Today {when}{then}."
