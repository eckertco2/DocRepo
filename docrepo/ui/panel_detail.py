"""The Today side panel's detail as the task page (release 5.230, the design workspace's
``docs/mods/views-standard-plan.md``, decisions 958 and 1015): the browse window's ``TaskPane`` in its narrow form, under
the panel's own bar (Back, Done, Remove, Add to Today, Edit, Make it a task and Open).

``PanelDetail`` holds it:

- **the page:** ``TaskPane(narrow=True)``: the facts grid in one column, the status block with no entry row (release
  5.229), the sections folded at first but Key dates and Subtasks (and a meeting's Follow-ups, in Subtasks' place),
  Captures and summaries folded, and the notes with This page · All notes. A fold kept on the task, here or on its page,
  wins: both keep it in ``page_folds:<task>`` (``NotesPages._save_page_fold``). Tasks, the third choice on the task page's
  switch (release 5.246), isn't wired here.
- **its notes:** wired as the browse window wires the task page's (``NotesPages.wire_notes``), and one of its
  ``note_panes`` (``side_pane``), so a save elsewhere reloads it and the browse window's Save saves it. What they say goes
  under the panel's list.
- **its links, inside the panel:** a task's link shows that task here, and Back returns (the panel's ``follow`` and
  ``back``); a circle (``state:``) opens the state menu; a right-click on a tile or a task's link is the tile's menu (which
  fixes release 5.228's row 9), and on a file's link its Remove and Move lines for the task shown here. The page's own
  links (a meeting's row, a fold, History's Show every change, Include inner projects, All notes' links) are drawn here, on
  the detail's own ``PageState``; anything else (a file, an email, a web address, a command) is the browse window's
  ``on_link``, which comes forward for a link that shows one of its pages.
- **its cards:** a task's link or tile at rest shows its card beside the panel (``PanelCards``), as the rows' do.
- **a meeting's bar** (release 5.292, the design workspace's ``docs/mods/meeting-guide-plan.md``, MG14): under the facts,
  as on the meeting's page (``meeting_bar.show``), its buttons opening the same windows, and taking no keyboard.

It's built the first time a task's detail opens and drawn only while it's open, never while the panel is narrow. While
its notes have the caret it isn't drawn again under the typing: the notes take in what changed, and the rest is drawn once
the caret leaves them.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from typing import TYPE_CHECKING
from urllib.parse import unquote

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, QUrl
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import QApplication, QLineEdit, QMenu, QTextEdit, QVBoxLayout, QWidget

from docrepo import all_notes, file_edits
from docrepo.detail import PageState
from docrepo.ui import file_drag, file_menu, meeting_bar, rename_topic
from docrepo.ui import task_tile as tile_ui
from docrepo.ui.front import bring_to_front
from docrepo.ui.style import page_css
from docrepo.ui.task_pane import TaskPane

if TYPE_CHECKING:
    from docrepo.ui.today_panel import TodayPanel

#: The page's left edge, as the task page's (``TaskPane`` makes it at least ``PAGE_EDGE``).
MARGIN = 24
#: The page's own links, drawn again here on the detail's state, as ``page_commands.on_link`` draws them on the browse
#: window's: a meeting's row, the history's tab, scope and order, Show every change, Include inner projects, a chapter or
#: a capture's more or original, and the page's folds.
PAGE_LINKS = ("meetrow", "tab", "scope", "order", "history", "innerprojects", "chap", "more", "orig", "chapall", "fold")
#: The page's folds a ``fold:`` link turns (``page_commands.on_link``'s).
FOLDS = ("details", "desc", "closed", "conversations", "decisions", "meetings")
#: Links that show one of the browse window's pages: it comes forward to show it.
BROWSE_PAGES = ("capture", "doc", "person", "label", "tagged", "agenda", "show", "settings", "conv", "tplrow")


class PanelCards:
    """The task card for the detail's task links and tiles: the panel's own card (``TodayPanel.preview``), beside the panel
    on its inner side, level with the line, as a row's is. It has what a page's views call on the browse window's
    (``browse_cards.BrowseCards``): ``on``, ``spot``, ``left`` and ``source``."""

    def __init__(self, panel: TodayPanel) -> None:
        self.panel = panel
        #: What armed the card last: a view of the page, or the notes for a made tile.
        self.source: object | None = None

    def on(self) -> bool:
        """Settings' switch (decision 945), while the panel shows and no menu or popup is open."""
        return self.panel.cards_on() and self.panel.isVisible() and QApplication.activePopupWidget() is None

    def spot(self, source: QWidget, anchor: Callable[[], QRect | None], task_id: str, note: str = "") -> None:
        """The pointer rests on a task inside ``source``: its card, beside the panel, level with ``anchor``."""
        if not task_id or not self.on():
            if self.source is source:
                self.hide()
            return
        self.source = source
        self.panel.preview.show_for(lambda: self._across(anchor), task_id, self.panel.card_side(), note)

    def tile(self, notes: QWidget, task_id: str) -> None:
        """A made tile's name on the detail's notes, or none (``NotesPages._tile_hover``): its card, or what it armed goes."""
        if not task_id:
            self.left(notes)
            return
        self.spot(notes, notes.tile_rect, task_id)

    def left(self, w: object) -> None:
        if self.source is w:
            self.hide()

    def hide(self) -> None:
        self.source = None
        self.panel.preview.hide()

    def _across(self, anchor: Callable[[], QRect | None]) -> QRect | None:
        """The line ``anchor`` gives, across the whole panel, on the screen: where the card goes beside the panel."""
        line = anchor()
        if line is None or not self.panel.isVisible():
            return None
        g = self.panel.geometry()
        return QRect(g.x(), line.y(), g.width(), line.height())


class PanelDetail:
    """The detail's task page: a narrow ``TaskPane`` in ``lay``, wired to the panel and the browse window."""

    def __init__(self, panel: TodayPanel, lay: QVBoxLayout) -> None:
        self.panel, self.browse = panel, panel.browse
        #: The detail's page state: the task page's fields, kept as the browse window keeps its own across tasks.
        self.state = PageState()
        self.pane = TaskPane(page_css(), MARGIN, narrow=True)
        self.pane.setObjectName("tpDetailPage")
        self.pane.page_state = self.state
        self.cards = PanelCards(panel)
        self.pane.own_cards = self.cards
        #: The page wasn't drawn again while its notes had the caret: it is once they haven't.
        self._stale = False
        self._wire()
        self._keys_stay()
        lay.addWidget(self.pane, 1)
        self.browse.side_pane = self.pane  # one of the browse window's note_panes from now on
        # What a meeting's bar's Keep and Read it did is said under the panel's list, not on the browse window (5.292).
        self.pane.header.bar_slot.say = lambda words, error: panel.tell_state(words, None)

    def _wire(self) -> None:
        b, pane = self.browse, self.pane
        pane.wire_links(self.on_link, self.link_menu, lambda href: file_drag.href_mime(b.model(), b.ctx.data_root, href))
        for view in (*pane.views(), *pane.header.card.views()):
            view.task_cards = self.cards  # a task's link at rest: its card, beside the panel
        # Its folds, kept per task with the task page's: the same key, so a fold from either place is the one both use.
        pane.header.fold_changed.connect(lambda key, on: b._save_page_fold(key, on, pane))
        pane.history.toggled.connect(lambda key, on: b._save_page_fold(key, on, pane))
        b.wire_notes(pane, self.say, self.open_ref, back=False)
        # Its own, inside the panel: a link Ctrl+clicked on its notes, All notes' links, and a tile's circle and menu.
        pane.notes.open_link.disconnect()
        pane.notes.open_link.connect(self.on_link)
        pane.all_notes_link.disconnect()
        pane.all_notes_link.connect(self.on_link)
        pane.notes.tile_state.disconnect()
        pane.notes.tile_state.connect(self.state_menu)
        pane.notes.tile_menu.disconnect()
        pane.notes.tile_menu.connect(self.tile_menu)
        pane.notes.focus_changed.connect(self._notes_focus)
        pane.rename_topic = self.rename_topic  # Rename topic… in its All notes, said under the panel's list (release 5.260)
        pane.run_outline_menu = self._run  # its outline's menu keeps the panel wide while it's open, as its other menus do

    def _keys_stay(self) -> None:
        """The panel's keys stay the panel's while the page shows (decision 1040, as the page to read before it took none):
        the pane and what's on it take no keyboard from a click or Tab, but the notes and a box to type in. The format bar
        hands a click's keyboard to the notes, as on the task page."""
        notes = self.pane.notes
        self.pane.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.pane.header.bar_slot.takes_keys = False  # a meeting's bar, made later, takes none either (release 5.292)
        for w in self.pane.findChildren(QWidget):
            if w is notes or notes.isAncestorOf(w) or w.focusProxy() is not None or isinstance(w, QLineEdit):
                continue
            if isinstance(w, QTextEdit) and not w.isReadOnly():
                continue
            w.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    # ---- drawing ----
    def show(self, task_id: str, keep_scroll: bool = False) -> None:
        """Draw ``task_id``'s page: its parts on the detail's state at its narrow width, its folds as kept, its notes and
        This page or All notes. The same task's page, while its notes have the caret, only takes in what its notes page
        holds now; the rest is drawn once the caret leaves them."""
        b, pane = self.browse, self.pane
        pane.show()
        if pane.task_id == task_id and pane.notes.has_caret():
            b.load_notes(task_id, pane)
            self._stale = True
            return
        self._stale = False
        scroll = pane.verticalScrollBar().value() if keep_scroll and pane.task_id == task_id else 0
        st = self.state
        if pane.task_id != task_id:  # a meeting's notes unfolded, and All notes' window and page, are the task's own (5.140)
            st.meeting_open, st.notes_only, st.notes_weeks = "", "", all_notes.WEEKS
            st.notes_folded, st.inner_open = set(), set()
            st.every_change = False
        pages = b.pages()
        pane.header.work_log = lambda: pages.work_history(task_id, st)  # a project's In its work (release 5.222)
        pane.show_parts(pages.task_parts(task_id, st, pane.parts_width()), b._page_folds(task_id), False)
        meeting_bar.show(b, pane.header, task_id)  # a meeting's step waiting, under the facts, as on its page (release 5.292)
        b.load_notes(task_id, pane)
        b._show_notes_mode(task_id, pages, pane)
        pane.verticalScrollBar().setValue(scroll)
        if keep_scroll:
            QTimer.singleShot(0, lambda: pane.verticalScrollBar().setValue(scroll))

    def redraw(self, keep_scroll: bool = True) -> None:
        if self.pane.task_id:
            self.show(self.pane.task_id, keep_scroll)

    def leave(self) -> None:
        """The detail closed, or shows a note: the notes' last words saved, the page put away with no task in it."""
        pane = self.pane
        if pane.task_id:
            pane.notes.save_now()
        pane.task_id = None
        self._stale = False
        self.cards.hide()
        pane.hide()

    def _notes_focus(self, on: bool) -> None:
        if not on and self._stale and self.pane.task_id and self.pane.isVisible():
            QTimer.singleShot(0, lambda: self.redraw(True))

    def has_keyboard(self) -> bool:
        """Whether the page has the keyboard in the panel for typing: its notes, or a box on it (a checklist's)."""
        w = self.panel.focusWidget()
        if w is None or not self.pane.isVisible() or not self.pane.isAncestorOf(w):
            return False
        return isinstance(w, QLineEdit) or (isinstance(w, QTextEdit) and not w.isReadOnly())

    def takes_keyboard(self, child: QWidget | None) -> bool:
        """A click on the notes, which takes the keyboard for typing."""
        notes = self.pane.notes
        return child is not None and self.pane.isVisible() and (child is notes or notes.isAncestorOf(child))

    def text(self) -> str:
        """The page in words, as the tests read it."""
        return self.pane.text()

    def rename_topic(self, anchor: str) -> bool:
        """Rename topic… on a topic's row in its All notes' outline (release 5.260, decision 718), on its own state, said
        with Undo under the panel's list, as a file's Move is."""
        b, p = self.browse, self.panel
        host = file_menu.FileHost(do=lambda change: b._do(change, say=self.say), say_undo=p.tell_state,
                                  run_menu=self._run_only, top=p, say=self.say)
        held, p._menu_open = p._menu_open, True  # the panel kept wide while its preview is open, as while a menu is
        try:
            return rename_topic.run(b, host, self.pane.task_id, self.state, anchor, lambda: self.redraw(True))
        finally:
            p._menu_open = held

    # ---- what it says ----
    def say(self, text: str, error: bool = False) -> None:
        """Under the panel's list, as a state's change is said there."""
        self.panel.tell_state(text, None)

    # ---- its links ----
    def on_link(self, url: QUrl | str) -> None:
        href = url.toString() if isinstance(url, QUrl) else str(url)
        kind, _, rest = href.partition(":")
        task = self.pane.task_id
        if kind == "task":
            self.panel.follow(rest)
        elif kind == "state":
            self.state_menu(rest, QCursor.pos())
        elif kind in PAGE_LINKS and task:
            self._page_link(kind, rest)
        elif kind in ("allnotes", "notesgo"):
            self._all_notes_link(kind, rest)
        elif kind == "copyref" and task:  # a reference field's Copy, for the task shown here (the browse window's is its own)
            name = unquote(rest)
            value = self.browse.model().task(task).references.get(name, "")
            QGuiApplication.clipboard().setText(value)
            self.say(f"Copied {name} {value}.")
        elif kind == "goto" and ":" in rest and rest.split(":", 1)[0] == task:  # the Captures tab's On the notes page, here
            self._go_to_block(rest.split(":", 1)[1])
        else:
            if kind in BROWSE_PAGES or kind == "goto":
                self._browse_forward()
            self.browse.on_link(QUrl(href))

    def _page_link(self, kind: str, rest: str) -> None:
        """The page's own links, as ``page_commands.on_link`` has them, on the detail's state."""
        st, header = self.state, self.pane.header
        if kind == "meetrow":  # a meeting's row in Meetings, unfolded or folded (release 5.140, decision 607)
            st.meeting_open = "" if st.meeting_open == rest else rest
        elif kind in ("tab", "scope", "order"):
            setattr(st, kind, rest)
            if kind == "tab" and rest == "log":  # groups of the page since release 5.84, not tabs
                header.set_log_open(True, emit=True)
            elif kind == "tab" and rest == "files":
                header.groups["files"].set_open(True, emit=True)
        elif kind == "history":  # Show every change, and back (release 5.203, decision 902)
            if rest not in ("every", "updates"):
                return
            st.every_change = rest == "every"
        elif kind == "innerprojects":  # Include inner projects (release 5.222, decision 986)
            if rest not in ("on", "off"):
                return
            st.inner_projects = rest == "on"
        elif kind in ("chap", "more", "orig"):
            {"chap": st.chapters, "more": st.expanded, "orig": st.originals}[kind].symmetric_difference_update({rest})
        elif kind == "chapall":
            st.chapters = set(self.browse.model().tasks) if rest == "open" else set()
        elif kind == "fold":
            if rest not in FOLDS:
                return
            setattr(st, rest, not getattr(st, rest))
            if rest == "details":
                header.groups["details"].set_open(st.details, emit=True)
        self.redraw(keep_scroll=kind != "tab")

    def _all_notes_link(self, kind: str, rest: str) -> None:
        """All notes' links (release 5.140, decisions 603, 605 and 609), on the detail's state: Show earlier and Show
        everything, a page from its outline, a band's fold, an inner project's; and a double-click or Edit there, which shows
        the block's own page here, on This page, at the block."""
        st, pane, b = self.state, self.pane, self.browse
        if kind == "allnotes":
            if pane.task_id and b.meetings_link(rest, st, pane.task_id):  # a project's Meetings heading (release 5.266)
                pass
            elif rest.startswith("fold:"):
                st.notes_folded ^= {rest.removeprefix("fold:")}
            elif rest.startswith("inner:"):
                st.inner_open ^= {rest.removeprefix("inner:")}
            elif rest == "earlier":
                st.notes_weeks = st.notes_weeks + all_notes.WEEKS if st.notes_weeks else 0
            elif rest == "everything":
                st.notes_weeks = 0
            elif rest.startswith("only:"):
                st.notes_only = rest.removeprefix("only:")
            if pane.task_id:
                b.draw_all_notes(pane.task_id, keep_scroll=not rest.startswith("only:"), pane=pane)
            return
        task_id, _, capture_id = rest.partition(":")
        if task_id not in b.model().tasks:
            return
        folds = b._page_folds(task_id)
        if folds.get("all_notes"):  # its own page shows the lines (decision 605)
            folds["all_notes"] = False
            b.ctx.keep_state(f"page_folds:{task_id}", json.dumps(folds))
        if task_id == pane.task_id:
            pane.show_all_notes(None)
            b.load_notes(task_id, pane)
            pane.set_mode_switch(True, "page")
        else:
            self.panel.follow(task_id)
        if capture_id:
            self._go_to_block(capture_id)

    def _go_to_block(self, capture_id: str) -> None:
        """A capture's block on the page shown here, unfolded, with the caret on its caption."""
        pane = self.pane
        if pane.notes.go_to(capture_id, self.browse._refs_of(capture_id)):
            QTimer.singleShot(0, pane.scroll_to_caret)
        else:
            self.say(f"{capture_id} isn't on the notes page.")

    def open_ref(self, ref: str) -> None:
        """A task line's click on the notes: that task here; a capture's or a document's, the browse window's."""
        if ref in self.browse.model().tasks:
            self.panel.follow(ref)
            return
        if ref in self.browse.model().captures:
            self._browse_forward()
        self.browse.open_ref(ref)

    def _browse_forward(self) -> None:
        """The browse window shown, if it was hidden, and brought forward, for a link that shows one of its pages."""
        b = self.browse
        if not b.isVisible():
            b.show_browse()
        bring_to_front(b)

    # ---- its menus ----
    def state_menu(self, task_id: str, at: QPoint | None = None) -> None:
        """A circle's click on the page: the browse tool's state menu, at the pointer, said under the list. The panel stays
        wide while it's open."""
        p = self.panel
        p._menu_open = True
        try:
            self.browse.popup_state_menu(task_id, at if at is not None else QCursor.pos(), after=p.refresh, tell=p.tell_state, parent=p)
        finally:
            p._menu_open = False

    def tile_menu(self, task_id: str, at: QPoint) -> None:
        """A tile's right-click on the page, or a task's link's: the tile's menu (decision 573), as a row's is, its states
        said under the list."""
        p, b = self.panel, self.browse
        menu = tile_ui.tile_menu(b, task_id, p, state_pick=lambda to, branch: b.set_state(task_id, to, branch, p.refresh, p.tell_state))
        if menu is not None:
            self._run(menu, at)

    def link_menu(self, href: str, at: QPoint) -> bool:
        """A link's right-click on the page: a file's Remove and Move lines for the task shown here (release 5.242), or a
        task's link's or circle's tile menu. False for any other link, which keeps the page's own menu."""
        if self._file_menu(href, at):
            return True
        kind, _, rest = href.partition(":")
        if kind not in ("task", "state") or rest not in self.browse.model().tasks:
            return False
        self.tile_menu(rest, at)
        return True

    def _file_menu(self, href: str, at: QPoint) -> bool:
        """``file_menu.page_menu``'s lines, for the task shown here and the tasks its page gathers."""
        b, task_id = self.browse, self.pane.task_id
        m = b.model()
        if not task_id or task_id not in m.tasks:
            return False
        targets = file_edits.targets_for_href(m, href, m.scope_ids(task_id, self.state.scope, self.state.stop_at_projects))
        if not targets:
            return False
        menu = QMenu(self.panel)
        host = file_menu.FileHost(do=lambda change: b._do(change, say=self.say), say_undo=self.panel.tell_state,
                                  run_menu=self._run_only, top=self.panel, say=self.say)
        file_menu.add_lines(menu, b, host, targets, task_id)
        self._run(menu, at)
        return True

    def _run(self, menu: QMenu, at: QPoint) -> None:
        """A menu at ``at``, the panel kept wide while it's open, then drawn again."""
        try:
            self._run_only(menu, at)
        finally:
            menu.deleteLater()
        self.panel.refresh()

    def _run_only(self, menu: QMenu, at: QPoint) -> None:
        p = self.panel
        p._menu_open = True
        try:
            p.run_menu(menu, at)
        finally:
            p._menu_open = False
