"""Coming up, in the Agendas view (release 5.232; the design workspace's ``docs/mods/calendar-agendas-plan.md``, decision 999):
"Agenda for"'s entry after Today, listed while Settings' Today's meetings from Outlook is on.

- **The list:** your Outlook events of today and the next 6 days, from the week's read release 5.272 made
  (``ctx.upcoming``, kept 5 minutes; F5 reads it again), by day under heads, as the agenda box's list has them
  (``meetings.event_rows``: today's ended ones and private ones left out). Each event is a row: its subject, what it's
  linked to and how many items wait there, and its time. Under a linked event, its target's open agenda items, each a row
  as the Agendas view has them, with Discussed and Remove; a later event linked to the same target says where they are,
  "Same agenda as Thu 8 Oct" (``views.coming_up``).
- **An event's commands:** Add to agenda… (the capture window, its agenda box holding the event as a pick there would:
  ``CalendarScope.put_on``); Discussion or meeting on today's, as its row on Today has it (``today_meetings.open_notes``);
  Link… and Make a meeting task on one not linked, as Today's rows. The row's strip holds two, the rest on its right-click
  menu.
- A click on a linked event shows its target's page, a meeting task's or a person's. Ctrl+Down and Ctrl+Up go from day to
  day (``DayKeys``). Copy as Markdown copies the week's events with their items; Find narrows it as in any view.
- With Outlook closed, or a read that failed, the list says so, as Today's meetings do.

A function of the browse window, its tree and the model, as the views' modules since release 5.95 are.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QTreeWidgetItem

from docrepo import meetings
from docrepo.detail import esc
from docrepo.model import is_person
from docrepo.ui import today_meetings
from docrepo.ui.empty_state import LEFT, Empty, say
from docrepo.ui.lists.common import _cols, _row_word, _shape
from docrepo.ui.tree_view import Line, group_ground, with_actions
from docrepo.views import COMING, ComingEvent, coming_markdown, coming_up

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow

#: Its name in "Agenda for".
NAME = "Coming up"
HEAD_NOTE = ("Your Outlook events of today and the next 6 days, each with the agenda it's linked to. Add to agenda puts "
             "something on an event's agenda; a click on a linked event shows its page.")
Command = tuple[str, Callable[[], None], str]


def read(browse: BrowseWindow) -> tuple[list[meetings.PickRow], meetings.TodayCalendar]:
    """The week's events as the agenda box lists them, reading Outlook again when it's due (the week's read is kept 5
    minutes, decision 1340)."""
    ctx = browse.ctx
    cal, now = ctx.upcoming, ctx.now()
    cal.get(now)
    return meetings.event_rows(cal.appointments, ctx.model(), meetings.links(ctx.conn), now), cal


def quiet_words(cal: meetings.TodayCalendar, shown: int) -> str:
    """Why there's nothing to show, or how old the list is when the last read failed; "" when all's well and there's
    something to show."""
    if cal.kind:
        why = meetings.PROBLEM_WORDS[cal.kind]
        if cal.read_at:
            return f"{why} now; this is the list read at {cal.read_at:%H:%M}."
        return f"{why}, so there are no events to show." + (" They show once it's open." if cal.kind == "closed" else "")
    return "" if shown else f"No events in Outlook today or the next {meetings.WEEK_DAYS - 1} days."


def view(browse: BrowseWindow) -> None:
    """Draw Coming up in the browse window's list."""
    m, tree = browse.model(), browse.tree
    browse._set_head("Agendas", HEAD_NOTE)
    browse._agenda_pick(COMING)
    rows, cal = read(browse)
    groups = coming_up(m, rows, browse.today())
    browse._button("Copy as Markdown", lambda: copy(browse, groups),
                   tip="Copy the week's events and their items, as Markdown: all of them, as the Agendas view's copy does, whatever Find shows")
    tree.set_columns(*_cols(*with_actions(["Item", "State", "When"], [0, 96, 70], 130)))
    browse.coming_heads = []
    quiet = quiet_words(cal, sum(len(events) for _head, events in groups))
    if quiet and groups:  # a failed read with an older list: said above it
        tree.add_row(None, None, [f'<span class="sub">{esc(quiet)}</span>'], selectable=False, span=True)
    grey = group_ground()
    for head_words, events in groups:
        head = tree.add_row(None, None, [f"<b>{esc(head_words)}</b>"], grey, selectable=False, span=True)
        browse.coming_heads.append(head)
        for e in events:
            _event_row(browse, head, e)
        head.setExpanded(True)
    if not groups:
        say(browse, Empty(LEFT, quiet or "No events in Outlook today or the next 6 days."))


def _event_row(browse: BrowseWindow, parent: QTreeWidgetItem, e: ComingEvent) -> None:
    m, r = browse.model(), e.row
    a = r.appointment
    if a is None:  # groups hold events only, their heads apart
        return
    if r.target and is_person(r.target):
        icon, tip, kind = "person", f"A one-to-one: linked to {meetings.target_name(m, r.target)}'s agenda", "One-to-one"
    elif r.target:
        icon, tip, kind = "agenda", f"Linked to {meetings.target_name(m, r.target)}", "Meeting"
    else:
        icon, tip, kind = "calendar", "Not linked yet", "Event"
    line = Line(a.title, icon=icon, icon_colour="accent" if r.target else "text2", icon_tip=tip, context=e.same_as or r.linked,
                muted=("tentative",) if a.busy == meetings.TENTATIVE else (), dim=a.free)
    key = (("person" if is_person(r.target) else "task"), r.target) if r.target else None
    span = meetings.time_text(a, r.day)
    item = browse.tree.add_row(parent, key, _shape([line, _row_word(kind), f'<p align="right">{esc(r.time)}</p>']),
                               tip=" · ".join(p for p in (span, a.location) if p))
    strip, menu = commands(browse, r)
    browse.tree.set_actions(item, strip)
    if menu:
        browse.tree.set_menu_lines(item, menu)
    for x in e.items:
        browse._agenda_item_row(item, m, x)
    item.setExpanded(True)


def meeting_of(browse: BrowseWindow, r: meetings.PickRow) -> meetings.Meeting:
    """The event as Today's rows have it, for their commands: its live target, or the meeting task with its words."""
    a = r.appointment
    suggestion = None if r.target or a is None else meetings.suggest(browse.model(), a.subject, a.recurring)
    return meetings.Meeting(a, "later", r.target, suggestion)


def commands(browse: BrowseWindow, r: meetings.PickRow) -> tuple[list[Command], list[Command]]:
    """An event's commands, as its strip's (at most ``today_meetings.STRIP_MOST``) and its right-click menu's own lines."""
    a = r.appointment
    if a is None:
        return [], []
    where = (f"{meetings.target_name(browse.model(), r.target)}'s agenda" if r.target else
             "a meeting task to be made when you save" if not a.recurring else "the agenda you choose: it repeats, so you're asked")
    cmds: list[Command] = [("Add to agenda…", lambda: add_to_agenda(browse, r),
                            f"The capture window, with this event in its agenda box: what you write goes on {where}")]
    if r.day == browse.today():
        cmds.append(("Discussion or meeting", lambda: today_meetings.open_notes(browse, meeting_of(browse, r)),
                     "The capture window's notes of a discussion or meeting, for today's meeting, starting from its agenda"))
    if not r.target:
        cmds.append(("Link…", lambda: today_meetings.pick_link(browse, meeting_of(browse, r)),
                     "Link it to a meeting task, or to a person for a one-to-one: it stays linked each time it's on your calendar"))
        cmds.append(("Make a meeting task", lambda: today_meetings.make_task(browse, meeting_of(browse, r)),
                     "New task, with Meeting ticked and the subject as its title"))
    return cmds[:today_meetings.STRIP_MOST], cmds[today_meetings.STRIP_MOST:]


def add_to_agenda(browse: BrowseWindow, r: meetings.PickRow) -> None:
    """Add to agenda…: the capture window, empty, as a note, with the event in its agenda box as a pick in the agenda box's
    Outlook events puts it there (a linked event's task or person; a new meeting for one that doesn't repeat; the question
    for one that does), and the cursor in the text."""
    w = browse.open_capture(mode="note", content="", agenda=[])  # a fresh capture: no other agenda, nor Today
    if w is None or r.appointment is None:
        return
    asking = w.agenda_scope.put_on(r)
    if not asking:
        w.content.setFocus(Qt.FocusReason.OtherFocusReason)


def copy(browse: BrowseWindow, groups) -> None:
    """Copy as Markdown: the week's events with their items."""
    text = coming_markdown(browse.model(), groups)
    QGuiApplication.clipboard().setText(text)
    browse.say(f"Coming up copied ({len(text)} characters).")


def jump(browse: BrowseWindow, step: int) -> bool:
    """The first event of the next (``step`` 1) or the previous (-1) day made current, its page beside as a click shows it;
    False past the last or the first day, where nothing moves."""
    tree = browse.tree
    heads = [h for h in getattr(browse, "coming_heads", []) if not h.isHidden()]
    current = tree.currentItem()
    at = -1
    for i, h in enumerate(heads):
        node = current
        while node is not None and node is not h:
            node = node.parent()
        if node is h:
            at = i
            break
    order = heads[at + 1:] if step > 0 else list(reversed(heads[:max(at, 0)]))
    for h in order:
        first = next((h.child(i) for i in range(h.childCount()) if not h.child(i).isHidden()), None)
        if first is not None:
            tree.setCurrentItem(first)
            tree.scrollToItem(first)
            return True
    return False


class DayKeys(QObject):
    """On the browse window's tree: Ctrl+Down and Ctrl+Up from day to day, in Coming up only."""

    def __init__(self, browse: BrowseWindow) -> None:
        super().__init__(browse.tree)
        self.browse = browse
        browse.tree.installEventFilter(self)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        b = self.browse
        if (event.type() == QEvent.Type.KeyPress and b.view == "agenda" and b.target == COMING
                and event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up)
                and (event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier) == Qt.KeyboardModifier.ControlModifier):
            jump(b, 1 if event.key() == Qt.Key.Key_Down else -1)
            return True
        return super().eventFilter(watched, event)
