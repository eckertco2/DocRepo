"""The Activity view, its controls and groups, and Add to agenda and Copy from it. Methods of ``BrowseWindow``, as a mixin it inherits (release 5.95, the review's F11): moved from
``browse_window.py`` unchanged, so they still use the window's own helpers through ``self``."""
from __future__ import annotations



from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QComboBox,
    QLabel,
    QPushButton,
)

from docrepo.ui.empty_state import FIRST, LEFT, Empty, has_tasks, say  # empty states (release 5.196)
from docrepo import activity, edits, kinds, progress_report, task_tile
from docrepo.dates import long_date, short, to_date
from docrepo.detail import esc
from docrepo.model import TODAY
from docrepo.ui import meeting_activity
from docrepo.ui import task_tile as tile_ui
from docrepo.ui.tree_view import NOTE_ROLE, Line
from docrepo.ui.widgets import DateField, label_filter, people_filter
from docrepo.views import (
    VIEW_IDS,
    markers,
)
from docrepo.ui.lists.common import (
    _row_state,
    ACT_ICONS,
)


class ActivityList:
    """The Activity view, its controls and groups, and Add to agenda and Copy from it."""


    # ---- Activity (mods log round 2, M0032; release 5.23, decisions 70 to 73) ----
    def _activity_view(self) -> None:
        m, today, a = self.model(), self.today(), self.act
        act = activity.Activity(m, today)
        span = activity.window(a["win"], today, to_date(a["from"]) if a["from"] else None, to_date(a["to"]) if a["to"] else None,
                               self._last_report())
        f = activity.Filter(tuple(a["people"]), tuple(a["labels"]), tuple(a["kinds"]), meeting_activity.picked(a))
        everything = meeting_activity.with_meetings(self, m, span, act.lines(*span))  # Meetings, only when ticked (5.312)
        lines = [x for x in everything if act.passes(x, f)]
        flat = a["group"] == "none"  # No grouping (release 5.273, decision 1342): rows, newest first, in place of groups
        shown = act.rows(lines) if flat else act.groups(lines, a["group"], f)
        self._act_lines = {x.key: x for x in everything}
        #: A row's key and every key it ticks (decision 1344); empty under the groups, where each line is its own row.
        self._act_rows = {row.line.key: row.keys for row in shown} if flat else {}
        self._act_shown = (act, span, shown, "none" if flat else a["group"])
        self._set_head("Activity", VIEW_IDS["activity"].note, f"{len(lines)} thing{'s' if len(lines) != 1 else ''} happened, "
                                                              f"{activity.window_text(span, today)}")
        self._activity_controls(m, today, span)
        self.tree.set_columns(["What happened", "When"], [0, 96])
        if not lines and not has_tasks(self) and not m.captures:
            say(self, Empty(FIRST, "Activity shows what happened, under the tasks it happened to: captures, changes, documents and "
                                   "agenda items. It fills as you work.", "New capture", lambda: self.open_capture()))
        elif not lines:  # filters that hide it all say so themselves (empty_state.settle)
            say(self, Empty(LEFT, f"Nothing happened from {activity.window_text(span, today)}."))
        # The summary: how much happened on how many tasks, and of what kinds.
        if lines:
            tasks_n = len({x.task for x in lines if x.task})
            loose = sum(1 for x in lines if not x.task)
            kinds = [f"{n} {label.lower() if n != 1 else label.lower().rstrip('s')}" for k, label in activity.KINDS
                     if (n := sum(1 for x in lines if x.kinds[0] == k))]
            self.tree.add_row(None, None, [f'{len(lines)} thing{"s" if len(lines) != 1 else ""} happened on {tasks_n} task{"s" if tasks_n != 1 else ""}'
                                           f'{f", and {loose} not filed yet" if loose else ""}. <span class="sub">{esc(" · ".join(kinds))}</span>'],
                              selectable=False, span=True)
        for t, first, last in act.plant_events(*span):
            # A tile (release 5.228, row 5): its card at rest, its days the note.
            days = f"{long_date(first, today)} to {long_date(last, today)}"
            line = Line(t.title, chips=(("Plant event", "new"),), context=days, tile=True)
            item = self.tree.add_row(None, ("task", t.id), [line, ""], span=True)
            item.setData(0, NOTE_ROLE, f"Plant event, {days}")
        if flat:
            self._activity_flat(today, shown)
            return
        for g in shown:
            self._activity_group(m, today, g)

    def _activity_controls(self, m, today, span) -> None:
        a = self.act
        show = QComboBox()
        show.setAccessibleName("Show")
        kept = self._last_report() is not None
        for key, label in activity.WINDOWS:  # Since the last report only once a progress report is kept (release 5.294, decision 1445)
            if key != "since" or kept:
                show.addItem(f"Show: {label[0].lower()}{label[1:]}", key)
        show.setCurrentIndex(max(0, show.findData(a["win"])))
        show.currentIndexChanged.connect(lambda _: self._set_act_window(show.currentData()))
        self._filter_widget(show, "filter")  # its chip is its own words, off This week (release 5.184)
        if a["win"] != activity.WINDOWS[0][0]:
            self.head.add_chip(show.currentText(), lambda: self._set_act_window(activity.WINDOWS[0][0]))
        if a["win"] == "range":
            for key, label, value in (("from", "From", span[0]), ("to", "To", span[1])):
                box = DateField()
                box.setAccessibleName(label)
                box.set_value(value.isoformat())
                box.edited.connect(lambda k=key, b=box: self._set_act(k, b.value()) if b.is_valid() and b.value() else None)
                self._filter_widget(box, "tool", label=label)
        group = QComboBox()
        group.setAccessibleName("Group by")
        for key, label in activity.GROUPS:  # by project since release 5.220 (decision 974); No grouping first (5.273, 1342)
            group.addItem(label if key == "none" else f"Group by {label.lower()}", key)
        group.setCurrentIndex(max(0, group.findData(a["group"])))
        group.currentIndexChanged.connect(lambda _: self._set_act("group", group.currentData()))
        self._filter_widget(group, "display")
        choices, sets = people_filter(m)
        self._check_menu("People", "anyone", choices, a["people"], sets, lambda values: self._set_act("people", values))
        choices, sets = label_filter(m)
        self._check_menu("Labels", "any", choices, a["labels"], sets, lambda values: self._set_act("labels", values))
        meeting_activity.controls(self)  # What's chips, and Processing once Meetings is ticked
        select = QPushButton("Done selecting" if a["select"] else "Select")
        select.setCheckable(True)
        select.setAccessibleName("Select")  # its words change; its name doesn't
        select.setChecked(a["select"])
        select.setToolTip("Tick tasks and lines to put on an agenda, for meeting prep")
        select.clicked.connect(lambda: self._set_act_select(not a["select"]))
        self._filter_widget(select, "tool" if a["select"] else "display")
        self._button("Copy as Markdown", self.copy_activity, tip="Copy what's shown, as Markdown")
        # Make report (release 5.294, decision 1443): a progress report of what's shown, in its own window.
        self._button(progress_report.MAKE, self.make_activity_report, tip=progress_report.MAKE_TIP)
        if not a["select"]:
            return
        # Select's bar: how many are ticked, the agenda to add them to, and Add to agenda (decision 72). The agendas are the
        # open meetings still to come, then Today and the people; a meeting already held isn't one (release 5.238, decision
        # 1051: there's no box to type its name in), and a target kept from before that has since been held falls to the
        # first row, as any missing target does.
        self._act_count = QLabel()
        self._filter_widget(self._act_count)
        target = QComboBox()
        target.setAccessibleName("Add to")
        for t in m.meetings_to_come(today):
            when = m.meeting_when(t.id, today)
            target.addItem(f"{t.title}{f', {when}' if when else ''}", t.id)
        target.addItem("Today", TODAY)
        for p in m.active_people():
            if p.id != self.ctx.settings.me:
                target.addItem(p.name, p.id)
        if a["target"] is None or target.findData(a["target"]) < 0:
            a["target"] = target.itemData(0)
        target.setCurrentIndex(max(0, target.findData(a["target"])))
        target.currentIndexChanged.connect(lambda _: a.__setitem__("target", target.currentData()))
        self._filter_widget(target)
        self._act_add = QPushButton("Add to agenda")
        self._act_add.setToolTip("Each ticked task as an agenda item; a ticked line goes on as its task, with the line as the item's note")
        self._act_add.clicked.connect(self.add_activity_to_agenda)
        self._filter_widget(self._act_add)
        self._act_clear = self._button("Clear ticks", lambda: self._set_act("picked", set()), where="tool")
        self._sync_activity_bar()

    def _activity_group(self, m, today, g) -> None:
        """A group's header row, then a row for each task under it and a row for each line."""
        select = self.act["select"]
        head = f'<b>{esc(g.name)}</b>' + (f" {_row_state(m.task(g.task).state)}" if g.task else "") + \
            (f' <span class="sub">{esc(g.sub)}</span>' if g.sub else "") + f' <span class="sub">· {len(g.lines)}</span>'
        key = ("task", g.task) if g.task else ("person", g.person) if g.person else None
        top = self.tree.add_row(None, key, [head, ""], tip=f"{len(g.lines)} thing{'s' if len(g.lines) != 1 else ''} happened",
                                selectable=key is not None, span=True)
        if select and g.task:
            self.tree.add_tick(top, f"t:{g.task}" in self.act["picked"])
        self._activity_rows(m, today, g, top)
        top.setExpanded(True)

    def _activity_rows(self, m, today, g, top) -> None:
        """Under a group's row, a row for each task under it and a row for each line. The weekly review's step 4 (release
        5.128) puts a project's lines under its row with it."""
        select = self.act["select"] and self.view == "activity"
        for h in g.headings:
            parent = top
            if h.task and h.task != g.task and not meeting_activity.alone(h.lines):  # a meeting's row alone is its own title
                t = m.task(h.task)
                # Its path below its group's project (release 5.220), on the chain that goes through it.
                chains = m.chains_of(t.id)
                chain = next((c for c in chains if g.task in c), chains[0])
                above = " › ".join(m.task(x).title for x in chain[(chain.index(g.task) + 1 if g.task in chain else 0):-1])
                icon, colour = tile_ui.lead_of(t.state, m.is_project(t.id))
                kind = kinds.kind_of(m, t)  # the kind's mark in the "↻ Weekly" chip's place (release 5.168, decision 786)
                cells = [Line(t.title, icon=icon, icon_colour=colour, icon_tip=t.state, lead=f"{above} ›" if above else "",
                              chips=tuple(markers(m, t, routine=False)),
                              # a project's layers in the circle's place (release 5.340, decision 1660)
                              kind="" if m.is_project(t.id) else task_tile.KIND_ICONS.get(kind, ""),
                              strong=m.is_project(t.id), tint=task_tile.PROJECT if m.is_project(t.id) and t.state != "Closed" else "",
                              kind_tip=task_tile.kind_tip(m, t, kind, m.is_project(t.id)), tile=True), ""]  # its card (5.228)
                parent = self.tree.add_row(top, ("task", t.id), cells)
                if select:
                    self.tree.add_tick(parent, f"t:{t.id}" in self.act["picked"])
            for line in h.lines:
                row = self._activity_line(today, parent, line, line.chip, "", line.facts)
                if select:
                    self.tree.add_tick(row, f"l:{line.key}" in self.act["picked"])
            parent.setExpanded(True)

    def _activity_flat(self, today, rows) -> None:
        """No grouping (release 5.273, decisions 1343 and 1344): a row for each thing that happened, newest first, with no
        group or task rows. Its first line is its kind's icon and its words; its second its chip, where it is, then its
        facts. In Select its tick is every one of its lines', shown ticked when all of them are."""
        select = self.act["select"]
        picked = self.act["picked"]
        for r in rows:
            row = self._activity_line(today, None, r.line, r.chip, r.where, r.facts)
            if select:
                self.tree.add_tick(row, all(f"l:{k}" in picked for k in r.keys))

    def _activity_line(self, today, parent, line, chip, where, facts):
        """One line's row, two lines of words (decision L1): its kind's icon and its words, then what kind it is, where it is
        and its facts. A meeting's (release 5.312) has its state as a chip, only its day, and Process with Copilot…."""
        icon = ACT_ICONS.get(line.kinds[0], "note")
        what = meeting_activity.row_line(line, chip, where, facts, icon, short(line.day, today)) if line.state else \
            Line(line.text, icon=icon, icon_tip=chip, second=" · ".join(x for x in (chip, where, *facts) if x))
        time = f' <span class="sub">{esc(line.when)}</span>' if line.when else ""
        row = self.tree.add_row(parent, ("actline", line.key), [what, f'<p align="right">{esc(short(line.day, today))}{time}</p>'],
                                tip=", ".join(x for x in (long_date(line.day, today), line.when) if x))
        if line.state:
            meeting_activity.menu(self, row, line)
        return row

    def _set_act(self, key: str, value) -> None:
        self.act[key] = value
        self.render_list()

    def _last_report(self):
        """The day of the newest progress report kept in Reports, for Since the last report (release 5.294)."""
        return progress_report.last_report(self.ctx.data_root)

    def _set_act_window(self, choice: str) -> None:
        if choice == "range" and not self.act["from"]:
            first, last = activity.window(self.act["win"], self.today(), last_report=self._last_report())
            self.act["from"], self.act["to"] = first.isoformat(), last.isoformat()
        self._set_act("win", choice)

    def _set_act_select(self, on: bool) -> None:
        self.act["select"] = on
        if not on:
            self.act["picked"] = set()
        self.render_list()

    def _sync_activity_bar(self) -> None:
        n = len(self.act["picked"])
        for name in ("_act_count", "_act_add", "_act_clear"):
            w = getattr(self, name, None)
            if w is None or w.parent() is None:
                return
        self._act_count.setText(f"<b>{n} ticked</b>" if n else "Tick tasks or lines")
        self._act_add.setEnabled(n > 0)
        self._act_clear.setEnabled(n > 0)

    def add_activity_to_agenda(self) -> None:
        """Add to agenda: one item per ticked task, its ticked lines joined as the note (decision 72)."""
        act = self._act_shown[0]
        entries = act.agenda_items(list(self._act_lines.values()), self.act["picked"])
        target = self.act["target"]
        if not entries or not target:
            return
        out = self._do(lambda: edits.add_activity_to_agenda(self.conn, self.ctx.data_root, self.ctx.fs, target, entries, self._now()), self.sel)
        if out is not None:
            self.act["picked"], self.act["select"] = set(), False
            self.render_list()

    def make_activity_report(self) -> None:
        """Make report (release 5.294, decision 1443): Activity's window, grouping, People and Labels, as a progress report."""
        from docrepo.ui import progress_report as report_ui

        report_ui.from_activity(self)

    def copy_activity(self) -> None:
        act, span, shown, how = self._act_shown
        # With No grouping, a bullet per row, newest first, each saying where it is (release 5.273, decision 1346).
        QGuiApplication.clipboard().setText(act.markdown_rows(shown, span) if how == "none" else act.markdown(shown, span))
        self.say("Copied what's shown, as Markdown.")
