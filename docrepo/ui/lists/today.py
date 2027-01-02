"""Today: its items, its Reminders and Overdue and Next 7 days, and their actions. Methods of ``BrowseWindow``, as a mixin it inherits (release 5.95, the review's F11): moved from
``browse_window.py`` unchanged, so they still use the window's own helpers through ``self``.

Since release 5.115 (the design workspace's ``docs/mods/today-reminders-plan.md``): Done opens an Update with no question,
and Done and Remove tell the Today side panel what they did, with Undo (decisions 420 and 421); Done today's rows have Put
back; and a file, link or email dropped on a task's row opens an Update with it (decision 419). Since release 5.116, a
reminder puts its task on Today as an item of its own, so Reminders has no heading here (decision 415), and a task's row on
Today or Overdue and Next 7 days have Later (decision 417). Since release 5.148 (``docs/mods/today-order-plan.md``, decisions 643
to 648) Today's items are one list in the owner's order: dragged, moved with Alt+Up and Alt+Down, or by Move to top and Move
to bottom on the right-click menu, while a file dropped on a task's row still opens an Update. Since release 5.154
(``docs/mods/today-priority-plan.md``, decisions 688 to 692) the list is in priority bands, each under a quiet heading, the
moves keep to a band, and a task's drag opens the bins (``ui/today_bins.py``), where a drop sets its priority.
Since release 5.335 (``docs/mods/work-and-places-plan.md``, decisions 1645, 1647 and 1652) the Today heading's right-click menu
and a button at the top have Bulk today edit… (``ui/today_bulk.py``), the first day's overdue tasks have one line above the list, and a row names its key date
whose day has come, with Key date done on its menu."""
from __future__ import annotations

import re
from collections.abc import Callable, Collection, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import date

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QInputDialog,
    QMenu,
    QLineEdit,
    QPushButton,
    QWidget,
)

from docrepo.ui.empty_state import FIRST, LEFT, Empty, has_tasks, say  # empty states (release 5.196)
from docrepo import current, db, edits, key_dates, later, lists, meeting_rows, off_today, priorities, urgency, usage_count, waits
from docrepo.dates import long_date
from docrepo.model import TODAY_BAND_NAMES, TODAY_BANDS, Model
from docrepo.ui import current_ui, icons, off_today as off_today_ui, today_bins, today_bulk, today_drop, today_meetings
from docrepo.ui.lists import review as review_list
from docrepo.ui.tree_view import HEAD_ROLE, MOVE_ROLE, NOTE_ROLE, RULE_ROLE, ZONE_ROLE, Line, group_ground, state_icon, with_actions
from docrepo.views import (
    project_text,
    VIEW_IDS,
    due_cell,
    OVERDUE,
    due_groups,
    today_due_entries,
    come_words,
    full_path,
    since_text,
    today_bands,
)
from docrepo.ui.lists.common import (
    _cols,
    _due_html,
    _row_state,
    _row_word,
    _shape,
    DAYS_COL,
    TODAY_MINE_KEY,
    tile_cells,
)


#: Later's tooltip (release 5.116, decision 417).
LATER_TIP = "Off Today until a later day, when its reminder puts it back"


def show_menu(menu: QMenu, at: QPoint) -> None:
    """Show a menu where it's asked for and wait for a pick: a function of its own, so the tests can pick for it, as
    PySide6 doesn't let a test stand in for ``QMenu.exec``."""
    menu.exec(at)


#: The hairline's tooltip (release 5.176, the urgency plan's decision 821).
RULE_TIP = "Above: urgent (ticked, overdue, or due within two workdays)"


# ---- which work windows a Today change can reach (release 5.306, the design workspace's docs/mods/speed-plan.md, decision 1488) ----
def _up(m: Model, ids: Iterable[str]) -> set[str]:
    """Each task and every task above it, at any depth, through every parent."""
    out: set[str] = set()
    for x in ids:
        if x in m.tasks and x not in out:
            out.add(x)
            out.update(m.ancestors_of(x))
    return out


def _mentioning(m: Model, ids: set[str]) -> set[str]:
    """The pages that name any of ``ids``, and the pages that name those, and so on: every page whose notes can show one
    of them, as a made tile (``task:T…``), a follow-up's line or a pointer to lines moved there all name its task."""
    found: set[str] = set()
    new = set(ids)
    while new:
        pattern = re.compile("(?<![A-Za-z0-9])(?:" + "|".join(re.escape(x) for x in sorted(new)) + r")(?![0-9])")
        # a plain search first, which is fast, then the pattern, so an ID that only starts another isn't taken for it
        new = {page for page, body in m.pages.items() if page not in found and page not in ids and body
               and any(x in body for x in new) and pattern.search(body)}
        found |= new
    return found


#: A task's ID wherever a page names one (``task:T…``, a pointer's ``T…/M…``).
_TASK_ID = re.compile(r"(?<![A-Za-z0-9])T[0-9]{6,7}(?![0-9])")


def _meeting_shown_on(m: Model, meetings: set[str]) -> set[str]:
    """The tasks whose work windows show a meeting's notes: the meeting, the tasks its items made or were filed to, and the
    tasks its page names (its pointers to lines moved there among them); the inverse of ``meeting_rows.rows``, which lists
    a meeting in the window of any task at or above one of them (its Meetings page, a project's Meetings heading)."""
    out = set(meetings)
    for c in m.captures.values():
        if c.discarded or not c.from_notes or c.item not in ("task", "note", "update", "decision"):
            continue
        if meeting_rows.meeting_of(m, c.from_notes) in meetings and (target := meeting_rows.item_task(c)):
            out.add(target)
    for x in meetings:
        out.update(_TASK_ID.findall(m.pages.get(x, "")))
    return out


def work_reach(m: Model, touched: Collection[str]) -> set[str] | None:
    """The tasks a change to ``touched`` can show on in a work window (``window_reached``), or None, when a touched task
    isn't in the model, for every window to be drawn again.

    A work window shows its task, the tasks above it (Up the chain, a project's All notes, Dates), every task under them
    (Subtasks, with each one's Today, state and priority on its tile; All notes; Dates), the tiles and follow-up lines of
    the tasks its pages name, and the notes of the meetings that touched any of them. So a change reaches it when the
    window's task and a touched task, a page naming one or a task such a meeting's notes show on, have a task in common at
    or above them (``_up``). A touched task's tile shows its state, priority, wait and whether it's on Today, so a change
    of any of those reaches exactly the same windows; Today's order and notes on Today reach none (``touched`` empty)."""
    ids = set(touched)
    if not ids:
        return set()
    if any(x not in m.tasks for x in ids):
        return None
    pages = _mentioning(m, ids)
    meetings = {x for x in ids | pages if x in m.tasks and m.tasks[x].meeting}
    return _up(m, ids | pages | (_meeting_shown_on(m, meetings) if meetings else set()))


def quick_touches(m: Model, result) -> Collection[str] | None:
    """The tasks a quick task's save changed (``save.SaveResult``): the task it made, the task it went on and the tasks
    whose agenda it went on, and each part's too; None (every work window drawn) when it made no task."""
    if not getattr(result, "created_task", None):
        return None
    out: set[str] = set()
    for r in [result, *getattr(result, "parts", [])]:
        out.update(x for x in (r.created_task, r.updated_task, r.picked_task) if x)
        out.update(x for x in r.agenda_targets if x in m.tasks)
    return out


def window_reached(m: Model, task_id: str, meeting: str, reach: set[str]) -> bool:
    """Whether a work window on ``task_id``, with ``meeting`` read in it ("" for none), can show a change whose
    ``work_reach`` is ``reach``. One whose task is gone or discarded is drawn, so it closes."""
    t = m.tasks.get(task_id)
    if t is None or t.discarded:
        return True
    return bool(_up(m, [task_id, *([meeting] if meeting else [])]) & reach)

class TodayList:
    """Today: its items, its Reminders and Overdue and Next 7 days, and their actions."""

    @contextmanager
    def work_touches(self, task_ids: Collection[str] | None) -> Iterator[None]:
        """While a Today change is made: the tasks it changes, so ``refresh`` draws again only the work windows it can reach
        (release 5.306, decision 1488: ``work_reach``); none for Today's order or a note on Today. Outside it, every work
        window is drawn again, as before, and so it is inside with ``task_ids`` None."""
        was = getattr(self, "_work_touch", None)
        self._work_touch = None if task_ids is None else frozenset(task_ids)
        try:
            yield
        finally:
            self._work_touch = was

    def _item_touches(self, item_id: int) -> tuple[str, ...]:
        """The task a Today item is about, which a change to the item reaches; none for a note."""
        item = next((a for a in self.model().agenda if a.id == item_id), None)
        return (item.subject,) if item is not None and item.subject else ()


    def _today_view(self) -> None:
        """Today (mods log round 1, M0016): the day's list in the owner's order (release 5.148), then Overdue and Next 7 days and
        what's been done today."""
        m, today = self.model(), self.today()
        self._set_head("Today", VIEW_IDS["today"].note)
        # The box makes a quick task, or a note with the switch (mods log round 2, M0039).
        for kind, label in (("task", "Task"), ("note", "Note")):
            b = QPushButton(label)
            b.setCheckable(True)
            b.setChecked(self.today_kind == kind)
            b.setToolTip("The box makes a quick task, under Quick tasks" if kind == "task" else "The box adds a note to Today")
            b.clicked.connect(lambda _=False, k=kind: self.set_today_kind(k))
            self._filter_widget(b)
        self.today_note = QLineEdit()
        self.today_note.setPlaceholderText("A quick task, such as Call the vendor about seals by Fri" if self.today_kind == "task"
                                           else "A note for today, such as Sign the overtime sheets")
        self.today_note.setMinimumWidth(320)
        self.today_note.setAccessibleName("Quick task or note")
        self.today_note.returnPressed.connect(self.add_today_item)
        self._filter_widget(self.today_note)
        self._button("Add", self.add_today_item, where="tool")
        if any(a.subject for a in m.today_items()) or current.listed(self.conn, m):  # release 5.339, decision 1696
            self._button(today_bulk.NAME, lambda: today_bulk.run(self), tip=today_bulk.TIP).setIcon(icons.icon("checklist"))
        self.tree.set_columns(*_cols(*with_actions(["Item", "State", "Due"], [0, 96, DAYS_COL], 220)))
        grey = group_ground()
        # The first day's overdue tasks, one line about them until its × (release 5.335, decision 1647).
        today_bulk.add_first_line(self)
        # Now first: the current task (release 5.177, the current task plan's decision 828), and since release 5.219 every task
        # on Now in the owner's order (decision 951), each shown once, so its band leaves it out.
        now = current_ui.add_now_view(self, m, today)
        review_list.today_row(self, grey)  # on the review day, "Weekly review" first (release 5.128, decision 502)
        today_meetings.add_group(self, grey)  # Meetings first, from the Outlook calendar (release 5.127, decision 490)
        # One list in the owner's order (release 5.148), in priority bands (release 5.154, decision 688), each band's urgent
        # tasks first (release 5.176, the urgency plan's decision 820): ``views.today_order``, as everything that walks it.
        workdays = self._workdays()
        bands = today_bands(m, today, workdays, now)
        hot = urgency.urgent_ids(m, (a for _, _, g in bands for a in g), today, workdays)
        self._today_band_of: dict[int, tuple[str, bool]] = {}
        #: Each band's head row and its rows by half, for the drop targets (release 5.189, decision 864).
        self._today_groups: dict[str, tuple] = {}
        head = self.tree.add_row(None, None, ["<b>Today</b>"], grey, selectable=False, span=True) if bands else None
        if head is not None:  # its right-click menu (release 5.335, decision 1645)
            self.tree.set_menu_lines(head, [(today_bulk.NAME, lambda: today_bulk.run(self), today_bulk.TIP)])
        come = lists.key_dates_come(m, today)  # the key dates whose day has come, named on their task's row (1652)
        by_band = {band: (name, group) for band, name, group in bands}
        for band in TODAY_BANDS if bands else ():
            colour = today_bins.colour_of(band).name()
            if band not in by_band:  # an empty band's head: hidden, shown as a slim target while a task is dragged
                empty = self.tree.add_head(head, TODAY_BAND_NAMES[band], count="0", dot=colour, tag=band,
                                           tip=f"{TODAY_BAND_NAMES[band]}: drop a task here to change its priority",
                                           ground=today_bins.ground_of(band), ink=today_bins.ink_of(band))
                empty.setData(0, ZONE_ROLE, today_bins.ground_of(band))
                empty.setHidden(True)
                self._today_groups[band] = (empty, [], [])
                continue
            name, group = by_band[band]
            # the band's head: its colour as a dot, its name grey like every head (release 5.183, decision 856), on a faint
            # ground in its own hue (release 5.225, decisions 962 and 1003)
            band_head = self.tree.add_head(head, name, count=str(len(group)), dot=colour, tag=band,
                                           tip=f"{name}: drag a task onto a group to change its priority", ground=today_bins.ground_of(band),
                                           ink=today_bins.ink_of(band))
            band_head.setData(0, ZONE_ROLE, today_bins.ground_of(band))  # the head and its rows, one block (release 5.340, decision 1662)
            self._today_groups[band] = (band_head, [], [])
            halves = {True: [a.id for a in group if a.id in hot], False: [a.id for a in group if a.id not in hot]}
            for a in group:
                self._today_band_of[a.id] = (band, a.id in hot)
                t = m.tasks.get(a.subject) if a.subject else None
                key = ("task", t.id) if t else ("capture", a.added_by) if a.added_by in m.captures else None
                # One line (decisions L1 and L3): the title, then its project and how long it's been carried, in quiet words.
                since = f"since {since_text(a.added, today)}" if a.added[:10] < today.isoformat() else ""
                reminder = "reminder" if a.added_by == edits.REMINDER else ""  # a reminder put it here (decision 415)
                # Its wait (release 5.139, decisions 580 and 595; "asked Mon" in 5.125): "Follow up: no reply from Dana since
                # Thu" in place of "reminder" once its follow-up day has come. While it's waiting, the tile's hourglass says so
                # (release 5.138, decision 567).
                wait = waits.current(m, t.id) if t else None
                reminder = waits.today_words(m, wait, today, bool(reminder)) or reminder
                dates = come.get(t.id, []) if t else []
                context = " · ".join(x for x in (project_text(m, t.id) if t else "", a.note if t else "", reminder, since) if x)
                icon, colour = state_icon(t.state) if t else ("note", "text2")
                if t:  # a tile (release 5.138): depth ticks, as Today is flat, and no sun, as every task here is on it
                    line, days = tile_cells(m, t.id, today, context=context, flat=True, hide=("today",))
                    line = replace(line, named=come_words(dates, today))  # why it's here, if by a key date (decision 1652)
                else:
                    line = Line(t.title if t else a.note, icon=icon, icon_colour=colour, icon_tip=t.state if t else "Note", context=context)
                    days = _due_html(due_cell(t, today) if t else None)
                tip = f"{full_path(m, t.id)}\n" if t else ""
                why = urgency.why(m, t, today, workdays) if t and not t.urgent else ""  # first in its band by its date (821)
                own = f"Added {long_date(date.fromisoformat(a.added[:10]), today)}" + (f"\nUrgent: {why}" if why else "")
                item = self.tree.add_row(head, key, _shape([line, _row_state(t.state) if t else _row_word("Note"), days]),
                                         tip=f"{tip}{own}")
                item.setData(0, ZONE_ROLE, today_bins.ground_of(band))
                item.setData(0, NOTE_ROLE, own)  # its card's note: its tooltip but its path (release 5.218, decision 944)
                self.tree.set_actions(item, self._today_actions(a.id, t.id if t else None))
                self._today_groups[band][1 if a.id in hot else 2].append(item)
                half = halves[a.id in hot]
                if a.id not in hot and halves[True] and a.id == half[0]:  # the hairline between the halves (decision 821)
                    item.setData(0, RULE_ROLE, today_bins.colour_of(band).name())
                    item.setToolTip(0, item.toolTip(0) + "\n" + RULE_TIP)
                    item.setData(0, NOTE_ROLE, f"{own}\n{RULE_TIP}")
                self._movable(item, a.id, first=a.id == half[0], last=a.id == half[-1], band=name if len(bands) > 1 else "",
                              urgent=(a.id in hot) if halves[True] and halves[False] else None,
                              own=[*self._today_closers(a.id, t.id if t else None), *self.key_dates_done_lines(dates)])  # Done and Remove, the menu's (decision 883)
        if head is not None:
            head.setExpanded(True)
        # Done today leaves out what Clear finished cleared today (release 5.235, decision 1039), as the side panel does.
        done = m.done_on(today, edits.cleared_at(self.conn, today))
        if not m.today_items():
            if not has_tasks(self):
                say(self, Empty(FIRST, "Today is where the day’s work goes. Make a task, then put it on Today with D, "
                                       "or type a quick task above.", "New task", lambda: self.open_capture(mode="new_task")))
            elif done:
                say(self, Empty(LEFT, "Everything on Today is done."))
            else:
                say(self, Empty(LEFT, "Nothing on Today. Select a task and press D, or type a quick task above."))
        self._today_due_rows(m, today, grey)
        if done:
            head = self.tree.add_row(None, None, ["<b>Done today</b>"], grey, selectable=False, span=True)
            for a in done:
                t = m.tasks.get(a.subject) if a.subject else None
                done_at = f"Done at {(a.closed or '')[11:16]}"
                # A task's row is a tile (release 5.228, row 5): its card at rest, "Done at 14:05" its note.
                line = Line(t.title if t else a.note, icon="state-cl", icon_colour="success", icon_tip="Done", context=done_at, closed=True,
                            tile=t is not None)
                item = self.tree.add_row(head, ("task", t.id) if t else None, _shape([line, _row_state(t.state) if t else _row_word("Note"), ""]))
                item.setData(0, NOTE_ROLE, done_at)
                self.tree.set_actions(item, [("Back on Today", lambda i=a.id: self.put_back_today(i), "Put it back on Today, at the bottom")])
            head.setExpanded(True)
        # Today's rows dragged into the owner's order, or moved by Alt+Up and Alt+Down (release 5.148, decisions 643 and 646);
        # no other row is dragged. And a file, link or email dropped on a task's row (release 5.115, decision 419), as on the
        # Today side panel: told apart by what's dragged (decision 648).
        self.tree.allow_row_moves(self._today_dropped, self._today_can_drop, self._today_step)
        self.tree.set_bins(self._today_bins_for,  # release 5.154, decision 690; two halves since 5.176 (822); groups since 5.189 (864)
                           lambda key, target: self.bin_today(key[1], target[0], urgent=target[1]), lambda: self._today_groups)
        for row in self.tree.items():
            if row.data(0, MOVE_ROLE) is None:
                row.setFlags(row.flags() & ~Qt.ItemFlag.ItemIsDragEnabled)
        self.tree.take_file_drops(lambda key: isinstance(key, tuple) and key[0] == "task" and key[1] in m.tasks,
                                  lambda key, kind, paths: self.drop_on_task(key[1], kind, paths))

    # ---- due dates onto Today (release 5.335, decisions 1640 to 1652) ----
    def hide_first_due(self) -> None:
        """The × on the line about the first day's overdue tasks: gone for good, here and in the side panel."""
        today_bulk.hide_first(self)
        self.render_list()
        self.ctx.today_changed()

    def key_dates_done_lines(self, dates: list[key_dates.Due]) -> list[tuple[str, Callable[[], None], str]]:
        """A Done line for each key date whose day has come, for its task's menu on Today (decision 1652), as its own row in
        Overdue has. On Today by nothing else, the task stays until it's taken off, as any task there does."""
        return [("Key date done" + (f"\t{d.key_date.description}" if d.key_date.description else ""),
                 lambda i=d.key_date.id: self.key_date_done(i, True), "Marks this key date done; the task stays as it is") for d in dates]

    # ---- Today in the owner's order (release 5.148, decisions 643 to 646) ----
    def _movable(self, item, item_id: int, first: bool, last: bool, band: str = "", urgent: bool | None = None,
                 own: list[tuple[str, Callable[[], None], str]] | None = None) -> None:
        """A Today item's row: dragged by its number, landed on only before or after (Qt's line between rows), with Move to
        top and Move to bottom on its right-click menu, each where it would move it: in its band since release 5.154
        (decision 689), ``band`` naming it when Today has more than one, and since release 5.176 in its half (decision 820),
        ``urgent`` saying which when the band has both. ``own``: the menu's lines before them, Done and Remove since release
        5.199 (decision 883)."""
        item.setData(0, MOVE_ROLE, ("today", item_id))
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsDropEnabled)
        where = f"in {band}" if band else "on Today"
        if urgent is not None:
            where = f"among {'the urgent tasks' if urgent else 'the tasks after the urgent ones'} {where}"
        lines = list(own or [])
        if not first:
            lines.append(("Move to top", lambda: self.move_today(item_id, to="top"), f"First {where}. Alt+Up moves it one place"))
        if not last:
            lines.append(("Move to bottom", lambda: self.move_today(item_id, to="bottom"), f"Last {where}. Alt+Down moves it one place"))
        self.tree.set_menu_lines(item, lines)

    def _today_can_drop(self, key: object, target: object, where: str) -> bool:
        """A Today item lands just before or after another (decision 643), never in one, and nothing else moves here; since
        release 5.154 only beside an item of its own band (decision 689), and since release 5.176 of its own half (820).
        A row under Now lands only beside another of Now's (release 5.219, decision 952)."""
        if isinstance(key, tuple) and key[:1] == ("now",):
            return isinstance(target, tuple) and target[:1] == ("now",) and key != target and where in ("before", "after")
        if not (isinstance(key, tuple) and isinstance(target, tuple) and key[0] == target[0] == "today" and key != target
                and where in ("before", "after")):
            return False
        bands = getattr(self, "_today_band_of", {})
        return bands.get(key[1]) == bands.get(target[1])

    # ---- Today's bins (release 5.154, decisions 690 and 691) ----
    def _today_bins_for(self, key: object) -> tuple[str, dict[str, int], bool] | None:
        """What a row's drag opens the bins with: its band, each band's count and whether it's in its band's urgent half
        (release 5.176, decision 822), for a task on Today; None for a note (decision 692) or anything else."""
        if not (isinstance(key, tuple) and key[0] == "today"):
            return None
        m = self.model()
        items = m.today_items()
        a = next((x for x in items if x.id == key[1]), None)
        if a is None or not a.subject or a.subject not in m.tasks:
            return None
        return m.today_band(a), today_bins.counts_of(m, items), urgency.is_urgent(m, a.subject, self._now().date(), self._workdays())

    def bin_today(self, item_id: int, band: str, tell: Callable[[str, Callable[[], None] | None], None] | None = None,
                  follow: bool = True, urgent: bool | None = None) -> bool:
        """A Today task dropped on a bin: its priority set, and its place the end of its new band (decision 691). It stays
        selected. ``tell``: the Today side panel's line. True if it changed.

        Since release 5.159 (the design workspace's ``docs/mods/bin-drop-speed-plan.md``, decision 730) the drop is given the
        shared Model, as docs.db is now, and the one it reads after is kept; no view's count follows a priority, so the views
        pane isn't drawn again (``_do``'s ``counts``); only an open Find files window of the task, or of a task above it,
        reads its records again. ``follow`` False (the side panel's drop) leaves the Today view's selection as it is, rather
        than move it to the task and draw its page.

        Since release 5.176 (the urgency plan's decision 822) ``urgent`` is the bin's part: True ticks Urgent, False unticks
        it, None keeps it; and what it did is said with Undo for ten seconds, which puts the priority, the tick and Today's
        order back."""
        m = self.model()
        a = next((x for x in m.today_items() if x.id == item_id), None)
        reach = priorities.reach(m, a.subject) if a is not None and a.subject else set()
        with self.work_touches([a.subject] if a is not None and a.subject else []):  # release 5.306
            out = self._do(lambda: edits.today_bin(self.conn, self.ctx.data_root, self.ctx.fs, item_id, band, self._now(), m, urgent=urgent,
                                                   settings=self.ctx.settings, workdays=self._workdays()),
                           self.sel, counts=False, reach=reach)
        if not out or not out.message:
            return False
        usage_count.step("today.move")  # release 5.322
        if follow:
            self._keep_today_row(item_id)
        undo = (lambda u=out.undo: self.undo_bin_today(u)) if out.undo is not None else None
        if tell is not None:
            tell(out.message, undo)
        elif undo is not None:
            self.say_undo(out.message, undo)
        return True

    def undo_bin_today(self, undo: edits.BinUndo) -> None:
        """Undo a bin's drop (decision 822): the priority, the Urgent tick and Today's order as they were. ``_do`` draws the
        Today side panel, once (release 5.306, decision 1488)."""
        with self.work_touches([undo.task]):
            self._do(lambda: edits.undo_today_bin(self.conn, self.ctx.data_root, self.ctx.fs, undo, self._now(), settings=self.ctx.settings,
                                                  model=self.model()), self.sel, counts=False, reach=priorities.reach(self.model(), undo.task))

    def _keep_today_row(self, item_id: int) -> None:
        """The Today view's row of an item that moved stays the current one, so Alt+Up can go on (decisions 646 and 691)."""
        if self.view == "today" and self.isVisible():
            row = next((r for r in self.tree.items() if r.data(0, MOVE_ROLE) == ("today", item_id)), None)
            if row is not None and self.tree.currentItem() is not row:
                self.tree.setCurrentItem(row)

    def _today_dropped(self, key: tuple, target: tuple, where: str) -> None:
        if key[0] == "now":  # Now's own order (release 5.219, decision 952)
            current_ui.move_on_now(self, key[1], beside=(target[1], where))
            return
        self.move_today(key[1], beside=(target[1], where))

    def _today_step(self, key: object, step: int) -> None:
        """Alt+Up and Alt+Down on a Today item: one place up or down (decision 646); on a row under Now, among Now's (release
        5.219, decision 952)."""
        if isinstance(key, tuple) and key[0] == "now":
            current_ui.move_on_now(self, key[1], to="up" if step < 0 else "down")
        elif isinstance(key, tuple) and key[0] == "today":
            self.move_today(key[1], to="up" if step < 0 else "down")

    def move_today(self, item_id: int, *, to: str | None = None, beside: tuple[int, str] | None = None,
                   tell: Callable[[str, Callable[[], None] | None], None] | None = None, follow: bool = True) -> bool:
        """Move a Today item (decisions 643 and 646): to the top, the bottom, up or down, or beside another as a drag drops it.
        It stays selected, so Alt+Up can go on. No Undo: it's moved back the same way. ``tell``: the Today side panel's line.
        True if it moved. Since release 5.159 a move, which changes no view's count and no Find files window, draws neither
        again, and ``follow`` False (the side panel's move) leaves the Today view's selection as it is."""
        with self.work_touches(()):  # Today's order shows in no work window (release 5.306)
            out = self._do(lambda: edits.move_today_item(self.conn, self.ctx.data_root, self.ctx.fs, item_id, self._now(), to=to, beside=beside,
                                                         model=self.model(), workdays=self._workdays()),
                           self.sel, counts=False, reach=())
        if not out:
            return False
        usage_count.step("today.move")  # release 5.322
        if follow:
            self._keep_today_row(item_id)
        if tell is not None and out.message:
            tell(out.message, None)
        return True

    def _today_due_rows(self, m: Model, today: date, grey: QColor) -> None:
        """Overdue and Next 7 days (mods log round 2, M0050; two groups since release 5.340, decision 1665): tasks overdue or
        due soon that aren't on Today, urgent ones first (release 5.97), each with Add to Today. Mine only, remembered in app_state, leaves those I neither lead nor am assigned to."""
        mine = db.get_state(self.conn, TODAY_MINE_KEY) == "1"
        box = QCheckBox("Mine only")
        box.setToolTip("Only tasks you lead or are assigned to, in Overdue and Next 7 days")
        box.setChecked(mine)
        box.toggled.connect(self.set_today_mine)
        self._filter_widget(box, "filter")  # in the Filter panel, with a chip while it's on (release 5.184)
        if mine:
            self.head.add_chip("Mine only", lambda: self.set_today_mine(False))
        yours = ' <span class="sub">· yours</span>' if mine else ""
        entries = today_due_entries(m, today, self.ctx.settings.me, mine)  # shared with the Today side panel (release 5.43)
        for name, group in due_groups(entries, today):
            head = self.tree.add_row(None, None, [f"<b>{name}</b>{yours}"], grey, selectable=False, span=True)
            if name == OVERDUE:
                head.data(0, HEAD_ROLE).ink = "critical"
            self._today_due_group(m, today, head, group)
            if not group:
                self.tree.add_row(head, None, ['<span class="sub">Nothing else is due in the next 7 days' + (" for you." if mine else ".") + "</span>"],
                                  selectable=False, span=True)
            head.setExpanded(True)

    def _today_due_group(self, m: Model, today: date, head, entries: list) -> None:
        """One of the two groups' rows."""
        for t in entries:
            if isinstance(t, key_dates.Due):
                item = self.tree.add_row(head, ("task", t.task.id), self._key_date_cells(t),
                                         tip=f"A key date of {t.task.title}: {key_dates.label(t.key_date, today)}")
                self.key_date_note(item, t)  # its card's note (release 5.228, row 5)
                self.tree.set_actions(item, self._key_date_actions(t.key_date.id))
                continue
            # Urgent ones first, since the Urgent view went into the tree's filter (release 5.97, decision 386); since 5.138 a
            # tile, whose flag says Urgent (decision 569).
            line, days = tile_cells(m, t.id, today, context=project_text(m, t.id), flat=True, hide=("today",))
            item = self.tree.add_row(head, ("task", t.id), _shape([line, _row_state(t.state), days]), tip=full_path(m, t.id))
            self.tree.set_actions(item, [("Add to Today", lambda i=t.id: self.add_to_today(i), "Put it on Today (D)"),
                                         ("Later…", lambda i=t.id: self.later_menu(i), LATER_TIP)])

    def set_today_mine(self, on: bool) -> None:
        """Mine only, on Today's Overdue and Next 7 days. The choice is kept in docs.db's app_state."""
        self.ctx.keep_state(TODAY_MINE_KEY, "1" if on else "0")
        self.render_list()

    # ---- Later (release 5.116, decision 417) ----
    def later_menu(self, task_id: str, item_id: int | None = None, at: QPoint | None = None,
                   tell: Callable[[str, Callable[[], None] | None], None] | None = None, parent: QWidget | None = None) -> None:
        """Later's menu: Tomorrow, 3 days, 1 week, 2 weeks, 1 month, each with its day, and Other…. ``parent`` owns it, this
        window by default (a work window's own, release 5.227)."""
        today, workdays = self.today(), self._workdays()
        menu = QMenu(parent or self)
        for key, label in later.CHOICES:
            day = later.later_day(key, today, workdays)
            menu.addAction(f"{label}\t{long_date(day, today)}", lambda _=False, d=day: self.do_later(task_id, day=d, item_id=item_id, tell=tell))
        menu.addSeparator()
        menu.addAction("Other…", lambda: self._later_other(task_id, item_id, tell))
        show_menu(menu, at or QCursor.pos())

    def _later_other(self, task_id: str, item_id: int | None, tell) -> None:
        text, ok = QInputDialog.getText(self, "Later", "Back on Today in how many workdays, or on which day? Such as 4, Fri or 15 Dec")
        if not ok or not text.strip():
            return
        day = later.read_later(text, self.today(), self._workdays())
        if day is None:
            words = f"\"{text.strip()}\" isn't a number of workdays or a day after today, such as 4, Fri or 15 Dec."
            if tell is not None:
                tell(words, None)
            self.say(words, error=True)
            return
        self.do_later(task_id, day=day, item_id=item_id, tell=tell)

    def do_later(self, task_id: str, *, day, item_id: int | None = None,
                 tell: Callable[[str, Callable[[], None] | None], None] | None = None) -> None:
        """Later to ``day``: off Today, or off Overdue and Next 7 days, with the task's Reminder set to bring it back then.
        Undo, for ten seconds, puts back the reminder it had and its Today item."""
        old, on_now = self.model().task(task_id).reminder, current.stored(self.conn)
        args = (self.conn, self.ctx.data_root, self.ctx.fs, self.ctx.settings, task_id)
        with self.work_touches([task_id]):  # release 5.306
            out = self._do(lambda: edits.later(*args, day, self._now(), item_id, self.model()))
        if not out:
            return
        usage_count.step("today.later")  # release 5.322

        def undo() -> None:
            with self.work_touches([task_id]):
                back = self._do(lambda: edits.undo_later(*args, old, self._now(), item_id, self.model(), on_now), self.sel)
            if back and tell is not None:
                tell(back.message, None)

        if tell is not None:
            tell(out.message, undo)
        self.say_undo(out.message, undo)

    # ---- Done, Remove and Back on Today (release 5.115, decisions 420 and 421) ----
    def close_today_item(self, item_id: int, how: str, tell: Callable[[str, Callable[[], None] | None], None] | None = None,
                         log: bool = False, check: bool = False) -> None:
        """Done or Remove on Today. Since release 5.166 (decision 755) a tick, ``log`` (the side panel's and the Today view's
        Done), on an open task opens Log progress for it, on Closed, and changes nothing until its Enter; the work window's
        Done for today, which means just that, still closes the item. Done on a note, or on a task already closed, closes the item; on the
        closed task the capture window then opens as an Update on it, its text starting "Done today: " (decision 421). Undo, for ten seconds, puts the item back as it was and takes away that
        Update if nothing was typed in it, as Discussed's Undo does (release 5.91). ``tell``: where to say it, with Undo, such
        as the Today side panel's line (decision 420); the status line by default. ``check``
        (release 5.342, decision 1717): from a Today row, or the work window's Done for today, an open project opens Off Today
        first, which says what will bring it back and makes the change at its OK (``ui/off_today.py``)."""
        item = next((a for a in self.model().agenda if a.id == item_id), None)
        if item is None:
            return
        if check and not item.closed and off_today.asks(self.model(), item.subject):
            off_today_ui.run(self, item, how, tell)
            return
        ticked = self.model().tasks.get(item.subject) if item.subject and how == "Done" and log else None
        if ticked is not None and not ticked.discarded and ticked.state != "Closed":
            # Release 5.166 (decision 755): a tick on a task opens Log progress for it, on Closed; nothing changes until
            # Enter, and Esc leaves it as it was, unticked. A note on Today ticks as before.
            self.ctx.log_progress(ticked.id, state="Closed")
            words = f"{ticked.title}: Log progress is open. Enter logs it and takes it off Today; Esc leaves it as it was."
            if tell is not None:
                tell(words, None)
            self.say(words)
            return
        on_now = current.stored(self.conn)  # for Undo (release 5.327, decision 1610)
        touches = (item.subject,) if item.subject else ()  # a note's reaches no work window (release 5.306)
        with self.work_touches(touches):
            out = self._do(lambda: edits.close_today_item(self.conn, self.ctx.data_root, self.ctx.fs, item_id, how, self._now(), self.model()))
        if not out:
            return
        usage_count.step("today.done")  # release 5.322
        task = self.model().tasks.get(item.subject) if item.subject else None
        opened, opened_in = "", None
        if how == "Done" and task is not None and not task.discarded:
            opened = "Done today: "
            opened_in = self.open_capture(task=task.id, mode="update", content=opened)  # one of up to four (release 5.253)
            words = f"{task.title}: done for today. Type the update and save, or close it to skip."
        else:
            words = out.message

        def undo() -> None:
            with self.work_touches(touches):
                back = self._do(lambda: edits.reopen_agenda_item(self.conn, self.ctx.data_root, self.ctx.fs, item_id, self._now(), self.model(), on_now), self.sel)
            if not back:
                return
            kept = opened_in.drop_if_untouched(task.id, opened) if opened and task is not None and opened_in is not None else ""
            if tell is not None:
                tell(f"Back on Today.{kept}", None)
            self.say(f"Back on Today.{kept}")

        if tell is not None:
            tell(words, undo)
        self.say_undo(words, undo)

    def put_back_today(self, item_id: int, tell: Callable[[str, Callable[[], None] | None], None] | None = None) -> None:
        """Back on Today, on a row of Done today (decision 420): the item is on Today again, at the bottom since release 5.148
        (decision 645), as a new item goes."""
        with self.work_touches(self._item_touches(item_id)):  # release 5.306
            out = self._do(lambda: edits.back_on_today(self.conn, self.ctx.data_root, self.ctx.fs, item_id, self._now(), self.model()), self.sel)
        if out and tell is not None:
            tell(out.message, None)

    def clear_finished(self, tell: Callable[[str, Callable[[], None] | None], None] | None = None) -> None:
        """Clear finished (release 5.235, the design workspace's ``docs/mods/fixes-2026-12-03-plan.md``, decision 1039), from
        the Today side panel's top-line menu: closed tasks' items left on Today go (``edits.tidy_today``), and today's done
        ones go out of sight until tomorrow, here and in the panel. What went is said where ``tell`` says, and in the
        status line."""
        out = self._do(lambda: edits.clear_finished(self.conn, self.ctx.data_root, self.ctx.fs, self._now(), self.model(),
                                                    self.ctx.keep_state), self.sel)
        if not out:
            return
        if tell is not None:
            tell(out.message, None)
        self.say(out.message)

    def drop_on_task(self, task_id: str, kind: str = "", paths: list[str] | None = None, found=None) -> None:
        """A drop on a task in the Today view or the Today side panel (decisions 407 and 419): the capture window, opened as
        an Update on the task, with what was dropped in it, as if it had been dropped there. ``found``: what DocRepo's own
        drop target took, for an email or a file only a program holds. Since release 5.253 (decision 1156) a capture window
        holding words stays as it is and another opens for the drop, up to four; at four the last-used one's capture goes
        to Drafts first. The drop lands in the window it opened; an Update on the task open already takes it.
        Since release 5.334 (decisions 1636 and 1637) one email that has been sent opens Log progress on the task instead
        (``ui/today_drop.py``); everything else is as it was."""
        if today_drop.taken(self, task_id, kind, found):
            return
        w = self.open_capture(task=task_id, mode="update", fields=False)
        if w is None:
            return
        if found is not None:
            w.take_drop(found)
        elif kind:
            w.dropped(kind, list(paths or []))

    def _today_actions(self, item_id: int, task_id: str | None, work: bool = True) -> list[tuple[str, Callable[[], None], str]]:
        """A Today item's actions, its strip and the top of its right-click menu. A task has Edit (Edit task), Note, Later… and,
        since release 5.199 (the design workspace's ``docs/mods/today-work-preview-plan.md``, decision 883), Work on it in
        place of Done and Remove, which are its menu's own lines now (``_today_closers``); ``work`` False for the task under
        Now, which is being worked (decision 882). A note has Edit and Make it a task (mods log round 2, M0040). A quick
        task's row menu has Put under… too (release 5.99, decision 394)."""
        links = ((("Edit", lambda: self.edit_task(task_id), "Edit task (E). A quick task's right-click menu has Put under…, to file it"),
                  ("Note", lambda: self.open_capture(task=task_id, mode="note"), "Add a note, with files, to the task (N)"),
                  ("Later…", lambda: self.later_menu(task_id, item_id), LATER_TIP)) if task_id else
                 (("Edit", lambda: self.edit_today_note(item_id), "Change the note's text"),
                  ("Make it a task", lambda: self.make_today_task(item_id), "Make it a quick task, under Quick tasks, in the note's place")))
        if task_id and work:
            from docrepo.ui import workspace as workspace_ui

            links = (*links, (workspace_ui.WORK_ON_IT, lambda: current_ui.work_on(self, task_id),
                              "It becomes the task you're working on, first on Today under Now, and its work window opens (W)"))
        wait = waits.current(self.model(), task_id) if task_id else None
        if task_id and wait is not None:  # a wait's row (release 5.139, decision 595)
            from docrepo import conversations
            from docrepo.ui import t_mails

            found = conversations.latest_email(self.model(), task_id) if not wait.on_meeting else None  # a meeting has no reply
            if found is not None:
                c, e = found
                links = (("Reply all", lambda: t_mails.reply_all(self, c.id, e.pos, task_id), "Reply all to the newest email on the task, "
                          "to follow up; then Log progress on it"), *links)
            links = (("Got it", lambda: self.got_it(task_id), waits.got_it_tip(wait)), *links)
        return list(links)

    def _today_closers(self, item_id: int, task_id: str | None) -> list[tuple[str, Callable[[], None], str]]:
        """Done and Remove, a Today item's right-click menu lines with no button on the row (release 5.199, decision 883):
        Done ticks it (on an open task Log progress on Closed, since release 5.166), Remove takes it off Today. The side
        panel's Space and Delete are as they were. On an open project both open Off Today (release 5.342)."""
        asks = off_today.asks(self.model(), task_id)
        return [("Done", lambda: self.close_today_item(item_id, "Done", log=True, check=True),
                 off_today_ui.TIP if asks else "Log progress on it, on Closed: Enter takes it off Today" if task_id else "Take it off Today as done"),
                ("Remove", lambda: self.close_today_item(item_id, "Removed", check=True), off_today_ui.TIP if asks else "Take it off Today")]
