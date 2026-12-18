"""An agenda target's open items, and their actions. Methods of ``BrowseWindow``, as a mixin it inherits (release 5.95, the review's F11): moved from
``browse_window.py`` unchanged, so they still use the window's own helpers through ``self``. Since release 5.232 "Agenda for"
has Coming up after Today (``docrepo.ui.lists.coming_up``), while Today's meetings from Outlook is on."""
from __future__ import annotations


from collections.abc import Callable
from datetime import date

from PySide6.QtWidgets import (
    QComboBox,
    QTreeWidgetItem,
)

from docrepo.ui.empty_state import FIRST, LEFT, Empty, say  # empty states (release 5.196)
from docrepo.dates import long_date, short
from docrepo.detail import esc
from docrepo.model import TODAY, AgendaItem, Model, is_person
from docrepo.schedule import is_open
from docrepo.ui.tree_view import Line, group_ground, state_icon, with_actions
from docrepo.views import (
    COMING,
    agenda_groups,
    closed_items,
    current_target,
    full_path,
)
from docrepo.ui.lists.common import (
    _cols,
    _row_state,
    _row_word,
    _shape,
    tile_cells,
)
from docrepo.ui.lists import coming_up


class AgendaList:
    """An agenda target's open items, and their actions."""


    def _agenda_view(self) -> None:
        if self.target == COMING and self.ctx.settings.today_meetings:  # release 5.232: Coming up
            coming_up.view(self)
            return
        m = self.model()
        target = current_target(m, self.target)
        self.target = target
        if not target:
            self._set_head("Agendas", "Open agenda items, grouped by the work they're about.")
            self.tree.set_columns(*_cols(*with_actions(["Item", "State", "Added"], [0, 96, 70], 130)))
            say(self, Empty(FIRST, "No agendas yet. Tick Meeting on a task to give it an agenda, or put something on one with "
                                   "Add to agenda in the capture window."))
            return
        when = m.meeting_when(target, self.today())
        when_text = f" {'Next meeting' if m.task(target).recurrence else 'Date'}: {when}." if when and when != "no date set" else ""
        self._set_head("Agendas", "Open agenda items, grouped by the work they're about. Each stays open, carrying over, until you mark it "
                                  f"Discussed or Remove it.{when_text}")
        self._agenda_pick(target)
        self._button("Copy as Markdown", lambda: self.copy_agenda(target))
        # Release 5.131: the agenda's quick summary, its items with their tasks' dates and what's changed.
        self._button("Quick summary", lambda: self.ctx.open_summary(f"{'person' if is_person(target) else 'agenda'}:{target}"))
        meeting = m.tasks.get(target)
        if meeting and meeting.meeting and is_open(meeting):  # release 5.8
            # release 5.170 (decision 794); since release 5.232 (decision 983) the notes start from the agenda
            self._button("Discussion or meeting", lambda: self.open_capture(task=target, meeting=True, start_agenda=True))
        self.tree.set_columns(*_cols(*with_actions(["Item", "State", "Added"], [0, 96, 70], 130)))
        grey = group_ground()
        for name, group in agenda_groups(m, target):  # each topic's items under its heading, which folds (release 5.24)
            head = self.tree.add_row(None, None, [f"<b>{esc(name)}</b>"], grey, selectable=False, span=True)
            for a in group:
                self._agenda_item_row(head, m, a)
            head.setExpanded(True)
        closed = closed_items(m, target)
        if closed:
            head = self.tree.add_row(None, None, ["<b>Closed recently</b>"], grey, selectable=False, span=True)
            for a in closed:
                t = m.tasks.get(a.subject) if a.subject else None
                # A task's row is a tile (release 5.228, row 5): its card at rest, its second line ("Discussed Tue") the note.
                line = Line(t.title if t else a.note, icon="state-cl", icon_colour="success", icon_tip=a.how, closed=True,
                            second=f"{a.how} {long_date(date.fromisoformat(a.closed[:10]), self.today())}", tile=t is not None)
                self.tree.add_row(head, ("task", t.id) if t else None,
                                  _shape([line, _row_state(t.state) if t else _row_word("Note"),
                                          f'<p align="right">{esc(short(date.fromisoformat(a.closed[:10]), self.today()))}</p>']))
            head.setExpanded(True)
        if not agenda_groups(m, target):
            say(self, Empty(LEFT, "Nothing left on this agenda."))

    def _agenda_pick(self, target: str) -> None:
        """"Agenda for": Today first (picking it opens the Today view), then Coming up while Today's meetings from Outlook is
        on (release 5.232, decision 999), then each agenda target."""
        m = self.model()
        pick = QComboBox()
        pick.setAccessibleName("Agenda for")
        for x in [TODAY, *([COMING] if self.ctx.settings.today_meetings else []), *m.agenda_targets()]:
            pick.addItem(coming_up.NAME if x == COMING else m.target_name(x) + (" (person)" if is_person(x) else ""), x)
        pick.setCurrentIndex(max(0, pick.findData(target)))
        pick.currentIndexChanged.connect(lambda _: self.show_agenda(pick.currentData()))
        self._filter_widget(pick, "tool", label="Agenda for")

    def _agenda_item_row(self, parent: QTreeWidgetItem, m: Model, a: AgendaItem) -> QTreeWidgetItem:
        """An open agenda item's row, with Discussed and Remove: under its group's heading here, or under its event in Coming
        up (release 5.232)."""
        t = m.tasks.get(a.subject) if a.subject else None
        key = ("task", t.id) if t else ("capture", a.added_by) if a.added_by in m.captures else None
        # Two lines (decision L1): the item, then its note. Its heading already names its project.
        icon, colour = state_icon(t.state) if t else ("note", "text2")
        line = Line(t.title if t else a.note, icon=icon, icon_colour=colour, icon_tip=t.state if t else "A note, with no task",
                    second=a.note if t else "")
        if t is not None:  # a task tile (release 5.138, decision 563): every row is on this agenda
            line, _days = tile_cells(m, t.id, self.today(), hide=("agenda",))
            line.second = a.note
        tip = f"{full_path(m, t.id)}\n" if t else ""
        item = self.tree.add_row(parent, key, _shape([line, _row_state(t.state) if t else _row_word("Note"),
                                                      f'<p align="right">{esc(short(date.fromisoformat(a.added[:10]), self.today()))}</p>']),
                                 tip=f"{tip}Added {long_date(date.fromisoformat(a.added[:10]), self.today())}")
        self.tree.set_actions(item, self._agenda_actions(a.id))
        return item

    def _agenda_actions(self, item_id: int) -> list[tuple[str, Callable[[], None], str]]:
        return [("Discussed", lambda: self.close_agenda_item(item_id, "Discussed"), "Close it as discussed, then note the outcome in an update"),
                ("Remove", lambda: self.close_agenda_item(item_id, "Removed"), "Take it off the agenda")]
