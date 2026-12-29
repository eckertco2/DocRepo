"""Another date…'s calendar, in the lists of Outlook's meetings (release 5.328; the design workspace's
``docs/mods/email-notes-2026-12-29-plan.md``, decisions 1614 and 1615): the app's own calendar (``widgets.month_calendar``, a date
field's) under the box, with the keyboard. The arrows move by day and week and Page Up and Page Down by month; Enter or a
click picks the day; Esc goes back to the list, and a click elsewhere closes it."""
from __future__ import annotations

from collections.abc import Callable
from datetime import date

from PySide6.QtCore import QDate, QPoint, Qt
from PySide6.QtWidgets import QFrame, QVBoxLayout, QWidget

from docrepo.ui.widgets import month_calendar


class DayPopover(QFrame):
    """The calendar in a frame of its own over ``window``. ``got`` gets the day picked, and ``left`` is called on Esc; it has
    closed by then. ``least``: the first day that can be picked (today, for an agenda), or None for any."""

    def __init__(self, window: QWidget, day: date, least: date | None, got: Callable[[date], None], left: Callable[[], None]) -> None:
        super().__init__(window, Qt.WindowType.Popup)
        self.setObjectName("dayPopover")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.got, self.left, self.done = got, left, False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.calendar = month_calendar()
        self.calendar.setDateEditEnabled(False)  # digits don't open Qt's own small date box
        self.calendar.setAccessibleName("Another date")
        if least is not None:
            self.calendar.setMinimumDate(QDate(least.year, least.month, least.day))
        self.calendar.setSelectedDate(QDate(day.year, day.month, day.day))
        self.calendar.clicked.connect(self._picked)
        self.calendar.activated.connect(self._picked)  # Enter
        lay.addWidget(self.calendar)

    def open_at(self, at: QPoint) -> None:
        """Show it at ``at`` on the screen, kept whole on it."""
        self.adjustSize()
        area = self.parentWidget().screen().availableGeometry()
        self.move(max(area.left(), min(at.x(), area.right() - self.width())), max(area.top(), min(at.y(), area.bottom() - self.height())))
        self.show()
        self.calendar.setFocus(Qt.FocusReason.PopupFocusReason)

    def _picked(self, day: QDate) -> None:
        if self.done:  # a double-click sends both signals
            return
        self.done = True
        self.close()
        self.got(date(day.year(), day.month(), day.day()))

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if event.key() == Qt.Key.Key_Escape:
            self.done = True
            self.close()
            self.left()
            return
        super().keyPressEvent(event)
