"""The task page's notes page: wiring it, loading and saving it, pictures and files dropped on it, its folds, its references, its history and its menu. Methods of ``BrowseWindow``, as a mixin it inherits (release 5.95, the review's F11): moved from
``browse_window.py`` unchanged, so they still use the window's own helpers through ``self``."""
from __future__ import annotations


import json
import sqlite3
from collections.abc import Callable, Iterable
from datetime import timedelta
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
)

from docrepo import all_notes, captures, db, drawers, edits, meeting_clean, meeting_steps, notes_page, project_notes, quiet_notes
from docrepo import task_tile, tile_fields, topics
from docrepo.dates import long_date, to_date
from docrepo.detail import WIDE_PAGE
from docrepo.meeting_pack import PackError
from docrepo.turns import Turn
from docrepo.safe_fs import WriteRefused
from docrepo.save import SaveError
from docrepo.tasks import TaskError
from docrepo.ui import file_links, file_menu, rename_topic, transcript_view
from docrepo.ui import task_tile as tile_ui
from docrepo.ui.notes_edit import OLD_DAYS
from docrepo.ui.state_menu import UNDO_MS
from docrepo.ui.task_pane import TaskPane


def grouped_outline(m, g: topics.Grouped, today, folded: set[str]) -> tuple[list, list, dict[int, int]]:
    """All notes' outline By meeting or By topic (release 5.157, decision 713), as the outline takes it: its entries, each
    one's target (("band", task), whose click folds it, or ("anchor", name)) and the topics' counts by entry."""
    entries, targets, counts = [], [], {}
    for n, e in enumerate(topics.outline(m, g, today, folded)):
        entries.append((n, e.level, e.quiet, e.words))
        targets.append(e.target)
        if e.count is not None:
            counts[n] = e.count
    return entries, targets, counts


class NotesPages:
    """The task page's notes page: wiring it, loading and saving it, pictures and files dropped on it, its folds, its references, its history and its menu."""


    def _page_width_changed(self) -> None:
        """The pane crossed a width at which a task page lays itself out differently: draw it again."""
        if self.sel and self.sel[0] == "task" and self.detail_stack.currentIndex() == 2:
            self.render_detail(keep_scroll=True)

    # ---- the task page with its notes page (release 5.25) ----
    def wire_notes(self, pane: TaskPane, say: Callable[..., None], open_ref: Callable[[str], None], back: bool = True) -> None:
        """A notes page's signals: for the task page's pane (and, from release 5.37 to 5.97, a Task view's Notes page tab),
        which says things and opens what's clicked in its own window. ``back`` gives it Alt+Left back to All notes; the
        workspace's pane (release 5.152) has the workspace's own Alt+Left instead."""
        notes = pane.notes
        pane.say = say
        notes.changed.connect(lambda body: self._save_notes(body, pane))
        notes.open_ref.connect(open_ref)
        notes.open_link.connect(lambda href: self.on_link(QUrl(href)))  # Ctrl+click on a link (release 5.67)
        notes.message.connect(say)
        file_links.follow_page(notes, self.model)  # ``[[``, and the margin's marks beside notes about a file (release 5.324)
        notes.folds_changed.connect(lambda: self._save_folds(pane))
        # Pictures pasted and files dropped on the page (release 5.27, decisions 124 to 126), and where a picture's file is.
        notes.picture_path = lambda doc: edits.source_of(self.ctx.data_root, self.model(), doc) if doc in self.model().documents else None
        notes.marked_from_of = lambda doc: captures.marked_from(self.ctx.data_root, self.model(), doc)  # release 5.256
        notes.image_pasted.connect(lambda image: self._picture_pasted(image, pane))
        notes.files_dropped.connect(lambda paths: self._files_dropped(paths, pane))
        pane.notes_menu.connect(lambda which: self._notes_menu(which, pane))
        # This page or All notes (release 5.140, the notes consolidation plan's decisions 602 to 605), its links, and
        # Alt+Left back to the All notes a double-click left.
        pane.notes_mode.connect(lambda mode: self._set_notes_mode(mode, pane))
        # All notes' Group strip (release 5.157, the notes topics plan's decision 709): kept per task with the switch.
        pane.notes_group.connect(lambda group: self._set_notes_group(group, pane))
        # A task line is drawn as its task's tile (release 5.150, the notes syntax plan's decision 652): its circle's state
        # menu, and the tile's right-click menu.
        notes.tile_of = self._tile_of
        notes.tile_state.connect(lambda task_id, at: self.popup_state_menu(task_id, at, after=lambda: pane.notes.refresh_tiles()))
        notes.tile_menu.connect(lambda task_id, at: self._tile_menu(task_id, at, pane))
        # Tiles you type (release 5.245, the design workspace's notes-tasks-plan.md, decisions 1083 to 1087): the page's
        # tiles to make made at its save, with Undo; a made tile renamed in place, or taken off the page with Discard it on
        # the message; and its card when the pointer rests on its name.
        notes.make_tiles = lambda tiles: self._make_tiles(tiles, pane)
        notes.tile_renamed.connect(lambda task_id, name: self._rename_tile(task_id, name, pane))
        notes.tile_removed.connect(lambda task_id, title: self._tile_removed(task_id, title))
        notes.tile_hover.connect(lambda task_id: self._tile_hover(task_id, pane))
        # A tile's fields (release 5.248, the notes plan's release B, decisions 1088 to 1091): a made tile's are its task's,
        # changed at once; the bubbles' people, tasks and labels; Task details, kept per page.
        notes.tile_fields_of = lambda task_id: tile_fields.made(self.model(), task_id)
        notes.tile_people_of = lambda task_id: tile_fields.made_people(self.model(), task_id)
        notes.tile_names = self._tile_names
        notes.tile_today = self.today
        notes.tile_field_changed.connect(lambda task_id, what, value: self._tile_field(task_id, what, value, pane))
        notes.details_toggled.connect(lambda on: self._task_details(on, pane, keyed=True))
        # A made tile's drawers (release 5.259, the notes plan's release C, decision 1092): its task's page and History,
        # read only; Open its page opens it as Ctrl+click does, All updates with its History unfolded.
        notes.drawer_of = lambda task_id: self._drawer_of(task_id, notes)
        notes.all_updates.connect(lambda task_id: self._all_updates(task_id, open_ref))
        # Move to task and Bring the lines back (release 5.143, the notes consolidation plan's decision 613).
        notes.move_requested.connect(lambda: self.move_to_task(pane))
        notes.bring_back.connect(lambda key: self.bring_lines_back(pane, key))
        pane.all_notes_link.connect(lambda href: self.on_link(QUrl(href)))
        # Rename topic… on a topic's row in All notes' outline (release 5.260, decision 718): the browse window's page by
        # default; the side panel and a work window give their own.
        pane.rename_topic = lambda anchor: self.rename_topic_in(anchor, pane)
        # The heading list (release 5.156, the notes topics plan's decisions 704 to 708): the page's task's topic headings
        # and its project's, this page's read from the editor as it's typed.
        # Since release 5.169 (the stock headings plan's decisions 789 and 790) the owner's stock headings come last, and
        # an empty line under one with nothing written yet shows what belongs there.
        notes.heading_options = lambda level, typed, under, own: topics.options(
            self.model(), notes.page_task, level, typed, under, own, own_page=notes.page_task, stock=self.ctx.settings.stock())
        notes.stock_headings = lambda: self.ctx.settings.stock()
        # A project's notes (release 5.266, the design workspace's notes-tasks-plan.md, release K: decisions 1104 to 1107):
        # its Add a heading line and its Meetings heading, the meetings as the page's Include inner projects has them.
        notes.is_project = lambda task_id: task_id in self.model().tasks and self.model().is_project(task_id)
        notes.meetings_of = lambda task_id: project_notes.meetings(self.model(), task_id, (pane.page_state or self.state).stop_at_projects)
        if back:
            QShortcut(QKeySequence("Alt+Left"), pane, context=Qt.ShortcutContext.WidgetWithChildrenShortcut, activated=self._back_to_all_notes)
        self._all_notes_from: tuple[str, int] | None = None
        # The outline beside the notes (release 5.113): shown until the owner hides it, then kept so for every task.
        pane.set_outline_on(db.get_state(self.conn, "notes_outline") != "0")
        pane.summary.folded.connect(lambda folded: self._save_summary_folded(folded, pane))
        # Only the notes (release 5.201, the notes history plan's decisions 890 to 896): Show what DocRepo added, one setting
        # for every page. Since release 5.266 (release K, amending 891's paperclip) a file saved to the task isn't drawn,
        # unless its capture placed it among words of its own.
        notes.placed_of = lambda document_id: quiet_notes.placed(self.model(), self.content_of, document_id)
        # A From the meeting block's turns (release 5.290, stage H's part 2, decision 1396): a turn's words on hover, and
        # Ctrl+click opens the meeting's transcript there.
        notes.turns_of = self.meeting_turns
        notes.turn_opened.connect(lambda meeting_id, turn_id: transcript_view.open_transcript(self, meeting_id, turn_id))
        on = self.notes_show_added()
        notes.show_added = on
        pane.added_action.setChecked(on)
        pane.old_days_action.setVisible(on)

    # ---- a meeting's turns (release 5.290) ----
    def meeting_turns(self, meeting_id: str) -> tuple[list[Turn], bool] | None:
        """A meeting's turns as a run reads them, cleaned when the owner's confirmation is of its transcript
        (``meeting_steps.meeting_turns``): read once for each model and confirmation, as a hover asks often. ``PackError``
        when the transcript can't be read."""
        model = self.model()
        try:
            kept = meeting_clean.confirmed_path(self.ctx.data_root, meeting_id).stat().st_mtime_ns
        except OSError:
            kept = None
        cache = getattr(self, "_meeting_turns", None)
        if cache is None or cache[0] is not model:
            cache = self._meeting_turns = (model, {})
        key = (meeting_id, kept)
        if key not in cache[1]:
            try:
                cache[1][key] = meeting_steps.meeting_turns(model, self.ctx.data_root, meeting_id)
            except PackError as e:
                cache[1][key] = e
        found = cache[1][key]
        if isinstance(found, PackError):
            raise found
        return found

    # ---- Show what DocRepo added (release 5.201, the notes history plan's decision 895) ----
    def notes_show_added(self) -> bool:
        """Whether Show what DocRepo added is on: kept in docs.db for every page and All notes, off until the owner turns it on."""
        if getattr(self, "_notes_show_added", None) is None:
            self._notes_show_added = quiet_notes.shows_added(self.conn)
        return self._notes_show_added

    def apply_show_added(self, on: bool) -> None:
        """Show what DocRepo added turned on or off: kept, and every open notes page and All notes drawn again."""
        self._notes_show_added = on
        self.ctx.keep_state(quiet_notes.SETTING, "1" if on else "0")  # app_state only: the shared Model kept (release 5.309)
        for pane in self.note_panes():
            pane.added_action.setChecked(on)
            pane.old_days_action.setVisible(on)
            if pane.task_id:
                pane.notes.set_show_added(on)
                if on and self._page_folds(pane.task_id).get("old_days"):  # the page as it opened before 5.201
                    pane.notes.fold_old_days(self.today() - timedelta(days=OLD_DAYS))
                pane.old_days_action.setChecked(bool(self._page_folds(pane.task_id).get("old_days")))
            else:
                pane.notes.show_added = on
        for ws in self.workspaces():  # release 5.226 (decision 1005): each open work window's, since release 5.227
            if ws.pane.all_mode:
                ws.render()
        for pane in (self.task_pane, getattr(self, "side_pane", None)):  # the side panel's detail too (release 5.230)
            if pane is not None and pane.all_mode and pane.task_id:
                self.draw_all_notes(pane.task_id, keep_scroll=True, pane=pane)
        self.say("The notes show what DocRepo added: days, captions, file lines, updates and what each change did." if on
                 else "The notes show only the notes. Notes ⋯ → Show what DocRepo added brings back the days, captions, files and updates.")

    def note_panes(self) -> list[TaskPane]:
        """Every notes page that's open: the task page's, and each open work window's (release 5.152 as the workspace's;
        since release 5.226, decision 1005, each of ``workspaces``), and since release 5.230 (the design workspace's
        ``docs/mods/views-standard-plan.md``, decision 1015) the Today side panel's detail, once it's been built
        (``side_pane``, which the panel sets). Until release 5.98 each Task view's Notes page tab had one too."""
        side = getattr(self, "side_pane", None)
        return [self.task_pane] + [ws.pane for ws in self.workspaces()] + ([side] if side is not None else [])

    def save_open_notes(self) -> None:
        for pane in self.note_panes():
            pane.notes.save_now()

    def _page_changed(self, task_id: str, saved_in: TaskPane) -> None:
        """A page was saved in one window: any other showing it takes it at once, and each Find files reads its records
        again when it next needs them, so a page being typed doesn't redraw them (decision 244)."""
        for pane in self.note_panes():
            if pane is not saved_in and pane.task_id == task_id:
                self.load_notes(task_id, pane)
        for view in self.task_views.values():
            view.stale = True

    def _show_task(self, task_id: str, keep_scroll: bool) -> None:
        """Draw a task's page: its facts and history as HTML, and its notes page in the editor between them."""
        pane = self.task_pane
        scroll = pane.verticalScrollBar().value() if keep_scroll and pane.task_id == task_id else 0
        if pane.task_id != task_id:  # a meeting's notes unfolded, and All notes' window and page, are the task's own (5.140)
            self.state.meeting_open, self.state.notes_only, self.state.notes_weeks = "", "", all_notes.WEEKS
            self.state.notes_folded, self.state.inner_open = set(), set()
        pages = self.pages()
        width = pane.page_width()
        # A project's History reads In its work when its fold opens (release 5.222, the project plan's decision 987), from
        # the Model as it is then, so the page's header keeps no old Model alive (release 5.309, decision 1492).
        pane.header.work_log = lambda: self.pages().work_history(task_id, self.state)
        pane.show_parts(pages.task_parts(task_id, self.state, width), self._page_folds(task_id), width >= WIDE_PAGE)
        self.load_notes(task_id)
        self._show_notes_mode(task_id, pages)
        self.detail_stack.setCurrentIndex(2)
        pane.verticalScrollBar().setValue(scroll)
        if keep_scroll:
            QTimer.singleShot(0, lambda: pane.verticalScrollBar().setValue(scroll))

    # ---- All notes (release 5.140, the notes consolidation plan's decisions 602 to 605 and 609) ----
    def _show_notes_mode(self, task_id: str, pages=None, pane: TaskPane | None = None) -> None:
        """The Notes heading's switch, shown when there's more than the page to read, and All notes in the frame when it's
        on for this task (kept with the page's folds, decision 602). ``pane``: the task page's by default; the side panel's
        detail's (release 5.230)."""
        pane = pane or self.task_pane
        more = all_notes.has_more(self.model(), task_id)
        mode = "all" if more and self._page_folds(task_id).get("all_notes") else "page"
        pane.set_mode_switch(more, mode, self.notes_group_of(task_id))
        if mode == "all":
            self.draw_all_notes(task_id, pages, pane=pane)
        elif pane.all_mode:
            pane.show_all_notes(None)

    def notes_group_of(self, task_id: str) -> str:
        """All notes' grouping on a task (release 5.157, decision 709): By topic until the owner picks another (release
        5.201, decision 896; By day before), kept with the page's folds."""
        group = self._page_folds(task_id).get("notes_group")
        return group if group in topics.GROUPS else topics.DEFAULT_GROUP

    def _set_notes_group(self, group: str, pane: TaskPane | None = None) -> None:
        """The Group strip picked a grouping: kept for this task, and All notes drawn again from its top."""
        pane = pane or self.task_pane
        task_id = pane.task_id
        if not task_id or group not in topics.GROUPS:
            return
        folds = self._page_folds(task_id)
        folds["notes_group"] = group
        self.ctx.keep_state(f"page_folds:{task_id}", json.dumps(folds))
        self.draw_all_notes(task_id, pane=pane)
        pane.set_mode_switch(True, "all", group)

    def draw_all_notes(self, task_id: str, pages=None, keep_scroll: bool = False, pane: TaskPane | None = None) -> None:
        """All notes in the frame, with its outline: By day, its days, then the pages in it, each narrowing it to that
        page; By meeting or By topic (release 5.157), each band's task with its occasions or its topics. ``pane``: the task
        page's by default, on the window's state; the side panel's detail's on its own (release 5.230)."""
        pane = pane or self.task_pane
        m = self.model()
        st = pane.page_state or self.state
        scroll = pane.verticalScrollBar().value()
        st.notes_group = self.notes_group_of(task_id)
        pages = self.meetings_ready(task_id, st, pages or self.pages())
        if st.notes_group != "day":
            html, g = pages.grouped_notes(task_id, st)
            entries, targets, counts = grouped_outline(m, g, self.today(), st.notes_folded)
            pane.show_all_notes(html, entries, targets, -1, counts)
            if keep_scroll:
                QTimer.singleShot(0, lambda: pane.verticalScrollBar().setValue(scroll))
            return
        html, an = pages.all_notes(task_id, st)
        entries: list[tuple[int, int, bool, str]] = []
        targets: list[tuple[str, str]] = []
        for day, _blocks in an.days:
            entries.append((len(targets), 1, True, notes_page.day_title(day)))
            targets.append(("day", day.isoformat()))
        if an.inner and not an.only:  # each inner project's folded entry, after the days (release 5.222, decision 986)
            entries.append((len(targets), 1, True, "Projects inside"))
            targets.append(("anchor", "inner"))
            for x in an.inner:
                entries.append((len(targets), 2, False, m.task(x).title))
                targets.append(("anchor", topics.inner_anchor(x)))
        if len(an.pages) > 1 or an.only:
            entries.append((len(targets), 1, True, "Pages"))
            targets.append(("", ""))
            if an.only:
                entries.append((len(targets), 2, False, "Every page"))
                targets.append(("page", ""))
            for x in an.pages:
                entries.append((len(targets), 2, False, "This task" if x == task_id else m.task(x).title))
                targets.append(("page", x))
        current = next((i for i, t in enumerate(targets) if t == ("page", an.only) and an.only), len(an.days) - 1 if an.days else -1)
        pane.show_all_notes(html, entries, targets, current)
        if keep_scroll:
            QTimer.singleShot(0, lambda: pane.verticalScrollBar().setValue(scroll))

    # ---- a project's Meetings heading in All notes (release 5.266, the notes tasks plan's release K: 1106 and 1107) ----
    def meetings_ready(self, task_id: str, st, pages):
        """``pages`` and ``st`` made ready for a project's Meetings heading in All notes: open as the page's kept folds say
        (``project_notes.MEETINGS_OPEN``, the notes page's own key), and placed after the stock headings By topic."""
        st.notes_meetings = project_notes.MEETINGS_OPEN in self._folds_of(task_id)
        pages.stock_headings = tuple(self.ctx.settings.stock())
        return pages

    def meetings_link(self, rest: str, st, task_id: str) -> bool:
        """All notes' Meetings heading links, on ``st``: its head (``meetings``, kept with the page's folds, as its notes
        page keeps it), Show all (``meetings-all``, not kept) and a row (``meetrow:<meeting>``, its notes unfolded under
        it). Whether ``rest`` was one of them."""
        if rest == "meetings":
            folds = self._folds_of(task_id)
            opened = project_notes.MEETINGS_OPEN not in folds
            folds = [f for f in folds if f != project_notes.MEETINGS_OPEN] + ([project_notes.MEETINGS_OPEN] if opened else [])
            self.ctx.keep_state(f"notes_folds:{task_id}", json.dumps(folds))
            if not opened:
                st.notes_meetings_all, st.meeting_open = False, ""
            for pane in self.note_panes():  # the notes page of that task, wherever it's open, keeps the same
                if pane.notes.page_task == task_id:
                    pane.notes.extras.set_open(opened, emit=False)
        elif rest == "meetings-all":
            st.notes_meetings_all = True
        elif rest.startswith("meetrow:"):
            meeting = rest.removeprefix("meetrow:")
            st.meeting_open = "" if st.meeting_open == meeting else meeting
        else:
            return False
        return True

    def _set_notes_mode(self, mode: str, pane: TaskPane | None = None) -> None:
        """The switch picked This page or All notes: kept for this task, and the frame drawn again."""
        pane = pane or self.task_pane
        task_id = pane.task_id
        if not task_id:
            return
        self._save_page_fold("all_notes", mode == "all", pane)
        if mode == "all":
            pane.notes.save_now()  # the page's last words, before they're read with the others
            self.draw_all_notes(task_id, pane=pane)
        else:
            pane.show_all_notes(None)
            self.load_notes(task_id, pane)
        pane.set_mode_switch(True, mode, self.notes_group_of(task_id))

    def all_notes_link(self, kind: str, rest: str) -> None:
        """All notes' links: Show earlier and Show everything (decision 609), a page from its outline or Every page
        (decision 603), a band's fold (release 5.157, decision 713), and Edit there or a double-click, which opens a block
        on its own page (decision 605)."""
        st, pane = self.state, self.task_pane
        if kind == "allnotes":
            if pane.task_id and self.meetings_link(rest, st, pane.task_id):  # a project's Meetings heading (release 5.266)
                pass
            elif rest.startswith("fold:"):
                st.notes_folded ^= {rest.removeprefix("fold:")}
            elif rest.startswith("inner:"):  # an inner project's notes shown in place, or folded (release 5.222, decision 986)
                st.inner_open ^= {rest.removeprefix("inner:")}
            elif rest == "earlier":
                st.notes_weeks = st.notes_weeks + all_notes.WEEKS if st.notes_weeks else 0
            elif rest == "everything":
                st.notes_weeks = 0
            elif rest.startswith("only:"):
                st.notes_only = rest.removeprefix("only:")
            if pane.task_id:
                self.draw_all_notes(pane.task_id, keep_scroll=not rest.startswith("only:"))
            return
        task_id, _, capture_id = rest.partition(":")
        if task_id not in self.model().tasks:
            return
        here = pane.task_id
        folds = self._page_folds(task_id)
        if folds.get("all_notes"):  # its own page shows the lines (decision 605)
            folds["all_notes"] = False
            self.ctx.keep_state(f"page_folds:{task_id}", json.dumps(folds))
        if here:
            self._all_notes_from = (here, pane.verticalScrollBar().value())
        if task_id == here:
            pane.show_all_notes(None)
            self.load_notes(task_id, pane)
            pane.set_mode_switch(True, "page")
        if capture_id:
            self.go_to_block(task_id, capture_id)
        else:
            self.go_task(task_id)
        if here:
            self.say(f"Alt+Left goes back to {self.model().task(here).title}'s All notes.")

    def rename_topic_in(self, anchor: str, pane: TaskPane | None = None) -> bool:
        """Rename topic… on the topic ``anchor`` names in a page's All notes (release 5.260, decision 718): the task page's
        by default, on its state; said with Undo on this window's line."""
        pane = pane or self.task_pane
        return rename_topic.run(self, file_menu.browse_host(self), pane.task_id, pane.page_state or self.state, anchor,
                                lambda: self.render_detail(keep_scroll=True))

    def _back_to_all_notes(self) -> None:
        """Alt+Left: back to the All notes a double-click or Edit there left, where it was. (Back to the workspace Edit there
        left, release 5.152's decision 668, went with release 5.227: the work window stays open behind, decision 1007.)"""
        back, self._all_notes_from = self._all_notes_from, None
        if not back or back[0] not in self.model().tasks:
            return
        task_id, scroll = back
        folds = self._page_folds(task_id)
        folds["all_notes"] = True
        self.ctx.keep_state(f"page_folds:{task_id}", json.dumps(folds))
        self.go_task(task_id)
        if self.task_pane.task_id == task_id and not self.task_pane.all_mode:
            self._show_notes_mode(task_id)
        QTimer.singleShot(0, lambda: self.task_pane.verticalScrollBar().setValue(scroll))

    def _added_of(self, task_id: str) -> Callable[[str], Iterable]:
        """For the quiet page (release 5.201, decision 894): an update-only capture's block on this task's page as DocRepo
        added it, read from the Model as it is when asked. The blocks worked out are kept with that Model (``Model.memo``),
        so they're worked out once for it and go with it, and the page keeps no old Model alive (release 5.309, decision
        1492)."""

        def blocks(capture_id: str) -> list:
            m, today = self.model(), self.today()
            added = m.memo(f"ui.notes_pages.added {today.isoformat()}", lambda: quiet_notes.Added(m, self.pages().stories))
            return added.candidates(capture_id, task_id)
        return blocks

    def _tile_of(self, task_id: str):
        """A task line's tile (release 5.150, decision 652): None for a task that's gone or discarded, drawn as its words."""
        m = self.model()
        t = m.tasks.get(task_id)
        return task_tile.tile(m, task_id, self.today()) if t is not None and not t.discarded else None

    def _tile_menu(self, task_id: str, at, pane: TaskPane) -> None:
        """A task line's right-click menu: the tile's own, as every tile has (decision 573)."""
        menu = tile_ui.tile_menu(self, task_id, pane, after=lambda: pane.notes.refresh_tiles())
        if menu is None:
            return
        try:
            self.run_menu(menu, at)
        finally:
            menu.deleteLater()

    # ---- tiles you type (release 5.245, decisions 1083 to 1087) ----
    def _page_change(self, change: Callable[[], edits.Outcome], pane: TaskPane) -> edits.Outcome | None:
        """A change made from a notes page as it's typed: as ``_do`` makes one, but the page itself isn't drawn again while
        it has the caret, so it neither jumps nor shifts under the typing; once it hasn't, it's drawn where it was scrolled
        to. The lists and the views' counts are drawn again. None when it wasn't allowed, saying why."""
        try:
            out = change()
        except (TaskError, edits.EditError, WriteRefused, OSError, sqlite3.Error, ValueError) as e:
            self.say(str(e), error=True)
            return None
        self.ctx.keep(out.model)
        self.refresh(render=False)
        if not self.isVisible():
            self.dirty = True
            return out
        self.render_nav()
        self.render_list()
        if pane is self.task_pane and not pane.notes.has_caret():  # a tile's bubble too (release 5.248)
            self.render_detail(keep_scroll=True)
        return out

    def _make_tiles(self, tiles: list, pane: TaskPane) -> list[str] | None:
        """The page's tiles to make, made (decision 1086): under the page's task, or a meeting's home task, or the tile
        they're under; the message says so, with Undo. The tasks made, or None when they weren't (the message says why)."""
        task_id = pane.task_id
        if not task_id or task_id not in self.model().tasks:
            return None
        out = self._page_change(lambda: edits.make_tiles(self.conn, self.ctx.data_root, self.ctx.fs, self.ctx.settings, task_id,
                                                         tiles, self._now(), model=self.model()), pane)
        if out is None or not out.undo:
            return None
        made = list(out.undo)
        if out.problems:
            self.say(f"{out.message}. Problems: {' '.join(out.problems)}", error=True)
        else:
            self.say_undo(out.message, lambda: self._unmake_tiles(task_id, made, pane))
        return made

    def _unmake_tiles(self, task_id: str, made: list[str], pane: TaskPane) -> None:
        """Undo after tiles were made: the tasks discarded, their lines plain words again, the page drawn from docs.db."""
        pane.notes.save_now()
        out = self._page_change(lambda: edits.unmake_tiles(self.conn, self.ctx.data_root, self.ctx.fs, self.ctx.settings, task_id,
                                                           made, self._now(), model=self.model()), pane)
        if out is None:
            return
        if pane.task_id == task_id:
            self.load_notes(task_id, pane)
        self._page_changed(task_id, pane)
        self.say(out.message)

    def _rename_tile(self, task_id: str, name: str, pane: TaskPane) -> None:
        """A made tile typed with a new name, the caret gone from it (decision 1087, amending 352): its task renamed, the
        page saved first with the line's new name."""
        t = self.model().tasks.get(task_id)
        title = " ".join(name.split())
        if t is None or t.discarded or title == t.title:
            return
        old = t.title
        pane.notes.save_now()
        if self._page_change(lambda: edits.change_task(self.conn, self.ctx.data_root, self.ctx.fs, self.ctx.settings, task_id,
                                                       self._now(), model=self.model(), title=title), pane) is not None:
            self.say(f"Renamed {old} to {self.model().task(task_id).title}.")

    def _tile_removed(self, task_id: str, title: str) -> None:
        """A made tile's line taken off the page (decision 1087): the task stays, and the message offers Discard it, the
        discard every task has, which asks first."""
        t = self.model().tasks.get(task_id)
        if t is None or t.discarded:
            return
        text = f"{title or t.title} is still a task"
        self.say(text)
        self.toast.say(text, undo=True, ms=UNDO_MS, action="Discard it")
        self._undo = lambda: self.discard_task(task_id)

    # ---- a tile's fields (release 5.248, the notes plan's release B, decisions 1088 to 1091) ----
    def _tile_names(self):
        """The people, tasks and labels a tile's bubbles offer (``items.Names``), made once per model."""
        from docrepo.save import item_names

        m = self.model()
        kept = getattr(self, "_tile_names_of", None)
        if kept is None or kept[0] is not m:
            kept = self._tile_names_of = (m, item_names(m, self.ctx.settings))
        return kept[1]

    def _tile_field(self, task_id: str, what: str, value, pane: TaskPane) -> None:
        """A made tile's field changed in its bubble (decision 1088): its task changed at once, as the browse window changes
        it elsewhere (one change in its history), then its tile and Tasks drawn again. ``what`` is "who" (the people as
        (ID, name)), "due", or "pick" and "unpick" (a ``tile_fields.Pick``)."""
        from docrepo import tasks
        from docrepo.parse import Who

        m = self.model()
        t = m.tasks.get(task_id)
        if t is None or t.discarded:
            return
        ctx = self.ctx
        root, fs = ctx.data_root, ctx.fs

        def edit(**values):
            return lambda: edits.edit_task(self.conn, root, fs, ctx.settings, task_id, self._now(), m, **values)

        def change(**values):
            return lambda: edits.change_task(self.conn, root, fs, ctx.settings, task_id, self._now(), m, **values)

        made = None
        if what == "who":
            made = edit(assignees=[Who(pid, name) for pid, name in value])
        elif what == "due":
            made = change(due=value or None)
        elif what in ("pick", "unpick"):
            on, p = what == "pick", value
            if p.kind == "today":  # as Today's box in Tasks does (release 5.246)
                item = next((a for a in m.today_items() if a.subject == task_id), None)
                if on:
                    self.add_to_today(task_id)
                elif item is not None:
                    self.close_today_item(item.id, "Removed")
                self._tile_drawn(pane)
                return
            if p.kind == "lead":
                made = edit(leads=[Who(p.ref, p.words)] if on else [])
            elif p.kind == "urgent":
                made = change(urgent=on)
            elif p.kind == "label":
                made = edit(labels=[*t.labels, p.words] if on else [x for x in t.labels if x != p.words])
            elif p.kind == "start":
                made = change(start=p.words if on else None)
            elif p.kind == "agenda" and on:
                made = lambda: edits.add_agenda_item(self.conn, root, fs, p.ref, task_id, "", self._now(), m)  # noqa: E731
            elif p.kind == "key date" and on:
                from docrepo import items

                kd = items.read_key_date(p.words, self.today())
                rows = [*tasks.key_date_rows(self.conn, task_id), tasks.KeyDateRow(kd.start, kd.end, kd.description, kd.plant, kd.deadline)]
                made = edit(key_dates=rows)
            else:
                self.say(f"{t.title}: take it off its agenda there.")
                return
        out = self._page_change(made, pane) if made is not None else None
        if out is not None:
            self.say(f"{self.model().task(task_id).title}: {out.message}" + (" Problems: " + " ".join(out.problems) if out.problems else ""),
                     bool(out.problems))
        self._tile_drawn(pane)

    # ---- a made tile's drawers (release 5.259, the notes plan's release C, decision 1092) ----
    def _drawer_of(self, task_id: str, notes) -> drawers.Drawers | None:
        """What a made tile's Notes and Updates drawers show: its task's page as ``notes`` draws a page (quiet while Show
        what DocRepo added is off), and its History's updates. None for a task that's gone or discarded."""
        m = self.model()
        t = m.tasks.get(task_id)
        if t is None or t.discarded:
            return None
        stories = self.pages().stories
        added = quiet_notes.Added(m, stories)

        def titles(ref: str):
            s = m.tasks.get(ref)
            return (s.title, s.state) if s is not None and not s.discarded else None

        return drawers.facts(m.pages.get(task_id, ""), stories.story(task_id), not notes.show_added,
                             own=lambda capture_id, after: added.own(capture_id, task_id, after), titles=titles,
                             placed=added.placed)  # no file saved to it, only those placed among words (release 5.266)

    def _all_updates(self, task_id: str, open_ref: Callable[[str], None]) -> None:
        """An Updates drawer's All updates: its task's History kept unfolded (its page's fold, as a click on it keeps it),
        then the task opened as Open its page opens it."""
        if task_id not in self.model().tasks:
            return
        folds = self._page_folds(task_id)
        folds["status_log"] = True
        self.ctx.keep_state(f"page_folds:{task_id}", json.dumps(folds))
        open_ref(task_id)

    def _tile_drawn(self, pane: TaskPane) -> None:
        """A made tile's change shown: its tile, its pills and Tasks."""
        pane.notes.refresh_tiles()
        if pane.tasks_mode:
            pane.refresh_tasks()

    def _task_details(self, on: bool, pane: TaskPane, keyed: bool = False) -> None:
        """Task details on or off for the page in view (decision 1091), kept with the page's folds, as All notes is."""
        if keyed:
            pane.details_action.setChecked(on)
        else:
            pane.notes.set_task_details(on)
        self._save_page_fold("details", on, pane)
        pane.say("Task details: each tile's people and Due at its line's end on this page." if on
                 else "Task details off: each tile is its circle and its name, its fields while the caret is on it.")

    def _tile_hover(self, task_id: str, pane: TaskPane) -> None:
        """The pointer on a made tile's name: its task's card (release 5.218's, decision 942), beside its line; off it,
        the card goes. The side panel's detail has its own card, beside the panel (release 5.230)."""
        if pane.own_cards is not None:
            pane.own_cards.tile(pane.notes, task_id)
            return
        cards = getattr(self, "task_cards", None)
        notes = pane.notes
        if cards is None:
            return
        if not task_id:
            if cards.source is notes:
                cards.hide()
            return
        if not (cards.on() and notes.window().isActiveWindow() and QApplication.activePopupWidget() is None):
            return
        cards.source = notes
        cards.preview.show_for(notes.tile_rect, task_id, None, "")

    def load_notes(self, task_id: str, pane: TaskPane | None = None) -> None:
        """Put the task's notes page in the editor. The same task's page stays as it is unless docs.db holds another
        version (a capture added to it, say): then it's shown again, or, with unsaved typing, merged into it."""
        pane = pane or self.task_pane
        notes, m = pane.notes, self.model()
        body, day = m.pages.get(task_id, ""), m.uses_day_headings(task_id)
        notes.page_task = task_id
        notes.added_of = self._added_of(task_id)
        if pane.task_id == task_id:
            notes.day_headings = day
            if body == notes.saved_body:
                notes.refresh_tiles()  # the page is the same, its tasks maybe not
                return
            if notes.dirty:  # two writers: the typing keeps, the new blocks come in
                merged = notes_page.merge(notes.saved_body, notes.page(), body, day)
                notes.set_page(merged, notes.folds(), day)
                notes.saved_body = body
                notes.save_now()
                return
            caret = notes.textCursor().position()
            notes.set_page(body, notes.folds(), day)

            c = notes.textCursor()
            c.setPosition(min(caret, max(0, notes.document().characterCount() - 1)))
            notes.setTextCursor(c)
            return
        if pane.task_id and notes.dirty:
            notes.save_now()  # the page being left keeps its last words
        pane.task_id = task_id
        pane.saved.setText("")
        notes.set_page(body, self._folds_of(task_id), day)
        # Days older than a fortnight folded as the page opens, where the owner asked for it on this task (release 5.86).
        old_days = bool(self._page_folds(task_id).get("old_days"))
        pane.old_days_action.setChecked(old_days)
        # Task details as it was left on this page (release 5.248, decision 1091): off until the owner turns it on.
        details = bool(self._page_folds(task_id).get("details"))
        pane.details_action.setChecked(details)
        notes.set_task_details(details)
        if old_days:
            notes.fold_old_days(self.today() - timedelta(days=OLD_DAYS))
        pane.summary.set_folded(db.get_state(self.conn, f"checklist_folded:{task_id}") == "1")

    def _save_notes(self, body: str, pane: TaskPane | None = None) -> None:
        """The notes page saves as it's typed (decision 103): docs.db, the day's version, search and Task.md."""
        pane = pane or self.task_pane
        task_id = pane.task_id
        before = self.model().pages.get(task_id, "") if task_id else ""
        if not task_id or task_id not in self.model().tasks:
            return
        try:
            out = edits.save_page(self.conn, self.ctx.data_root, self.ctx.fs, task_id, body, self._now(), model=self.model())
        except (edits.EditError, sqlite3.Error, OSError) as e:
            pane.say(f"The notes weren't saved: {e}", error=True)
            return
        self.ctx.keep(out.model)  # the Model as the save left it, not read again (release 5.245, T8)
        pane.saved.setText(f"Saved {self._now():%H:%M}")
        if out.problems:
            pane.say(" ".join(out.problems), error=True)
        if notes_page.capture_ids(before) != notes_page.capture_ids(body):
            # The Captures tab says what's on the page: its history is drawn again, the editor left as it is.
            self._history_again(task_id)
        self._page_changed(task_id, pane)

    def _history_again(self, task_id: str) -> None:
        """The task page's history drawn again (its Captures tab says what's on the page), the editor left as it is; the side
        panel's detail's too, when it shows the task (release 5.230)."""
        if self.sel == ("task", task_id):
            parts = self.pages().task_parts(task_id, self.state, self.task_pane.page_width())
            self.task_pane.history.set_content(parts["history_summary"], parts["history"])
        side = getattr(self, "side_pane", None)
        if side is not None and side.task_id == task_id and side.page_state is not None:
            parts = self.pages().task_parts(task_id, side.page_state, side.parts_width())
            side.history.set_content(parts["history_summary"], parts["history"])

    def _picture_pasted(self, image, pane: TaskPane | None = None) -> None:
        """A picture pasted on the notes page (decisions 124, 125 and 127): a PNG in the task's Files folder, kept as a
        capture of the page's, and shown at the caret with an empty line under it for what it shows."""
        from docrepo.ui.rich_edit import png_bytes

        pane = pane or self.task_pane
        task_id = pane.task_id
        if not task_id:
            return
        try:
            capture_id, doc, name = edits.add_page_picture(self.conn, self.ctx.data_root, self.ctx.fs, self.ctx.settings, task_id,
                                                           png_bytes(image), self._now())
        except (edits.EditError, SaveError, WriteRefused, OSError, sqlite3.Error) as e:
            pane.say(f"The picture wasn't kept: {e}", error=True)
            return
        pane.notes.insert_item("picture", name, doc)
        pane.notes.save_now()
        self._history_again(task_id)
        pane.say(f"Kept {name} with the task's files, as {capture_id}. Type what it shows on the line under it.")

    def _files_dropped(self, paths: list[str], pane: TaskPane | None = None) -> None:
        """Files dropped on the notes page (decision 126): each kept as a capture of the page's, its original tracked where
        it is, and shown at the caret, a picture as a picture."""
        from docrepo import notes_page as np_

        pane = pane or self.task_pane
        task_id = pane.task_id
        if not task_id:
            return
        kept = []
        for path in paths:
            try:
                capture_id, doc, name = edits.add_page_file(self.conn, self.ctx.data_root, self.ctx.fs, self.ctx.settings, task_id, path,
                                                            self._now())
            except (edits.EditError, SaveError, WriteRefused, OSError, sqlite3.Error) as e:
                pane.say(f"{Path(path).name} wasn't kept: {e}", error=True)
                continue
            picture = name.lower().endswith(np_.PICTURES)
            pane.notes.insert_item("picture" if picture else "attachment", name if picture else f"File: {name}", doc)
            kept.append(name)
        if kept:
            pane.notes.save_now()
            self._history_again(task_id)
            pane.say(f"Added {', '.join(kept)} to the page, each a capture of its own. Type what each is on the line under it.")

    def _page_folds(self, task_id: str) -> dict[str, bool]:
        """Which groups of a task's page are open (release 5.84): "status_log", "history" and each expander's key."""
        try:
            out = json.loads(db.get_state(self.conn, f"page_folds:{task_id}") or "{}")
            return out if isinstance(out, dict) else {}
        except ValueError:
            return {}

    def _save_page_fold(self, key: str, is_open: bool, pane: TaskPane | None = None) -> None:
        task_id = (pane or self.task_pane).task_id
        if task_id:
            folds = self._page_folds(task_id)
            folds[key] = is_open
            self.ctx.keep_state(f"page_folds:{task_id}", json.dumps(folds))

    def _folds_of(self, task_id: str) -> list[str]:
        try:
            return list(json.loads(db.get_state(self.conn, f"notes_folds:{task_id}") or "[]"))
        except ValueError:
            return []

    def _save_folds(self, pane: TaskPane | None = None) -> None:
        """Which headings are folded, kept for each task in docs.db (the data root), as the app writes nowhere else."""
        pane = pane or self.task_pane
        if pane.task_id:
            self.ctx.keep_state(f"notes_folds:{pane.task_id}", json.dumps(pane.notes.folds()))

    def _save_summary_folded(self, folded: bool, pane: TaskPane | None = None) -> None:
        """Whether the Checklist summary is folded, kept for each task in docs.db (decision 121)."""
        pane = pane or self.task_pane
        if pane.task_id:
            self.ctx.keep_state(f"checklist_folded:{pane.task_id}", "1" if folded else "0")

    def open_ref(self, ref: str) -> None:
        if ref.startswith(("moved:", "from:")):  # a pointer line, or a lead line (release 5.143): the other page, at the move
            scheme, _, rest = ref.partition(":")
            pair = notes_page.pair_of(rest)
            if pair:
                self.open_move(pair[0], pair[1], "from" if scheme == "moved" else "moved")
            return
        if ref in self.model().captures:
            self.go_capture(ref)
        elif ref in self.model().documents:
            self.on_link(QUrl(f"doc:{ref}"))
        elif ref in self.model().tasks:  # a task line on a notes page (release 5.83)
            self.go_task(ref)

    # ---- Move to task (release 5.143, the notes consolidation plan's decision 613) ----
    def move_to_task(self, pane: TaskPane | None = None) -> None:
        """Alt+Shift+M or the menu: the lines picked (or the caret's, with its list items) go to a task picked from the #
        list, the page keeping a pointer line where they were; said with Undo."""
        pane = pane or self.task_pane
        task_id, notes = pane.task_id, pane.notes
        if not task_id:
            return
        span = notes.line_span()
        if span is None:
            self.say("Put the caret on the lines to move, or pick them, then Move to task.")
            return
        notes.save_now()
        start, end, lines = span
        raw = notes_page.get(self.conn, task_id).split("\n")
        end = min(end, len(raw))
        expect = raw[start:end]
        if [x.rstrip() for x in expect] != [x.rstrip() for x in lines[:len(expect)]]:
            self.say("The page is still saving. Pick the lines again in a moment.", error=True)
            return
        from docrepo.ui.task_picker import TaskPicker

        def picked(target: str | None) -> None:
            if target:
                self._move_lines(pane, task_id, start, end, target, expect)

        self._picker = TaskPicker(self, self.model, None, keep=lambda t: t != task_id)
        self._picker.picked.connect(picked)
        self._picker.setMinimumWidth(360)
        self._picker.popup(notes.viewport().mapToGlobal(notes.cursorRect().bottomLeft()))

    def _move_lines(self, pane: TaskPane, task_id: str, start: int, end: int, target: str, expect: list[str]) -> None:
        conn, ctx = self.conn, self.ctx
        done = self._do(lambda: edits.move_lines(conn, ctx.data_root, ctx.fs, task_id, start, end, target, self._now(), expect))
        if not isinstance(done, tuple):
            return
        out, moved = done
        self.load_notes(task_id, pane)
        undone: list[bool] = []

        def undo() -> None:
            if not undone:
                undone.append(True)
                self._do(lambda: edits.undo_move_lines(conn, ctx.data_root, ctx.fs, moved, self._now()))
                if pane.task_id == task_id:
                    self.load_notes(task_id, pane)

        self.say_undo(out.message + (" Problems: " + " ".join(out.problems) if out.problems else ""), undo)

    def bring_lines_back(self, pane: TaskPane | None, key: str) -> None:
        """A pointer line's Bring the lines back: the moved lines back in its place, off the other page."""
        pane = pane or self.task_pane
        task_id = pane.task_id
        if not task_id:
            return
        pane.notes.save_now()
        out = self._do(lambda: edits.bring_lines_back(self.conn, self.ctx.data_root, self.ctx.fs, task_id, key, self._now()))
        if isinstance(out, edits.Outcome):
            self.load_notes(task_id, pane)
            self.say(out.message)

    def open_move(self, task_id: str, key: str, scheme: str) -> None:
        """A pointer's other end: the page the lines went to, at their lead line (``from``), or the page they came from,
        at its pointer (``moved``), on This page."""
        if task_id not in self.model().tasks:
            self.say("That task isn't there any more.", error=True)
            return
        folds = self._page_folds(task_id)
        if folds.get("all_notes"):  # its own page shows the line (5.140's All notes is read only)
            folds["all_notes"] = False
            self.ctx.keep_state(f"page_folds:{task_id}", json.dumps(folds))
        if self.sel != ("task", task_id):
            self.go_task(task_id)
        elif self.task_pane.all_mode:
            self._show_notes_mode(task_id)
        if scheme == "from" and key.startswith("C"):  # a meeting's #task section (decision 614): the item's block there
            if self.task_pane.notes.go_to(key, self._refs_of(key)):
                QTimer.singleShot(0, self.task_pane.scroll_to_caret)
        elif self.task_pane.notes.go_to_key(key, scheme):
            QTimer.singleShot(0, self.task_pane.scroll_to_caret)

    def _refs_of(self, capture_id: str) -> list[str]:
        """A capture's documents: how its block is found on a page when it has no caption (release 5.83)."""
        c = self.model().captures.get(capture_id)
        return list(c.document_ids) if c else []

    def go_to_block(self, task_id: str, capture_id: str) -> None:
        """The Captures tab's On the notes page: the capture's block, unfolded, with the caret on its caption."""
        if self.sel != ("task", task_id):
            self.go_task(task_id)
        if self.task_pane.notes.go_to(capture_id, self._refs_of(capture_id)):
            QTimer.singleShot(0, self.task_pane.scroll_to_caret)
        else:
            self.say(f"{capture_id} isn't on the notes page.")

    def add_again(self, task_id: str, capture_id: str) -> None:
        self.save_open_notes()
        self._do(lambda: edits.add_again(self.conn, self.ctx.data_root, self.ctx.fs, capture_id, task_id, self._now()))
        if self.task_pane.task_id == task_id:
            self.task_pane.notes.go_to(capture_id, self._refs_of(capture_id))
            QTimer.singleShot(0, self.task_pane.scroll_to_caret)

    def _notes_menu(self, which: str, pane: TaskPane | None = None) -> None:
        pane = pane or self.task_pane
        task_id, notes = pane.task_id, pane.notes
        if which == "format_bar":  # Show the format bar (release 5.282, decision 1314): every window's, kept in Settings
            from docrepo.ui import selection_bar

            selection_bar.set_format_bar(self.ctx, pane.format_bar_action.isChecked())
            return
        if which == "added":  # one setting for every page (decision 895), so from a project's notes too (release 5.291)
            self.apply_show_added(pane.added_action.isChecked())
            return
        if not task_id:
            return
        if which in ("fold", "unfold"):
            notes.fold_all(which == "fold")
        elif which == "old_days":
            on = pane.old_days_action.isChecked()
            self._save_page_fold("old_days", on, pane)
            n = notes.fold_old_days(self.today() - timedelta(days=OLD_DAYS), on)
            self._save_folds(pane)
            days = f"{n} day{'s' if n != 1 else ''}"
            pane.say(f"Days older than two weeks fold when this page opens: {days} folded now." if on
                     else f"Days older than two weeks stay open on this page: {days} unfolded.")
        elif which == "history":
            self.page_history(task_id, pane)
        elif which == "outline":
            self.ctx.keep_state("notes_outline", "1" if pane.outline_on else "0")  # app_state only (release 5.309)
        elif which == "details":  # Task details (release 5.248, decision 1091)
            self._task_details(pane.details_action.isChecked(), pane)

    def page_history(self, task_id: str, pane: TaskPane | None = None) -> None:
        """Page history (decision 103): the page as it stood at the end of each day it changed, and Restore, which is an
        edit like any other, so the page as it stands now is kept too."""
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QListWidget, QListWidgetItem

        from docrepo.ui.notes_edit import NotesEdit

        pane = pane or self.task_pane
        self.save_open_notes()
        days = notes_page.versions(self.conn, task_id)
        if not days:
            pane.say("This page has no earlier versions yet.")
            return
        dlg = QDialog(pane.window())
        dlg.setWindowTitle(f"Page history: {self.model().task(task_id).title}")
        dlg.resize(820, 560)
        lay = QHBoxLayout(dlg)
        listing = QListWidget()
        listing.setMaximumWidth(220)
        for day, by_owner in days:
            item = QListWidgetItem(f"{long_date(to_date(day), self.today())}" + ("" if by_owner else " · captures only"))
            item.setData(Qt.ItemDataRole.UserRole, day)
            listing.addItem(item)
        right = QVBoxLayout()
        shown = NotesEdit()
        shown.setReadOnly(True)
        shown.file_facts = self.task_pane.notes.file_facts  # its links to files, as they'd be drawn (release 5.324)
        shown.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        shown.setSizePolicy(shown.sizePolicy().horizontalPolicy(), shown.sizePolicy().Policy.Expanding)
        shown.setMinimumHeight(360)
        shown._fit = lambda: None  # the dialog's view scrolls
        buttons = QDialogButtonBox()
        restore = buttons.addButton("Restore this version", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(QDialogButtonBox.StandardButton.Close).clicked.connect(dlg.reject)
        right.addWidget(QLabel("The page as it stood at the end of the day. Restoring it is an edit: today's page is kept too."))
        right.addWidget(shown, 1)
        right.addWidget(buttons)
        lay.addWidget(listing)
        lay.addLayout(right, 1)

        def show(row: int) -> None:
            day = listing.item(row).data(Qt.ItemDataRole.UserRole)
            shown.set_page(notes_page.version(self.conn, task_id, day) or "")

        listing.currentRowChanged.connect(show)
        listing.setCurrentRow(0)
        restore.clicked.connect(dlg.accept)
        self._history_dialog = dlg  # kept, so tests can reach it
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        day = listing.currentItem().data(Qt.ItemDataRole.UserRole)
        body = notes_page.version(self.conn, task_id, day) or ""
        if self._do(lambda: edits.save_page(self.conn, self.ctx.data_root, self.ctx.fs, task_id, body, self._now())):
            pane.say(f"Restored the page as it stood on {long_date(to_date(day), self.today())}.")
