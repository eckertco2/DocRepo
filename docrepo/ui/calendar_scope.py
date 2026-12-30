"""Outlook's events in the capture window's agenda box (release 5.231; the design workspace's
``docs/mods/calendar-agendas-plan.md``, decisions 980, 981, 982, 997, 998 and 1001). ``docrepo.meetings`` works out the rows,
the narrowing and the meeting an event makes; ``ChipPicker``'s scope (``docrepo.ui.widgets.Scope``) switches the box to it;
this draws the list and takes the picks.

- **The scope** (997): the calendar button at the agenda box's right end, or "cal " or "calendar " typed at its start,
  switches the box to Outlook's events: an Outlook tag before the typing, "Search events" as its placeholder, the box
  widened to 240 px while it's on. The box's usual list never has events (981).
- **The list** (998): 5.272's list (``docrepo.ui.meeting_pick.DayList``) under the box, 360 to 480 px wide and up to 12
  rows. Today and the next 6 days by day under heads that can't be picked, today's ended events left out and private ones
  never listed; each event's start, its subject and what it's linked to, with how many items wait there. Typing narrows it
  (``meetings.narrow_events``: the subject's words, a day word, "next week"), a series showing once at its next occurrence.
  Up and Down; Ctrl+Down and Ctrl+Up by day; Enter or a click picks.
- **The read** (980, as 1336 and 1340 settle it): ``ctx.upcoming``, 5.272's week's read, when the list opens and its last try
  is 5 minutes old. With Settings' Today's meetings off nothing is read, and the list says so.
- **Another date** (release 5.328, decision 1615): the list's foot, Another date…, and a date typed whole, "Events on Thu 14
  Jan", as the meeting's name list has them, from today on: that day alone is read (``ctx.days``) and listed, with Back to
  this week, until the scope is switched off. A pick there links, names and asks as the week's do, by its own day.
- **A pick** (1001): a linked event's chip is its task or person; one not linked is a meeting task made at Save
  (``save._event_meeting``): a one-off named by its day; one that repeats asks first (``EventAsk``): Link… (written at once,
  as the Today view's Link… writes it) or a new regular meeting. Picking switches the scope off.
- **``**agenda, cal …``** (981, ``text_rows``): the content text's ``**agenda,`` list takes the same scope, the linked events
  only being picked, each as its task or person.

A part of the capture window, as ``docrepo.ui.meeting_pick`` is: its hooks there are one line each.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QPoint, Qt
from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from docrepo import items, meetings
from docrepo.db import RECURRENCES
from docrepo.ui.meeting_pick import DayList, acts_for
from docrepo.ui.task_list import Row, Words
from docrepo.ui.widgets import Chip, ChipPicker, Scope

if TYPE_CHECKING:
    from docrepo.ui.capture_window import CaptureWindow
    from docrepo.ui.today_meetings import MeetingPicker

log = logging.getLogger(__name__)

#: The tag says Outlook, so the placeholder beside it needn't: "Search Outlook events" didn't fit beside it in the top line.
TAG, PLACEHOLDER = "Outlook", "Search events"
#: The box's width while it searches Outlook, so its tag and placeholder show whole with the top line's other controls in
#: view at the window's usual 940 px (the item box keeps its least width); and the list's most width, so an event's linked
#: words show too.
SCOPED_WIDTH, LIST_MOST = 240, 480
TIP = "Search Outlook events (or type cal and a space)"
#: The list's line with Settings' Today's meetings off (decision 494: then nothing is read).
OFF = "DocRepo doesn't read Outlook's calendar: Show today's meetings from Outlook is off in Settings"
NO_MATCH = "No events match"
PAST = f"{NO_MATCH}: only today and the next {meetings.WEEK_DAYS - 1} days are read from Outlook"
#: The `**agenda,` list's grey part for an event not linked: it's picked in the agenda box, where its meeting is made.
NOT_LINKED_TEXT = "Not linked: pick it in the agenda box"


def event_line(cal: meetings.UpcomingCalendar, shown: int, today: date) -> str:
    """The list's own line (998): why there's nothing to pick, or how old the list is when the last read failed; "" when
    all's well and there's something to show. ``shown``: how many events it lists, before typing."""
    if cal.kind:
        why = meetings.PROBLEM_WORDS[cal.kind]
        return f"{why} now; these are the events read at {cal.read_at:%H:%M}" if cal.read_at else f"{why}, so there are no events to pick"
    return "" if shown else f"No events in Outlook {cal.where(today)}"


def event_tip(r: meetings.PickRow) -> str:
    """A row's tooltip's last line: what it's linked to, or what picking it does."""
    if r.target:
        return f"Linked to {r.linked}"
    a = r.appointment
    if a is not None and a.recurring:
        return "Not linked: it repeats, so you're asked where its agenda goes"
    return "Not linked: a meeting task is made for it when you save"


class CalendarScope(QObject):
    """The agenda box's calendar scope: its ``Scope`` for the box, its list (``DayList``) and its picks. It's the scope's
    list (``widgets.ScopeList``)."""

    def __init__(self, window: CaptureWindow, picker: ChipPicker) -> None:
        super().__init__(window)
        self.window, self.picker = window, picker
        self.list = DayList(window, picker.box, self._picked, event_tip, self.go)
        self.list.most = LIST_MOST
        self.list.on_left = self._back
        self.scope = Scope(meetings.CALENDAR_WORDS, TAG, PLACEHOLDER, "calendar", TIP, self)
        picker.add_scope(self.scope)
        #: The events read when the list opened, before typing narrows them; and what the read gave.
        self.rows: list[meetings.PickRow] = []
        self.appointments: list[meetings.Appointment] = []
        self.now = window.ctx.now()
        #: The day picked with Another date… (release 5.328), or None for this week's list; and whose rows they are.
        self.day: date | None = None
        self.cal: meetings.UpcomingCalendar = window.ctx.upcoming
        self.off = False  # Settings' Today's meetings off: nothing read
        self.ask: EventAsk | None = None

    # ---- the scope's list ----
    def isVisible(self) -> bool:  # noqa: N802 - as a widget's
        return self.list.isVisible()

    def hide(self) -> None:
        self.list.hide()

    def switched_off(self) -> None:
        """The scope switched off (the tag's ×, the button, Backspace or Esc in the empty box, a pick): the list hidden and
        the question put away; the next time it's on, it's on this week."""
        self.list.hide()
        self.day = None
        self.cancel_ask()

    def cancel_ask(self) -> None:
        """The question about a recurring event put away, with its Link… list, so it never comes back over the next capture:
        on Esc in it, a pick, the scope switched off, and the capture saved, cleared, closed or turned into meeting notes."""
        ask, self.ask = self.ask, None
        if ask is None:
            return
        if ask.picker is not None:
            ask.picker.hide()
        ask.hide()
        ask.deleteLater()

    def key(self, key: int, mods) -> bool:
        return self.list.key(key, mods)

    def read(self) -> None:
        """The week's events, when the list opens (980): ``ctx.upcoming``, read again when its last try is 5 minutes old; or the
        day's picked with Another date… (``ctx.days``, release 5.328)."""
        ctx = self.window.ctx
        self.now = ctx.now()
        self.off = not ctx.settings.today_meetings
        if self.off:
            self.rows, self.appointments = [], []
            return
        if self.day is not None and self.day < self.now.date():  # left open past midnight
            self.day = None
        self.cal = ctx.upcoming.get(self.now) if self.day is None else ctx.days.get(self.day, self.now)
        self.appointments = list(self.cal.appointments)
        self.rows = meetings.event_rows(self.appointments, ctx.model(), meetings.links(ctx.conn), self.now,
                                        *(() if self.day is None else (1, self.day)))

    def go(self, day: date | None) -> None:
        """Another date…'s day, or a typed one, read alone and listed (release 5.328, decision 1615), or this week again
        (None). What was typed to search goes."""
        edit = self.picker.edit
        self.day = day
        self.list.hide()  # so the list reads as it opens
        edit.clear()
        if not edit.hasFocus():
            edit.setFocus(Qt.FocusReason.OtherFocusReason)  # which shows the list
        if not self.list.isVisible():
            self.show_for("")

    def _back(self) -> None:
        """Esc in the calendar: the list as it was, and the box."""
        self.picker.edit.setFocus(Qt.FocusReason.OtherFocusReason)
        if not self.list.isVisible():
            self.show_for(self.picker.edit.text())

    def show_for(self, text: str) -> None:
        """The list for what's typed in the box: read when it opens, then narrowed as it's typed."""
        if not self.list.isVisible():
            self.read()
        today = self.now.date()
        shown = meetings.narrow_events(self.rows, text, today)
        acts = [] if self.off else acts_for("Events", meetings.typed_day(text, today), self.day, today)
        lines = [OFF] if self.off else [x for x in (event_line(self.cal, sum(1 for r in self.rows if r.appointment), today),) if x]
        if self.rows and not any(r.appointment for r in shown) and acts[0].day is None:
            lines.append(PAST if meetings.reaches_past(text) and self.day is None else NO_MATCH)
        chosen = next((i for i, r in enumerate(shown) if r.appointment is not None), -1)
        self.list.start_day, self.list.least_day = self.day or today, today
        self.list.show(shown, lines, chosen, today, acts)

    # ---- a pick (1001) ----
    def _picked(self, r: meetings.PickRow) -> None:
        a = r.appointment
        if a is None:
            return
        if r.target:
            self.finish(Chip(r.target, self.window.ctx.model().target_name(r.target)))
        elif a.recurring:
            self.ask_where(a)
        else:
            new = meetings.new_meeting(a)
            self.finish(Chip(new.value, new.title, new=True))

    def put_on(self, r: meetings.PickRow) -> bool:
        """What a pick in the list does, asked from outside it (release 5.232: Coming up's Add to agenda…): the event's
        chip, or for a recurring one not linked the question. True when it asks, so the caller leaves the keyboard there.
        The week is read first (kept 5 minutes, so it's the one the caller showed), for the question's repeat."""
        self.day = None
        self.read()
        self._picked(r)
        return bool(r.appointment is not None and not r.target and r.appointment.recurring)

    def finish(self, chip: Chip) -> None:
        """The chip in the box, the scope switched off and any question put away, the box keeping the keyboard for the next."""
        self.cancel_ask()
        p = self.picker
        p.edit.clear()
        p.set_scope(None)
        p.add(chip)
        p.edit.setFocus(Qt.FocusReason.OtherFocusReason)

    def ask_where(self, a: meetings.Appointment) -> EventAsk:
        """A recurring event not linked: the small box over the list, "… repeats. Put it on:"."""
        self.cancel_ask()
        self.ask = EventAsk(self, a)
        self.ask.open_at(self.picker.box.mapTo(self.window, QPoint(0, self.picker.box.height() + 4)))
        return self.ask

    def link(self, a: meetings.Appointment, target: str) -> None:
        """Link… from the box: the event's subject linked to the task or person at once, as the Today view's Link… writes it
        (decision 491), then its chip."""
        ctx = self.window.ctx
        try:
            meetings.set_link(ctx.conn, a.subject, target, ctx.now())
        except meetings.LinkError as e:
            self.window._fail(str(e), self.picker.edit)
            return
        log.info("meeting link made from the agenda box")
        ctx.today_changed()
        self.finish(Chip(target, ctx.model().target_name(target)))

    def regular(self, ask: EventAsk, recurrence: str) -> None:
        """A new regular meeting: its chip, made at Save with that recurrence and the day it next meets, from the events
        listed when the question opened: a day picked with Another date… starts it on that day."""
        new = meetings.new_meeting(ask.appointment, ask.appointments, ask.now, recurrence)
        self.finish(Chip(new.value, new.title, new=True))

    # ---- the content text's **agenda, list (981) ----
    def text_rows(self, typed: str) -> list[Row]:
        """``**agenda, cal …``: the events for what's typed after "cal ", by day. A linked event is picked as its task or
        person (``items.Option``: the target's name goes in, its ID kept); one not linked is grey, to pick in the agenda
        box, where its meeting is made. Always this week's, in rows of its own, so the box's list, the day picked in it and its
        question stay as they are (release 5.328)."""
        ctx = self.window.ctx
        if not ctx.settings.today_meetings:
            return [Words(OFF, heading=False)]
        now, m = ctx.now(), ctx.model()
        today, cal = now.date(), ctx.upcoming.get(now)
        rows = meetings.event_rows(cal.appointments, m, meetings.links(ctx.conn), now)
        shown = meetings.narrow_events(rows, typed, today)
        line = event_line(cal, sum(1 for r in rows if r.appointment), today)
        out: list[Row] = [Words(line, heading=False)] if line else []
        if rows and not any(r.appointment for r in shown):
            out.append(Words(PAST if meetings.reaches_past(typed) else NO_MATCH, heading=False))
        for r in shown:
            a = r.appointment
            if a is None:
                out.append(Words(r.head))
            elif r.target:
                out.append(items.Option(m.target_name(r.target), a.title, f"{r.time} · {r.linked}", r.target))
            else:
                out.append(Words(f"{r.time}  {a.title} · {NOT_LINKED_TEXT}", heading=False))
        return out


class EventAsk(QFrame):
    """A recurring event not linked yet (decision 1001): "Spring outage review repeats. Put it on:" with **Link…** (the
    meeting and people picker, the link written at once) and **A new regular meeting** (its Recurrence preset from the gap
    between the occurrences read in the week, whichever day this one's on: ``meetings.repeat_guess``). Esc cancels the pick,
    the box keeping the keyboard. It keeps the events and the time it was asked from, whatever is listed after (release
    5.328)."""

    def __init__(self, scope: CalendarScope, a: meetings.Appointment) -> None:
        super().__init__(scope.window)
        self.scope, self.appointment = scope, a
        self.appointments, self.now = list(scope.appointments), scope.now
        self.setObjectName("eventAsk")
        self.setFrameShape(QFrame.Shape.NoFrame)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)
        self.label = QLabel(f"{a.title} repeats. Put it on:")
        self.label.setWordWrap(True)
        lay.addWidget(self.label)
        self.link_button = QPushButton("Link…")
        self.link_button.setToolTip("Link it to a meeting task or a person, each time it's on your calendar")
        self.link_button.clicked.connect(self._link)
        top = QHBoxLayout()
        top.addWidget(self.link_button)
        top.addStretch(1)
        lay.addLayout(top)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.new_button = QPushButton("A new regular meeting")
        self.new_button.setToolTip("A meeting task made when you save, with this Recurrence, its subject linked to it")
        self.new_button.clicked.connect(self._regular)
        self.recurrence = QComboBox()
        self.recurrence.addItems(list(RECURRENCES))
        self.recurrence.setCurrentText(meetings.repeat_guess(scope.window.ctx.upcoming.appointments, a))
        self.recurrence.setAccessibleName("Recurrence")
        row.addWidget(self.new_button)
        row.addWidget(self.recurrence)
        row.addStretch(1)
        lay.addLayout(row)
        self.picker: MeetingPicker | None = None

    def open_at(self, at: QPoint) -> None:
        w = self.scope.window
        self.setFixedWidth(max(360, self.scope.picker.box.width()))
        self.adjustSize()
        self.move(max(4, min(at.x(), w.width() - self.width() - 4)), at.y())
        self.show()
        self.raise_()
        self.link_button.setFocus(Qt.FocusReason.OtherFocusReason)

    def cancel(self) -> None:
        scope = self.scope
        if scope.ask is self:
            scope.cancel_ask()
        else:
            self.hide()
        scope.picker.edit.setFocus(Qt.FocusReason.OtherFocusReason)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Esc cancels, here and not as the window's Esc
        if event.key() == Qt.Key.Key_Escape:
            self.cancel()
            return
        super().keyPressEvent(event)

    def _link(self) -> None:
        from docrepo.ui.today_meetings import MeetingPicker

        w, a = self.scope.window, self.appointment
        m = w.ctx.model()
        self.picker = MeetingPicker(w, w.ctx.model, a.subject, meetings.suggest(m, a.subject, a.recurring), w.ctx.settings.me)
        self.picker.picked.connect(self._linked)
        self.picker.popup(self.link_button.mapToGlobal(QPoint(0, self.link_button.height())))

    def _linked(self, target: str | None) -> None:
        if not target:
            return
        self.hide()
        self.scope.link(self.appointment, target)

    def _regular(self) -> None:
        self.hide()
        self.scope.regular(self, self.recurrence.currentText())


def label(window: CaptureWindow, value: str) -> str:
    """An agenda chip's name, for a value from anywhere (a draft, a command's agenda): a new meeting's title, else the
    task's or person's name."""
    return meetings.target_label(window.ctx.model(), value)


def chip(window: CaptureWindow, value: str) -> Chip:
    """An agenda chip for a value: a new meeting's marked new."""
    return Chip(value, label(window, value), new=meetings.new_meeting_of(value) is not None)
