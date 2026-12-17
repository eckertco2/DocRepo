"""The task tree and the lists of tasks (Overdue, Reminders and the rest): their rows and cells, Group by, Sort, Select mode and Edit selected, and the key dates' rows. Methods of ``BrowseWindow``, as a mixin it inherits (release 5.95, the review's F11): moved from
``browse_window.py`` unchanged, so they still use the window's own helpers through ``self``."""
from __future__ import annotations


from collections.abc import Callable
from dataclasses import replace
from datetime import date

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
)

from docrepo.ui.empty_state import LEFT, Empty, has_tasks, list_empty, no_tasks_yet, say  # empty states (release 5.196)
from docrepo import bulk, edits, key_dates, priorities, project_lists, task_tile
from docrepo.lists import key_dates_due
from docrepo.dates import short
from docrepo.file_rows import doc_places, type_colour, type_icon, type_name
from docrepo.detail import esc
from docrepo.links import document_lines, is_link, link_type
from docrepo.overview import file_type
from docrepo.model import Model
from docrepo.kinds import is_work
from docrepo.schedule import DueDate, is_open
from docrepo.ui.lists import choose_projects
from docrepo.ui.task_forms import BulkEditDialog
from docrepo.ui.tree_view import KEY_ROLE, NOTE_ROLE, Line, group_ground, tint, with_actions
from docrepo.ui.widgets import label_filter, people_filter
from docrepo.views import (
    LIST_IDS,
    SORTS,
    TREE_GROUPS,
    VIEW_IDS,
    Node,
    TreeFilter,
    collapse_level,
    due_cell,
    expand_level,
    full_path,
    list_date,
    list_tree,
    sort_tree,
    task_tree,
    tree_sections,
    walk,
)
from docrepo.ui.lists.common import (
    _cols,
    _due_html,
    _row_state,
    _row_word,
    _shape,
    DAYS_COL,
    SELECT_VIEWS,
    tile_cells,
)


class TaskLists:
    """The task tree and the lists of tasks (Overdue, Reminders and the rest): their rows and cells, Group by, Sort, Select mode and Edit selected, and the key dates' rows."""


    # ---- rows ----
    def _task_cells(self, task_id: str, depth: int, context: bool = False, muted: tuple[str, ...] = (), people: str = "",
                    when: DueDate | None = None, use_due: bool = True) -> list:
        """A task's row, a tile (release 5.138, the task tile plan's decisions 563 to 570): its state's icon,
        its title, Urgent's flag, the two-parents mark, its context (``people``, Waiting on others', after its wait's words
        "waiting on Dana · Thu"; then ``muted``, a view's own words, such as the weekly review's), its marks, and the days to
        its nearer date; no labels, recurrence or Critical chip (569). Reminders keeps its reminder's day (``when``) in place
        of the days."""
        m, today = self.model(), self.today()
        if people:  # Waiting on others: what's waited on first, so a narrow row cuts the names' end (5.139's decision 594)
            wait = task_tile.marks(m, today).waits.get(task_id)
            people = f"{wait.words} · {people}" if wait else people
        line, days = tile_cells(m, task_id, today, context=" · ".join(x for x in (people, *muted) if x), dim=context)
        if context:
            return _shape([line, "", ""])
        if m.task(task_id).collection:  # no state and no dates to show (release 5.167, decision 781)
            return _shape([line, "", ""])
        if when is not None or not use_due:
            days = _due_html(due_cell(m.task(task_id), today, when, use_due))
        return _shape([line, _row_state(m.task(task_id).state), days])

    def _add_nodes(self, nodes: list[Node], parent=None, filtered: bool = False, expand_all: bool = True,
                   row: Callable[[Node], tuple[list[str], str]] | None = None, opened: set[str] | None = None) -> None:
        """The rows of ``nodes`` under ``parent``, each open when ``expand_all`` or in ``opened`` (the tree's ``open`` when
        None; Projects only's own folds, release 5.221)."""
        m = self.model()
        places = None  # where each document is, read once when the first one comes (release 5.114)
        for n in nodes:
            if n.kind == "group":
                item = self.tree.add_row(parent, None, [f"<b>{esc(n.label)}</b>"], group_ground(), selectable=False, span=True)
            elif n.kind == "doc":
                d = m.documents[n.id]
                link = is_link(d.original)
                kind = link_type(d.original or "") if link else file_type(d.name, d.original)  # a link's own mark (release 5.270)
                # Release 5.114 (decisions 427 and 428): its type in its colour, a chip only when it isn't current, and the day it
                # came in. Every document was "Current" and checked the same day, so those columns said nothing row by row.
                if places is None:
                    places = doc_places(m)
                added = places[d.id].added if d.id in places else ""
                odd = (d.status, "st-pk") if d.status and d.status != "Current" and not link else None
                # A link is named for what it is, its second line under it (release 5.270, decision 1322).
                name, second = document_lines(d) if link else (d.name, d.description or "No description yet")
                cells = [Line(name, icon=type_icon(kind), icon_colour=type_colour(kind), icon_tip=type_name(kind), chips=(odd,) if odd else (),
                              second=second),
                         f'<p align="right">{esc(short(date.fromisoformat(added[:10]), self.today())) if added else ""}</p>']
                tip = f"{d.original} (double-click copies it)" if link else f"{type_name(kind)} · {d.status} · last checked {d.checked or 'not yet'}"
                item = self.tree.add_row(parent, ("doc", n.id), cells, tint(n.group, n.depth), tip=tip)
            else:
                cells, tip = row(n) if row else (self._task_cells(n.id, n.depth, filtered and not n.match), full_path(m, n.id))
                if isinstance(cells[0], Line) and n.children:  # a folded parent says how many open subtasks it holds (decision L8)
                    cells[0].count = sum(1 for c in n.children if c.kind == "task" and c.id in m.tasks and is_open(m.task(c.id)))
                item = self.tree.add_row(parent, ("task", n.id), cells, tint(n.group, n.depth), tip=tip)
                if self.selecting and n.match and self.view in SELECT_VIEWS:
                    self.tree.add_tick(item, n.id in self.ticked)
                elif choose_projects.has_box(self, n.id):  # Choose projects' box, ticked on a project (release 5.221, decision 988)
                    self.tree.add_tick(item, m.is_project(n.id))
            self._add_nodes(n.children, item, filtered, expand_all, row, opened)
            item.setExpanded(expand_all or n.id in (self.open if opened is None else opened))

    def _tree_filter(self, pin: bool = True) -> TreeFilter:
        """The task tree's filters as they're ticked, with the task just saved pinned (``pin``)."""
        f = self.tree_filter
        return TreeFilter(parked=f["parked"], closed=f["closed"], routine=f["routine"], labels=tuple(f["labels"]), people=tuple(f["people"]),
                          pin=self.pin if pin else None, priorities=tuple(f["priorities"]), urgent=bool(f.get("urgent")))

    def _tasks_view(self) -> None:
        f = self.tree_filter
        filtered = bool(f["labels"] or f["people"] or f["priorities"] or f.get("urgent"))
        m = self.model()
        self._set_head("Task tree", "Dimmed rows don't match the filter. They're parents of tasks that do, shown for context." if filtered else "",
                       f"{sum(1 for t in m.tasks.values() if is_work(t))} open")
        # Urgent only (release 5.97, the consolidation plan's decision 386): what the Urgent view listed, in the tree, first
        # among the filters (the mock's place, the owner's choice of 2026-11-07).
        # In the Filter panel since release 5.184 (decision 855), each with a chip while it's off its default.
        self._check("Urgent only", bool(f.get("urgent")), lambda on: self._set_filter("urgent", on),
                    "Only the tasks ticked Urgent, with their parents dimmed. Today's Due in the next 7 days puts them first too.")
        self._check("Show parked", f["parked"], lambda on: self._set_filter("parked", on), chip="Parked shown")
        self._check("Show closed", f["closed"], lambda on: self._set_filter("closed", on), chip="Closed shown")
        self._check("Show routine", f["routine"], lambda on: self._set_filter("routine", on), "Recurring tasks, such as meetings, and their subtasks",
                    default=True, chip="Routine hidden")
        # Several labels and people at once (mods log round 1, M0018): a task matches with any of each.
        # A parent label ticks its sublabels, and a group its people (release 5.9).
        choices, sets = label_filter(m)
        self._check_menu("Labels", "any", choices, f["labels"], sets, lambda values: self._set_filter("labels", values))
        choices, sets = people_filter(m)
        self._check_menu("People", "anyone", choices, f["people"], sets, lambda values: self._set_filter("people", values),
                         "Tasks any of the ticked people lead or are assigned")
        # Priority (release 5.23): tasks in any of the ticked buckets, Not ranked among them.
        self._check_menu("Priority", "any", [(label, key) for key, label, _ in priorities.COLUMNS], f["priorities"], [],
                         lambda values: self._set_filter("priorities", values))
        self._sort_box("tasks")
        self._tree_group_box(m)
        self._select_controls()
        choose_projects.controls(self)  # Choose projects and Projects only (release 5.221, decisions 988 and 990)
        tf = self._tree_filter()
        how = self.tree_group if self.tree_group in dict(TREE_GROUPS) or self.tree_group[3:] in {lb.name for lb in m.labels} else ""
        sections = [replace(s, nodes=sort_tree(m, s.nodes, self.sorts.get("tasks", "default"), self.today()))
                    for s in tree_sections(m, tf, how)] if how else []
        nodes = [n for s in sections for n in s.nodes] if how else sort_tree(m, task_tree(m, tf), self.sorts.get("tasks", "default"), self.today())
        only = choose_projects.only(self)
        if only:  # Projects only: the projects alone, each under its nearest project above, counted (decision 990)
            sections = [replace(s, nodes=choose_projects.shown_nodes(self, s.nodes)) for s in sections]
            sections = [replace(s, count=project_lists.count(s.nodes)) for s in sections if s.nodes]
            nodes = [n for s in sections for n in s.nodes] if how else choose_projects.shown_nodes(self, nodes)
            n_projects = project_lists.count(nodes)
            self._set_head("Task tree", "Only the projects, each under the project it's in.", f"{n_projects} project{'s' if n_projects != 1 else ''}")
        # Projects only keeps folds of its own, open to start with, so its level buttons work in it and leave the plain
        # tree's as they were (release 5.221).
        fold = choose_projects.opened(self, nodes) if only else self.open
        level = (lambda way: choose_projects.level(self, nodes, way)) if only else (lambda way: self._level(nodes, way))
        can_fold, can_open = collapse_level(nodes, fold) != fold, expand_level(nodes, fold) != fold
        collapse = self._level_button(False, lambda: level("collapse"), can_fold)
        expand = self._level_button(True, lambda: level("expand"), can_open)
        collapse.setVisible(can_fold or can_open)  # gone where nothing nests
        expand.setVisible(can_fold or can_open)
        self.tree.set_columns(*_cols(["Title", "State", "Due"], [0, 96, DAYS_COL]))

        def row(n: Node) -> tuple[list, str]:
            dimmed = bool(how or filtered) and not n.match
            # A tile names no labels (release 5.138, decision 569).
            cells = self._task_cells(n.id, n.depth, dimmed)
            choose_projects.dress(self, cells[0], n.id)  # a project's Semibold title; Choose projects' hint (release 5.221)
            return cells, full_path(m, n.id)

        if how:  # a section per group, each with its tasks in tree shape (release 5.24)
            grey = group_ground()
            for s in sections:
                sub = f' <span class="sub">{esc(s.sub)}</span>' if s.sub else ""
                head = self.tree.add_row(None, None, [f'<b>{esc(s.name)}</b>{sub} &nbsp;<span class="sub">{s.count}</span>'], grey,
                                         selectable=False, span=True)
                self._add_nodes(s.nodes, head, filtered=True, expand_all=False, row=row, opened=fold)
                head.setExpanded(True)
        else:
            self._add_nodes(nodes, filtered=filtered, expand_all=False, row=row, opened=fold)
        if not nodes and not has_tasks(self):  # first use, not a filter's doing
            say(self, no_tasks_yet(self))
        elif not nodes and only:  # Projects only with none to show: what makes one, rather than "every task is closed"
            say(self, Empty(LEFT, choose_projects.NONE_WORDS, "Choose projects", lambda: choose_projects.set_choosing(self, True)))
        elif not nodes:  # a filter's doing says so itself (empty_state.settle); otherwise every task is closed
            say(self, Empty(LEFT, "No open tasks: every task is closed."))

    def _tree_group_box(self, m) -> None:
        """The task tree's Group by (release 5.24): Group, Person or Label, or a parent label's sublabels."""
        box = QComboBox()
        box.setAccessibleName("Group by")
        for key, label in TREE_GROUPS:
            box.addItem("No grouping" if not key else f"Group by {label.lower()}", key)
        for lb in m.active_labels():
            if m.is_parent_label(lb.name):
                box.addItem(f"Group by {lb.name}", "pl:" + lb.name)
        box.setCurrentIndex(max(0, box.findData(self.tree_group)))
        box.setToolTip("A section for each group, person or label, each with its tasks in tree shape. With People or Labels ticked, "
                       "only those get a section.")
        box.currentIndexChanged.connect(lambda _: self._set_tree_group(box.currentData()))
        self._filter_widget(box, "display")

    def _set_tree_group(self, how: str) -> None:
        """Group by, chosen: the branches open down to each section's tasks, so the groups show what's in them."""
        self.tree_group = how
        if how:
            m = self.model()
            for section in tree_sections(m, self._tree_filter(pin=False), how):
                for n in walk(section.nodes):
                    if n.match:
                        self.open.update(m.ancestors_of(n.id))
        self.render_list()

    def _set_filter(self, key: str, value) -> None:
        self.tree_filter[key] = value
        if key == "urgent" and value:
            self.open_to_urgent()
        self.render_list()

    def open_to_urgent(self) -> None:
        """Urgent only, ticked: the branches open down to each urgent task, so the tree shows them (release 5.97)."""
        m = self.model()
        for t in m.tasks.values():
            if t.urgent and is_work(t):
                self.open.update(m.ancestors_of(t.id))

    def _sort_box(self, view_id: str) -> None:
        """The Sort list for the task tree or a list (mods log round 1, M0015)."""
        box = QComboBox()
        box.setAccessibleName("Sort")
        for key, label in SORTS:
            box.addItem(f"Sort: {label.lower() if key != 'default' else ('tree order' if view_id == 'tasks' else 'soonest first')}", key)
        box.setCurrentIndex(max(0, box.findData(self.sorts.get(view_id, "default"))))
        box.setToolTip("Sorts the tasks under each parent, so the tree keeps its shape")
        box.currentIndexChanged.connect(lambda _: self._set_sort(view_id, box.currentData()))
        self._filter_widget(box, "display")

    def _set_sort(self, view_id: str, how: str) -> None:
        self.sorts[view_id] = how
        self.render_list()

    # ---- Select mode and Edit selected (mods log round 1, M0009) ----
    def _select_controls(self) -> None:
        # Under Display while it's off; in the tool row with its four commands while it's on (release 5.184).
        self._check("Select", self.selecting, self.set_selecting, "Tick tasks in this list, then Edit selected changes them all at once",
                    where="tool" if self.selecting else "display")
        if not self.selecting:
            return
        self._button("Select all shown", lambda: self.tick_shown(True), tip="Tick every task you can see in the list", where="tool")
        self.clear_ticks_button = self._button("Clear", lambda: self.tick_shown(False), tip="Untick them all", where="tool")
        self.edit_selected_button = self._button("", self.edit_selected, tip="Change the ticked tasks, after a preview", where="tool")
        self.apply_template_button = self._button("", self.apply_template_to_ticked, tip="Put a template into the ticked tasks, which keep all they have",
                                                  where="tool")
        self._sync_edit_selected()

    def set_selecting(self, on: bool) -> None:
        self.selecting = on
        if on:  # Select and Choose projects are never both on (release 5.221, decision 988)
            self.choosing, self.project_hints = False, {}
        if not on:
            self.ticked.clear()
        self.render_list()

    def _tick(self, key, on: bool) -> None:
        if self.view == "activity":  # Select in Activity (release 5.23): tasks and lines, for Add to agenda
            # With No grouping a row ticks each of its lines (release 5.273, decision 1344).
            picks = [f"l:{k}" for k in self._act_rows.get(key[1], [key[1]])] if key[0] == "actline" \
                else [f"t:{key[1]}"] if key[0] == "task" else []
            for pick in picks:
                (self.act["picked"].add if on else self.act["picked"].discard)(pick)
            if picks:
                self._sync_activity_bar()
            return
        if key[0] == "task" and self.choosing and self.view == "tasks":  # Choose projects: the mark, at once (decision 988)
            choose_projects.tick(self, key[1], on)
            return
        if key[0] == "task":
            (self.ticked.add if on else self.ticked.discard)(key[1])
            self._sync_edit_selected()

    def _sync_edit_selected(self) -> None:
        n = len(self.ticked)
        b = getattr(self, "edit_selected_button", None)
        if b is not None and b.parent() is not None:
            b.setText(f"Edit selected ({n})…" if n else "Edit selected…")
            b.setEnabled(n > 0)
        a = getattr(self, "apply_template_button", None)
        if a is not None and a.parent() is not None:
            a.setText(f"Apply template ({n})…" if n else "Apply template…")
            a.setEnabled(n > 0)
        clear = getattr(self, "clear_ticks_button", None)
        if clear is not None and clear.parent() is not None:
            clear.setEnabled(n > 0)

    def tick_shown(self, on: bool) -> None:
        """Select all shown, or Clear: every task row you can see, not those under a collapsed task."""
        if on:
            self.ticked |= {item.data(0, KEY_ROLE)[1] for item in self.tree.items()
                            if item.data(0, Qt.ItemDataRole.CheckStateRole) is not None and self.tree.is_shown(item)}
        else:
            self.ticked.clear()
        self.render_list()

    def ticked_in_order(self) -> list[str]:
        """The ticked tasks, as the list shows them."""
        shown = [k[1] for k in self.tree.keys() if k and k[0] == "task" and k[1] in self.ticked]
        return list(dict.fromkeys(shown + sorted(self.ticked - set(shown))))

    def apply_template_to_ticked(self) -> None:
        self.templates.apply(self.ticked_in_order())

    def edit_selected(self) -> None:
        ids = self.ticked_in_order()
        if not ids:
            self.say("Tick some tasks first.", error=True)
            return
        dialog = BulkEditDialog(self, self.model(), ids, self._label_options, self._people_options,
                                lambda e: bulk.preview(self.conn, self.ctx.settings, ids, e, self._now(), edits.BROWSE),
                                lambda anchor, picked: self._pick_task(anchor, picked, ("None", "Leave them where they are")))
        if self.run_dialog(dialog):
            edit = dialog.edit()
            self._do(lambda: edits.bulk_edit(self.conn, self.ctx.data_root, self.ctx.fs, self.ctx.settings, ids, edit, self._now()))

    def _list_view(self, view_id: str, controls: bool = True, order: Callable[[Model, list[Node]], list[Node]] | None = None,
                   extra: Callable[[str], tuple[str, ...]] | None = None) -> None:
        """A list's view. The weekly review (release 5.128) draws its steps with it too: with ``controls`` False there's no
        Sort, Group by or Select, ``order`` puts the rows in its own order, and ``extra`` gives a row's quiet words."""
        v, task_list, m = VIEW_IDS[view_id], LIST_IDS[view_id], self.model()
        self._set_head(v.label, v.note + " Dimmed rows are their parents, shown for context.")
        reminders = view_id == "reminders"
        with_keys = view_id == "due"  # key dates have a row each, with Done (release 5.31, decision 150)
        self.tree.set_columns(*_cols(*(with_actions(["Title", "State", "Reminder" if reminders else "Due"], [0, 96, 96 if reminders else DAYS_COL], 56)
                                       if reminders or with_keys else (["Title", "State", "Due"], [0, 96, DAYS_COL]))))
        grouped = None
        if controls:
            self._sort_box(view_id)
            grouped = self._group_box(view_id)
            self._select_controls()
        tree = list_tree(m, task_list, self.today(), self.ctx.settings.me)
        nodes = order(m, tree) if order else sort_tree(m, tree, self.sorts.get(view_id, "default"), self.today())
        if grouped:  # under each sublabel's heading (release 5.9, M0051)
            self._grouped_list(view_id, grouped, nodes)
            if with_keys:
                self._key_date_rows(None)
            return

        def row(n: Node) -> tuple[list[str], str]:
            if not n.match:
                return self._task_cells(n.id, n.depth, context=True), full_path(m, n.id)
            t = m.task(n.id)
            who = ", ".join(m.person_name(p) for p in t.assignees) if view_id == "waiting" else ""
            when = list_date(task_list, t, self.today()) if reminders else None
            return self._task_cells(n.id, n.depth, people=who, when=when, use_due=not reminders, muted=extra(n.id) if extra else ()), full_path(m, n.id)

        self._add_nodes(nodes, row=row)
        if reminders:
            for item in self.tree.items():
                key = item.data(0, KEY_ROLE)
                if key and key[0] == "task" and m.task(key[1]).reminder and key[1] in {t.id for t in self._matching(task_list)}:
                    self.tree.set_actions(item, [("Clear", lambda tid=key[1]: self.clear_reminder(tid), "Clear this reminder. Its history records it.")])
        keyed = self._key_date_rows(None) if with_keys else 0
        if not nodes and not keyed:
            say(self, list_empty(self, view_id))

    def _key_date_cells(self, d: key_dates.Due) -> list:
        """A key date's row (release 5.31): its task's title, the key date's words after it in quiet text, its plant and
        deadline marks, a Key date icon, and its days until due, red when it's overdue. A tile since release 5.228 (the
        design workspace's ``docs/mods/views-standard-plan.md``, row 5): its task's card at rest, the key date's words its note
        (``key_date_note``)."""
        today = self.today()
        marks = ((("⚑", "caution"),) if d.key_date.plant else ()) + ((("◆", "critical"),) if d.key_date.deadline else ())
        line = Line(d.task.title, icon="calendar", icon_tip="Key date", chips=marks, context=d.text(today), tile=True)
        # The same number as a task's tile, so the column reads one way (release 5.138, decision 568).
        return _shape([line, _row_word("Key date"), task_tile.days_html(task_tile.days_to(d.day, today, "Starts" if d.starts else "Due"))])

    def key_date_note(self, item, d: key_dates.Due) -> None:
        """A key date's row's card note (release 5.228, row 5): the key date's own words, whole, as the side panel's has."""
        item.setData(0, NOTE_ROLE, key_dates.label(d.key_date, self.today()))

    def _key_date_actions(self, key_id: int) -> list[tuple[str, Callable[[], None], str]]:
        return [("Done", lambda: self.key_date_done(key_id, True), "Mark this key date done: off Today and this list, and in its task's history (decision 148)")]

    def _key_date_rows(self, parent) -> int:
        """The Overdue and next 7 days list's key dates (release 5.31, decision 150): under a Key dates heading, a row each,
        soonest first, opening its task, with Done. Returns how many."""
        dues = key_dates_due(self.model(), self.today())
        if not dues:
            return 0
        head = self.tree.add_row(parent, None, [f'<b>Key dates</b> &nbsp;<span class="sub">{len(dues)}</span>'], group_ground(),
                                 selectable=False, span=True)
        for d in dues:
            item = self.tree.add_row(head, ("task", d.task.id), self._key_date_cells(d),
                                     tip=f"A key date of {d.task.title}: {key_dates.label(d.key_date, self.today())}")
            self.key_date_note(item, d)
            self.tree.set_actions(item, self._key_date_actions(d.key_date.id))
        head.setExpanded(True)
        return len(dues)

    def key_date_done(self, key_id: int, done: bool) -> None:
        """A key date's Done tick, from the lists, Today or the task page (release 5.31, decision 148)."""
        self._do(lambda: edits.set_key_date_done(self.conn, self.ctx.data_root, self.ctx.fs, key_id, done, self._now()))

    def key_date_subtask(self, key_id: int) -> None:
        """Make it a subtask (item 61), from the task page."""
        self._do(lambda: edits.key_date_subtask(self.conn, self.ctx.data_root, self.ctx.fs, self.ctx.settings, key_id, self._now()))
