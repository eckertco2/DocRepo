"""The work window's contents (release 5.152 as the workspace, the design workspace's ``docs/mods/workspace-view-plan.md``,
decisions 663 to 670, 678 to 687 and 698 to 702; since release 5.227, its ``docs/mods/work-window-plan.md``, decisions 965
to 968 and 1004 to 1008, in a window of its own, one per task, ``docrepo.ui.work_window``): the task laid out for doing
the work. The owner's word is **work window**; ``Workspace`` stays its name in the code (decision 970).

- **Work on it** (W) opens its work window from a selected task, a tile's right-click menu and the task page's bar; a
  double-click or Enter opens it as Settings' Open a task in says (release 5.174). Esc closes it; Task page brings the
  browse window forward at its page, the work window staying open (1007).
- **The head and the bar** (666): the task's name and facts, then Note, Update, Log progress…, New T-mail, Meeting notes,
  Find files and, while the task is on Today, Done for today, which keeps you here (687; however it was opened since
  release 5.227, decision 1154). Its end has a place for the agent buttons to come, which shows nothing until there's one.
  Picking a subtask makes the bar act on it, saying so (684).
- **The chain** (664, 686): the project down to this task, then its subtasks. A click on a parent reads its notes in the
  middle (668), a click on a subtask edits its notes in place (684); a double-click works on it.
- **The middle** (664, 678, 681, 683 and 701): the status card with the quick entry bar, the notes with the chain's
  outline, and Dates. Since release 5.202 (decisions 897 to 900) the notes open on the project's All notes, read only, this
  task's own blocks under a soft edge, a double-click on one writing there in place; the switch is Project · All notes ·
  This page, kept per task. **The pages** (since release 5.275, the design workspace's ``docs/mods/file-navigation-plan.md``,
  decisions 1317 to 1326, in place of 664's resources column): Notes · Files · Emails · Meetings · Decisions, a strip over
  the middle, Alt+1 to Alt+5 (``work_pages``); Files a table (``work_files``); Emails the conversations, the one opened as a
  tree read beside it (``work_emails``, release 5.277, decisions 1327 to 1332), where a ``conv:`` link anywhere in the
  window opens it; each page's own filter over what's gathered for the task picked, everything under it and every task
  above it (700). **At hand** at the right: the drop box, then the
  task picked's pinned files, the files opened lately, the newest emails and the latest meetings, a file's card on hover
  (``file_card``).
- **A meeting's bar** (since release 5.292, the design workspace's ``docs/mods/meeting-guide-plan.md``, MG14 and MG16):
  above the status card, for the meeting read in the middle, else the task picked when it's a meeting, as on the
  meeting's page (``meeting_bar.BarSlot``); found again when the work window becomes the active window
  (``meeting_bar.recheck``).

What's shown is ``docrepo.workspace``'s; the widgets are ``docrepo.ui.workspace_parts``. Notes are the task page's own:
the middle column is a ``TaskPane``, wired as the task page's is (``NotesPages.wire_notes``).

Since release 5.226 (decisions 969, 1004 and 1005) a ``Workspace`` takes the app's services from the browse window
(``self.browse``) and everything that belongs to the window it sits in from its host (``self.host``, a
``docrepo.ui.work_host.WorkHost``): its messages and Undo, its changes, its dialogs and menus, the task card, the task its
keys act on, and leaving it. Since release 5.227 that host is its work window's (``work_window.WindowHost``), and the
functions at the end open one (``open_workspace``) and reach them (``opened``, ``made``).
"""
from __future__ import annotations

import json
import sqlite3
import time
from bisect import bisect_left
from dataclasses import replace
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QCursor, QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QStackedWidget, QToolButton,
                               QVBoxLayout, QWidget)

from docrepo import all_notes, db, edits, file_list, meeting_rows, meetings, notes_page, pins, progress, task_tile, topics, waits
from docrepo import workspace as ws
from docrepo.dates import days_words, long_date, short, to_date
from docrepo.detail import PageState, esc, link, write_line_html
from docrepo.safe_fs import WriteRefused
from docrepo.save import CaptureDraft, SaveError, save_capture
from docrepo.tasks import TaskError
from docrepo.ui import decision_register, file_menu, meeting_bar, rename_topic, tokens
from docrepo.ui.icons import icon
from docrepo.ui.lists.notes_pages import grouped_outline
from docrepo.ui.progress_form import ProgressForm, guarded, said_after
from docrepo.ui.status_block import StatusBlock, StatusFacts
from docrepo.ui.style import page_css
from docrepo.ui.task_pane import AllNotesView, LineClick
from docrepo.ui.tree_view import HEAD_ROLE
from docrepo.ui.work_emails import EmailsPage
from docrepo.ui.work_files import FilesPage, first_row
from docrepo.ui.work_pages import KEYS, AtHandView, ListPage, PageTabs, ScopeLine, page_name
from docrepo.ui.workspace_parts import AT_HAND_WIDTH, ChainCard, ChainColumn, DatesView, WorkPane, status_line

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow
    from docrepo.ui.work_host import WorkHost

#: The command's name, on menus and the task page's bar.
WORK_ON_IT = "Work on it"
WORK_TIP = "Its work window: the chain of tasks above it, its notes and theirs, its dates, files, emails and meetings, to do the work (W)"


def command(href: str, words: str, tip: str = "") -> str:
    """A command in a label's rich text (the chain's New task, Show closed), in the second grey with no underline, as the
    pages' commands are since release 5.185 (the redesign's decision 844): a label's link is otherwise the accent."""
    title = f' title="{esc(tip)}"' if tip else ""
    return (f'<a href="{esc(href)}"{title} style="text-decoration: none">'
            f'<span style="color: {tokens.colour("text2")}">{esc(words)}</span></a>')


class _Title(QLabel):
    """The work window's title (release 5.227, decision 967): on one line wherever there's room for it, wrapping only when its
    window is narrower than the title and its facts, so a long title never widens the window. A wrapping label alone asks
    for about a quarter of 80 characters, which would wrap a short title beside empty space."""

    def sizeHint(self) -> QSize:
        m = self.contentsMargins()
        one_line = self.fontMetrics().horizontalAdvance(self.text()) + m.left() + m.right() + 2 * self.margin() + 2
        return QSize(one_line, self.heightForWidth(one_line))


class Workspace(QWidget):
    """A work window's contents (``opened``). ``here`` is its task; ``picked`` the task picked in the chain (``here`` until
    another is); ``meeting`` a meeting whose notes are read in the middle. ``browse`` gives it the app's services, ``host``
    what belongs to the window it sits in (release 5.226, decision 1004): since release 5.227, its own work window."""

    def __init__(self, browse: BrowseWindow, host: WorkHost) -> None:
        super().__init__(objectName="workspace")
        self.browse = browse
        self.host = host
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)  # its look is the token file's (release 5.185): no style sheet of its own
        self.here = ""
        self.picked = ""
        self.meeting = ""
        #: All notes' window, in the middle (release 5.140's own, kept for the workspace).
        self.state = PageState(order="new")
        #: The middle's notes (release 5.202, decision 900): "project", "all" or "page", kept per task (``ws.NOTES_KEY``).
        self.mode = ws.DEFAULT_NOTES
        #: Where a double-click on this task's own lines left the project's notes or All notes, for Alt+Left back (decision
        #: 899): the switch's place and the scroll.
        self.came_from_notes: tuple[str, int] | None = None
        #: A click on this task's own lines just wrote (release 5.269, CW9: decision 1308): when, and where the pointer was,
        #: so the rest of a double-click there is that click's, not a word picked on the page (``_eats_click``).
        self._wrote: tuple[float, QPoint] | None = None
        #: The height (global) the clicked line is kept at, and until when: the page's height settles as it's laid out (CW9).
        self._keep: tuple[int, float] | None = None
        #: The page shown in the middle (release 5.275, decision 1317): "notes" when it opens, kept while it's open.
        self.page = "notes"
        #: Where a link took the middle from, for Alt+Left (decision 1317): each (the page, the row's href, whether it read a
        #: meeting's notes in place), the last first.
        self.came_from_pages: list[tuple[str, str, bool]] = []
        #: What's gathered for the pages, read once a render: its key, Files' rows and the lists (``ws.work_lists``).
        self._gathered: tuple[tuple, list, dict] | None = None
        self.file_cards = None  # the window's file card (``file_card.FileCards``), made with its first drawing
        self.hand: file_list.AtHand | None = None  # At hand as last drawn
        self.show_earlier = False
        self.show_closed = False
        self.editing = ""
        #: The task Include inner projects was last read for (release 5.222): another in view folds the unfolded entries.
        self._inner_for: str | None = None
        self._rows: dict[str, ws.DateRow] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._build_head())
        lay.addWidget(self._build_bar())
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self.chain = ChainColumn()
        self.chain.picked.connect(self.pick)
        self.chain.opened.connect(self._work_on)
        self.chain.menu.connect(self._tile_menu)
        self.chain.state_clicked.connect(lambda task_id, at: self.host.state_menu(task_id, at))
        self.chain.link.connect(self.on_link)
        # A chain card's task's card on hover (release 5.218, the design workspace's docs/mods/card-and-now-plan.md, decision 942),
        # its window's own since release 5.227 (decision 1006).
        self.chain.hovered.connect(lambda card, on: (self.host.cards().widget(card, card.task_id) if on
                                                     else self.host.cards().left(card)))
        # The chain as a soft panel set in from the workspace's left, top and bottom (release 5.185, decision 859).
        chain_box = QVBoxLayout()
        chain_box.setContentsMargins(8, 8, 0, 8)
        chain_box.addWidget(self.chain)
        body.addLayout(chain_box)
        self._build_middle()
        body.addWidget(self._build_pages(), 1)
        body.addWidget(self._build_at_hand())
        lay.addLayout(body, 1)
        QShortcut(QKeySequence("Alt+Left"), self, context=Qt.ShortcutContext.WidgetWithChildrenShortcut, activated=self.back)
        for i, key in enumerate(KEYS, 1):  # the pages (decision 1317): Ctrl+1 is the notes' checklist key
            QShortcut(QKeySequence(f"Alt+{i}"), self, context=Qt.ShortcutContext.WidgetWithChildrenShortcut,
                      activated=lambda k=key: self.show_page(k))
        # Its window coming to the front finds each shown meeting's bar again (release 5.292, MG16).
        self._top = host.top()
        self._top.installEventFilter(self)

    # ---- building ----
    def _build_head(self) -> QWidget:
        head = QWidget(objectName="wsHead")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(14, 10, 16, 4)
        hl.setSpacing(12)
        names = QVBoxLayout()
        names.setSpacing(0)
        kicker = QLabel("Work window", objectName="wsKicker")  # the owner's word since release 5.227 (decision 970)
        kicker.setFont(tokens.ui_font(tokens.LABEL, semibold=True))
        self.title = _Title(objectName="pageTitle")
        self.title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.title.setWordWrap(True)  # a long title wraps rather than widening its window (release 5.227, decision 967)
        names.addWidget(kicker)
        names.addWidget(self.title)
        self.facts = QLabel(objectName="hint")
        self.facts.setTextFormat(Qt.TextFormat.RichText)
        self.facts.setWordWrap(True)  # as the title: the window's narrowest width is its bar's (release 5.227)
        self.facts.linkActivated.connect(self.on_link)
        self.page_button = QPushButton("Task page", objectName="subtle")
        self.page_button.setIcon(icon("open"))
        self.page_button.setToolTip("Its task page, in the browse window, which comes forward; this window stays open")
        self.page_button.clicked.connect(self.to_task_page)
        hl.addLayout(names)
        hl.addWidget(self.facts, 1, Qt.AlignmentFlag.AlignBottom)
        hl.addWidget(self.page_button, 0, Qt.AlignmentFlag.AlignVCenter)
        return head

    def _build_bar(self) -> QWidget:
        bar = QWidget(objectName="wsBar")
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.bar = QHBoxLayout(bar)
        self.bar.setContentsMargins(12, 2, 12, 6)
        self.bar.setSpacing(2)
        self.on_label = QLabel(objectName="wsOn")
        self.on_label.setFont(tokens.ui_font(tokens.CAPTION))
        self.on_label.hide()
        self.bar.addWidget(self.on_label)
        # Work on this, or Working on this pressed (release 5.177, the current task plan's decision 826): ``current_ui``'s.
        from docrepo.ui import current_ui

        self.current_button = current_ui.bar_toggle(self)
        self.bar.addWidget(self.current_button)
        self.buttons: dict[str, QPushButton] = {}
        b = self.browse
        for key, label, name, tip, do in (
                ("note", "Note", "note", "A note on its notes page (N)", lambda: b.open_capture(task=self.acting, mode="note")),
                ("update", "Update", "update", "Its state, latest update, dates and more (U)", lambda: b.open_capture(task=self.acting, mode="update")),
                ("progress", "Log progress…", "waiting", "A line of what you did, who you're waiting on and when to follow up",
                 lambda: b.ctx.log_progress(self.acting)),
                ("tmail", "New T-mail", "mail", "A new email in Outlook, tagged so its replies come back to the task. You write and send it.",
                 self._new_t_mail),
                ("meeting", "Discussion or meeting", "people", "Notes of a discussion or meeting on it, with its agenda beside them (M)",
                 lambda: b.open_capture(task=self.acting, meeting=True)),
                ("find", "Find files", "search", "Search, preview and open its files (O)", lambda: b.open_task_view(self.acting))):
            btn = QPushButton(label, objectName="subtle")
            btn.setIcon(icon(name))
            btn.setToolTip(tip)
            btn.clicked.connect(do)
            self.bar.addWidget(btn)
            self.buttons[key] = btn
            if key == "tmail":
                more = QToolButton(objectName="subtle")
                more.setIcon(icon("chevron-down"))
                more.setToolTip("More T-mails: Reply all to the latest email filed to the task, or Ask for an update")
                more.setAccessibleName("More T-mails")
                more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
                self._tmail_menu = QMenu(more)
                self._tmail_menu.aboutToShow.connect(self._fill_tmail_menu)
                more.setMenu(self._tmail_menu)
                self.bar.addWidget(more)
        line = QFrame(objectName="divider")
        line.setFrameShape(QFrame.Shape.VLine)
        self.bar.addWidget(line)
        done = QPushButton("Done for today", objectName="subtle")
        done.setIcon(icon("tick"))
        done.setToolTip("Off Today as done, where it's under Done for today; this window stays open")
        done.clicked.connect(self.done_for_today)
        self.bar.addWidget(done)
        self.buttons["done"] = done
        # The agent buttons' place (decision 666): at the bar's end, showing nothing until there's an agent button.
        self.agents = QFrame(objectName="wsAgents")
        QHBoxLayout(self.agents).setContentsMargins(4, 0, 4, 0)
        self.agents.hide()
        self.bar.addWidget(self.agents)
        self.bar.addStretch()
        more = QToolButton(objectName="iconOnly")
        more.setIcon(icon("more"))
        more.setAccessibleName("More")
        more.setToolTip("More: the task page, Edit task, a handover folder, Add to and its folder")
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._more = QMenu(more)
        self._more.aboutToShow.connect(self._fill_more)
        more.setMenu(self._more)
        self.bar.addWidget(more)
        return bar

    def _build_middle(self) -> QWidget:
        css = page_css()
        self.pane = WorkPane(css, 22)
        b = self.browse
        b.wire_notes(self.pane, self.host.say, lambda ref: self.from_browse(lambda: b.open_ref(ref)), back=False)  # its window's line (5.226)
        # A link Ctrl+clicked on its notes: its own links first, as a click on one in All notes (release 5.227).
        self.pane.notes.open_link.disconnect()
        self.pane.notes.open_link.connect(self.on_link)
        # This page or All notes, All notes' links and the outline's places are the workspace's own (683).
        self.pane.notes_mode.disconnect()
        self.pane.notes_mode.connect(self.set_mode)
        self.pane.notes_group.disconnect()  # All notes' Group strip (release 5.157), kept as the task page keeps it
        self.pane.notes_group.connect(self.set_group)
        self.pane.inner_toggled.connect(self.set_inner)  # Include inner projects (release 5.222, decision 986)
        self.pane.all_notes_link.disconnect()
        self.pane.all_notes_link.connect(self.on_link)
        self.pane.all_view.anchorClicked.connect(lambda url: self.on_link(url.toString()))
        self.pane.rename_topic = self.rename_topic  # Rename topic… in its All notes, on its own line (release 5.260)
        self.pane.place_picked.connect(self.go_place)
        self.pane.banner_link.connect(self.on_link)
        self.pane.notes.viewport().installEventFilter(self)  # the rest of a double-click whose click wrote (release 5.269)
        self.pane.verticalScrollBar().rangeChanged.connect(self._range_changed)  # the clicked line kept as the page settles
        # The status block with its quick entry bar: the task page's block (release 5.229, decision 1014), its History kept
        # per task with the page's.
        self.card = StatusBlock(css, entry=True)
        self.card.link.connect(self.on_link)
        self.card.log_toggled.connect(self._history_folded)
        self.card.entered.connect(self.quick_entry)
        self.card.state_clicked.connect(lambda at: self.host.state_menu(self.acting, at))
        self.card.later_clicked.connect(self._later)
        self.card.add_clicked.connect(lambda: b.add_to_today(self.acting, say=self.host.say))  # said on its window's line
        # Release 5.175 (decision 764): More opens the card into Log progress's form, its line the card's box.
        self.card_form = ProgressForm(b.ctx, self.card, line=self.card.box)
        self.card.place_form(self.card_form)
        self.card_form.submit.connect(lambda: self.quick_entry(self.card.box.text(), False))
        self.card_form.changed.connect(lambda: self.card_form.render(self.browse.model()))
        self.card.more_toggled.connect(self._card_more)
        self.pane.card_slot.layout().addWidget(self.card)
        # A meeting's bar above the status card (release 5.292, the design workspace's docs/mods/meeting-guide-plan.md,
        # MG14), on the card's edges: for the meeting in view (``_draw_meeting_bar``), hidden while there's none.
        edge = self.pane.card_slot.layout().contentsMargins()
        self.bar_slot = meeting_bar.BarSlot((edge.left(), 14, edge.right(), 0))
        self.bar_slot.say = lambda words, error: self.host.say(words, error=error)  # Keep's words on its own line
        inner = self.pane.widget().layout()
        inner.insertWidget(inner.indexOf(self.pane.card_slot), self.bar_slot)
        self.dates = DatesView()
        self.dates.day_clicked.connect(self._edit_day)
        self.dates.day_typed.connect(self._day_typed)
        self.dates.day_left.connect(self._day_left)
        self.dates.row_menu.connect(self._date_menu)
        self.dates.earlier.connect(self._toggle_earlier)
        self.dates.add.connect(self._add_date)
        self.dates.link.connect(self.on_link)
        self.pane.dates_slot.layout().addWidget(self.dates)
        return self.pane

    def _build_pages(self) -> QWidget:
        """The middle (decision 1317): the pages' strip with the scope at its end, over the pages, Notes the work pane."""
        box = QWidget(objectName="wsPages")
        box.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        bl = QVBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(0)
        strip = QWidget(objectName="wsStrip")
        strip.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        sl = QHBoxLayout(strip)
        sl.setContentsMargins(12, 8, 12, 8)
        sl.setSpacing(12)
        self.tabs = PageTabs()
        self.tabs.picked.connect(self.show_page)
        self.scope = ScopeLine()  # what's gathered, and Back to this task (moved from Resources' top)
        self.scope.linked.connect(self.on_link)
        sl.addWidget(self.tabs)
        sl.addWidget(self.scope, 1)
        bl.addWidget(strip)
        self.stack = QStackedWidget()
        self.files = FilesPage(self)
        self.emails = EmailsPage(self)  # a conversation as a tree (release 5.277, decisions 1327 to 1332)
        self.meetings_page = ListPage("meetings", "Filter meetings", "No meetings yet.")
        self.decisions = ListPage("decisions", "Filter decisions", "No decisions yet.")
        self.pages_by_key = {"notes": self.pane, "files": self.files, "emails": self.emails, "meetings": self.meetings_page,
                             "decisions": self.decisions}
        for key in KEYS:
            self.stack.addWidget(self.pages_by_key[key])
        for key, page in (("meetings", self.meetings_page), ("decisions", self.decisions)):
            page.opened.connect(lambda href, k=key: self._list_opened(k, href))
            page.link.connect(self.on_link)
        self.emails.link.connect(self.on_link)
        bl.addWidget(self.stack, 1)
        return box

    def _build_at_hand(self) -> QWidget:
        """At hand (decision 1325): the drop box (release 5.205), then the task picked's pinned files, the files opened
        lately, the newest emails and the latest meetings."""
        box = QWidget(objectName="wsAtHand")
        box.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        box.setFixedWidth(AT_HAND_WIDTH)
        bl = QVBoxLayout(box)
        bl.setContentsMargins(12, 12, 6, 0)
        bl.setSpacing(6)
        cap = QLabel("At hand", objectName="wsCaption")
        cap.setFont(tokens.ui_font(tokens.LABEL, semibold=True))
        self.at_hand = AtHandView()
        self.at_hand.anchorClicked.connect(lambda url: self.on_link(url.toString()))
        self.at_hand.link_menu = self._at_hand_menu  # a file's row has Files' menu
        # A file drags out as a copy, marked as this work window's (release 5.243, decision 1081).
        self.at_hand.drag_out = self._at_hand_drag
        # The drop box (release 5.205, decision 910): a file, a link or an email, into the pinned window.
        from docrepo.ui.workspace_drop import DropBox

        self.drop_box = DropBox(box)
        self.drop_box.dropped.connect(self._dropped)
        self.drop_box.ignore = self._drag_key  # not its own pages' drags, so a slip of the hand adds nothing (1081)
        for w in (self.drop_box, cap):
            bl.addWidget(w)
        bl.addWidget(self.at_hand, 1)
        return box

    def _drag_key(self) -> str:
        """DocRepo's mark on a drag out of this work window's Files or At hand (release 5.243, decision 1081)."""
        return f"workspace:{self.here}"

    # ---- what's where ----
    @property
    def acting(self) -> str:
        """The task the bar and the quick entry act on: the task picked when it's this task or one under it (684), else this
        task (a parent picked is read only, 668)."""
        m = self.browse.model()
        if self.picked and self.picked in m.tasks and (self.picked == self.here or self.picked in ws.under(m, self.here)):
            return self.picked
        return self.here

    def reading(self) -> str:
        """The page read in place: a meeting's, or a parent's picked in the chain; "" while a page is edited."""
        if self.meeting:
            return self.meeting
        m = self.browse.model()
        return self.picked if self.picked and self.picked != self.here and self.picked in ws.above(m, self.here) else ""

    def notes_shown(self, m) -> tuple[str, str]:
        """The middle's notes (release 5.202, decision 900): where the switch is ("project", "all" or "page") and whose
        page or All notes it is. While a parent, a subtask or a meeting is picked the switch isn't there: "page"."""
        if self.picked != self.here or self.meeting:
            return "page", self.acting
        mode = ws.notes_mode(self.mode, ws.notes_modes(m, self.here))
        return mode, ws.project_of(m, self.here) if mode == "project" else self.here

    # ---- drawing ----
    def render(self) -> None:
        """Draw it all again from the model, keeping what's typed, the scroll and what's picked."""
        b = self.browse
        m = b.model()
        if self.here not in m.tasks or m.task(self.here).discarded:  # its window closes, saying why (release 5.227, decision 1008)
            title = m.task(self.here).title if self.here in m.tasks else self.here
            self.host.leave(f"{title}'s work window closed: the task was discarded.")
            return
        if self.picked not in m.tasks or m.task(self.picked).discarded:
            self.picked = self.here
        if self.meeting and self.meeting not in m.tasks:
            self.meeting = ""
        self._read_inner(m)
        self.host.acting(self.acting)  # the window's keys act on it (release 5.152; through the host since 5.226)
        from docrepo.ui import current_ui

        current_ui.sync_toggle(self)  # Work on this, or Working on this, for the task acted on (release 5.177)
        pages = b.pages()
        today = b.today()
        self._draw_head(m)
        self._draw_bar(m, today)
        self._draw_chain(m, pages, today)
        self._draw_middle(m, pages, today)
        self._draw_meeting_bar(m)
        self._gathered = None
        self.draw_pages()

    def _read_inner(self, m) -> None:
        """Include inner projects for the task in view, the one picked (release 5.222, decision 986): as the owner left it
        for that task (``ws.INNER_KEY``), and on only where the tick is offered, so a tick left on for a task with no
        project below any longer gathers as off. Another task in view folds the projects inside unfolded for the last."""
        t = self.picked
        self.state.inner_projects = (ws.inner_shown(m, self.here, t)
                                     and db.get_state(self.browse.conn, ws.INNER_KEY + t) == "1")
        if t != self._inner_for:
            self._inner_for = t
            self.state.inner_open = set()

    def _draw_head(self, m) -> None:
        t = m.task(self.here)
        self.title.setText(t.title)
        self.title.setToolTip(t.id)
        today = self.browse.today()
        # The state opens its menu; in the text's colour, as a label's link would be the accent (release 5.185).
        parts = [f'<a href="state:{t.id}" style="text-decoration: none"><span style="color: {tokens.colour("text")}">{esc(t.state)}</span></a>']
        if t.due:
            parts.append(f"Due {esc(long_date(to_date(t.due), today))}, {esc(days_words(to_date(t.due), today))}")
        people = [m.person_name(p) for p in dict.fromkeys([*t.leads, *t.assignees])]
        if people:
            parts.append(esc(", ".join(people)))
        self.facts.setText(" &nbsp;·&nbsp; ".join(parts))

    def _draw_bar(self, m, today) -> None:
        acting = self.acting
        on = acting != self.here
        self.on_label.setText(f"↳ On {m.task(acting).title}" if on else "")
        self.on_label.setToolTip("The bar and the quick entry act on the subtask whose notes are being edited; Alt+Left comes back to this task's")
        self.on_label.setVisible(on)
        t = m.task(acting)
        closed = t.state == "Closed"
        self.buttons["progress"].setEnabled(not closed)
        self.buttons["meeting"].setVisible(True)
        # Whenever its task is on Today, however the window was opened (release 5.227, decision 1154: 1007 retires from_today).
        self.buttons["done"].setVisible(ws.today_item(m, self.here) is not None)

    def _draw_chain(self, m, pages, today) -> None:
        col = self.chain
        col.clear()
        col.previewed = self.host.cards().on()  # its tiles' tooltips are the card's while it's on (release 5.218)
        c = ws.chain(m, self.here)
        marks = task_tile.marks(m, today)
        col.add_caption("Up the chain")
        for n, path in enumerate(c.paths):
            if c.caption(n):
                col.add_caption(c.caption(n))
            for depth, tid in enumerate(path):
                t = m.task(tid)
                since = pages.status_since(t)
                card = ChainCard(task_tile.tile(m, tid, today, marks, hide=("today",)),
                                 status=status_line(t.current_status, short(to_date(since), today) if since else ""),
                                 picked=tid == self.picked and not self.meeting)
                col.add_card(card, depth)
        if c.caption(len(c.paths)):
            col.add_caption(c.caption(len(c.paths)))
        w = waits.current(m, self.here)
        here = ChainCard(task_tile.tile(m, self.here, today, marks, hide=("today", "wait")), this=True,
                         note=waits.words(m, w, today) if w is not None else "", picked=self.picked == self.here and not self.meeting)
        col.add_card(here, max(len(p) for p in c.paths) if c.paths else 0)
        kids = ws.subtasks(m, self.here)
        open_n = sum(1 for k in kids if m.task(k).state != "Closed")
        if kids or m.task(self.here).state != "Closed":
            col.add_caption("Subtasks", command(f"new:{self.here}", "New task", "A new task under this one (T)"),
                            count=f"{open_n} of {len(kids)} open" if kids else "")
        closed = [k for k in kids if m.task(k).state == "Closed"]
        for k in kids:
            if m.task(k).state == "Closed" and not self.show_closed:
                continue
            col.add_card(ChainCard(task_tile.tile(m, k, today, marks), picked=k == self.picked and not self.meeting, compact=True))
        if closed:
            col.add_link(command("wsclosed:", "Hide closed" if self.show_closed else f"Show {len(closed)} closed"))
        col.finish()

    def _card_facts(self, m, pages, task_id: str, today) -> StatusFacts:
        """The status block's facts for the task picked: the task page's (decision 1014), its History open or folded as its
        page keeps it, and the quick entry bar's, for the task being edited."""
        t = m.task(task_id)
        name, when, age, body = pages.status_parts(t, acts=False)  # its commands are the card's buttons (release 5.185)
        wait, wait_tip, late = pages.wait_parts(t)
        log_html, changes = pages.history_log(task_id, self.state)  # the owner's updates (release 5.203, decisions 901 and 921)
        # A project's In its work (release 5.222, decision 987), read when the History opens.
        work = (lambda: pages.work_history(task_id, self.state)) if pages.has_work_history(task_id) else None
        whose = "" if task_id == self.here else (
            f'<a href="wspick:{esc(task_id)}" style="text-decoration: none"><span style="color: {tokens.colour("text")}">{esc(t.title)}</span></a> ·')
        editable = task_id == self.acting and not t.discarded
        on_today = ws.today_item(m, task_id) is not None
        done = ws.done_today(m, task_id, today)
        return StatusFacts(whose=whose, name=name, when=when, when_tip=f"The latest update was written {age}" if age else "",
                           wait=wait, wait_tip=wait_tip, late=bool(late),
                           body=body, actions=pages.status_actions(t) if editable else [],
                           history=True, log=log_html, changes=changes, work=work,
                           log_open=bool(self.browse._page_folds(task_id).get("status_log")),  # kept with its page's (decision 1014)
                           entry=editable, title=t.title, state=t.state, later=on_today and not done, add=not on_today and not done)

    def _history_folded(self, on: bool) -> None:
        """The History opened or folded in this window's status block: kept for the task it shows, with its page's folds
        (decision 1014: the task page's rule), so the block opens as the owner left it there and here."""
        folds = self.browse._page_folds(self.picked)
        folds["status_log"] = on
        self.browse.ctx.keep_state(f"page_folds:{self.picked}", json.dumps(folds))

    def _draw_middle(self, m, pages, today) -> None:
        pane = self.pane
        reading = self.reading()
        acting = self.acting
        if self.meeting:
            mt = m.task(self.meeting)
            said = ws.meeting_words(pages, self.meeting, self.picked) or ws.meeting_words(pages, self.meeting, self.here)
            day = meeting_rows.rows(m, self.picked)
            when = next((r.day for r in day if r.meeting == self.meeting), "")
            self.card.show_facts(StatusFacts(whose=f"{esc(meetings.name_without_day(mt.title, when))} ·", name="Meeting",  # its day once (5.216)
                                             when=short(to_date(when), today) if when else "",
                                             body=f'<p class="stext">{esc(said) or "Its notes, read here."}</p>'))  # no History
        else:
            self.card.show_facts(self._card_facts(m, pages, self.picked, today))
            self._card_follows(m)
        # The heading's words, the switch and the banner: Project · All notes · This page (release 5.202, decision 900).
        mode, whose = self.notes_shown(m)
        self.state.notes_group = self.browse.notes_group_of(whose)
        self.state.notes_acting = acting  # its own blocks under a soft edge in All notes (decision 899)
        # A click on them writes there, and Enter at the page's end (release 5.269, CW9 and CW11: decisions 1308 and 1310).
        pane.all_view.writes_for = acting if mode in ("project", "all") else ""
        modes = ws.notes_modes(m, self.here)
        switch = self.picked == self.here and not self.meeting and len(modes) > 1  # a lone task has This page alone
        # Include inner projects (5.222), for the task in view: a parent picked in the chain has its own.
        inner = self.state.inner_projects if ws.inner_shown(m, self.here, self.picked) else None
        pane.set_work_switch(switch, mode, "all" in modes, self.state.notes_group, inner)
        if self.meeting:
            pane.of_label.setText(f"of {m.task(self.meeting).title}, read only")
            # the page the meeting was opened from: never Notes, which a conversation opened from its notes comes back to
            came = next((p for p, _h, _r in reversed(self.came_from_pages) if p != "notes"), "")
            back = f"Back to {page_name(came)}" if came else "Back to this task's notes"
            pane.set_banner(ws.banner_html(f"<b>{esc(m.task(self.meeting).title)}</b>: its notes, read only.", back=back,
                                           extra=link(f"task:{self.meeting}", "Open its notes", "Its own page, where they're edited")))
        elif reading:
            pane.of_label.setText(f"of {m.task(reading).title}, read only")
            pane.set_banner(ws.banner_html(f"↑ <b>{esc(m.task(reading).title)}</b>, above this task: its notes, read only."))
        elif acting != self.here:
            pane.of_label.setText(f"of {m.task(acting).title}")
            pane.set_banner(ws.banner_html(f"↳ <b>{esc(m.task(acting).title)}</b>, under this task: you're editing its notes here."))
        elif mode == "page" and self.came_from_notes is not None:  # a double-click on its own lines (decision 899)
            pane.of_label.setText("")
            pane.set_banner(ws.banner_html(f"<b>{esc(m.task(acting).title)}</b>: its notes, to write in here.",
                                           back=f"Back to {notes_name(self.came_from_notes[0])}"))
        else:
            pane.of_label.setText(f"of {m.task(whose).title}" if whose != self.here else "")
            pane.set_banner("")
        # The notes: read in place, the project's or this task's All notes, or the page being edited, each with an outline.
        pages_in = ws.outline_pages(m, self.here, acting if acting != self.here else None, self.state.stop_at_projects)
        if self.meeting and self.meeting not in pages_in:
            pages_in.append(self.meeting)
        if reading:
            html, places = ws.read_html(pages, reading)
            self._show_html(m, pages_in, reading, html, [("anchor", p.anchor, p.level, p.day, p.text) for p in places])
        elif mode in ("project", "all"):
            self._show_all_notes(m, pages, [] if mode == "project" else pages_in, whose, today)
        else:
            if pane.all_mode:
                pane.show_all_notes(None)
            self._frame_outline(m, pages_in, acting)
            self.browse.load_notes(acting, pane)
        # Dates.
        rows = ws.dates(m, self.picked, today, self.state.stop_at_projects)
        self._rows = {r.key: r for r in rows}
        if self.editing not in self._rows:
            self.editing = ""
        whose = "of this task, its parents and its subtasks" if self.picked == self.here else f"of {m.task(self.picked).title}, above it and under it"
        self.dates.show_rows(rows, today, show_earlier=self.show_earlier, editing=self.editing, words=whose,
                             cell=lambda r: self._date_cell(m, r), shown_when=lambda r: long_date(r.day, today))
        self.dates.add_button.setVisible(not reading and m.task(acting).state != "Closed")
        if self.dates.box is not None:
            QTimer.singleShot(0, lambda: self.dates.box.setFocus() if self.dates.box is not None else None)

    def _draw_meeting_bar(self, m) -> None:
        """A meeting's bar above the status card (release 5.292, MG14): the step waiting on the owner for the meeting in
        view, the one read in the middle when there is one, else the task picked when it's a meeting; none for any other
        task. Its buttons are the bar's own, as on the meeting's page."""
        shown = self.meeting or self.picked
        t = m.tasks.get(shown)
        if t is not None and t.meeting and not t.discarded:
            self.bar_slot.fill(self.browse, shown)
        else:
            self.bar_slot.clear()

    def rename_topic(self, anchor: str) -> bool:
        """Rename topic… on a topic's row in the All notes in the middle (release 5.260, decision 718): the project's or this
        task's, whichever it shows, on the window's state; said with Undo on its own line. Its ``do`` draws it again."""
        _mode, whose = self.notes_shown(self.browse.model())
        return rename_topic.run(self.browse, file_menu.of_work_host(self.host), whose, self.state, anchor)

    def _show_all_notes(self, m, pages, pages_in: list[str], whose: str, today) -> None:
        """A task's All notes in the middle, read only, in its kept grouping: the project's (release 5.202, decision 897),
        whose outline is only what All notes gives it, else hidden (900); or this task's, the chain's pages round it (683)."""
        counts = None
        pages = self.browse.meetings_ready(whose, self.state, pages)  # a project's Meetings heading (release 5.266)
        if self.state.notes_group != "day":  # By meeting or By topic (release 5.157)
            html, g = pages.grouped_notes(whose, self.state)
            html = self._with_write_line(m, html, whose, g)  # release 5.269 (CW10)
            entries, targets, counts = grouped_outline(m, g, today, self.state.notes_folded)
            places = [(*target, level + 1, quiet, words) for target, (_n, level, quiet, words) in zip(targets, entries, strict=True)]
        else:
            html, an = pages.all_notes(whose, self.state)
            html = self._with_write_line(m, html, whose)  # release 5.269 (CW10)
            places = [("anchor", f"day:{day.isoformat()}", 2, True, notes_page.day_title(day)) for day, _blocks in an.days]
            if an.inner and not an.only:  # each inner project's folded entry, after the days (release 5.222, decision 986)
                places.append(("anchor", "inner", 2, True, "Projects inside"))
                places += [("anchor", topics.inner_anchor(x), 3, False, m.task(x).title) for x in an.inner]
        if pages_in:
            self._show_html(m, pages_in, whose, html, places, counts)
            return
        # The project's: the outline is what All notes gives it (its bands and topics, or its days), and Dates; else hidden.
        entries, targets, shown_counts = [], [], {}
        for n, (kind, anchor, level, day, text) in enumerate(places):
            if counts and n in counts:
                shown_counts[len(targets)] = counts[n]
            entries.append((len(targets), max(1, level - 1), day, text))
            targets.append((kind, anchor))
        if entries:
            entries.append((len(targets), 1, False, "Dates"))
            targets.append(("dates",))
        self.pane.show_all_notes(html, entries, targets, -1, shown_counts)

    def _with_write_line(self, m, html: str, whose: str, g: topics.Grouped | None = None) -> str:
        """All notes with the write line for the acting task (release 5.269, CW10: decision 1309, ``detail.write_line_html``).
        By day (``g`` None), after the last day's lines, before Projects inside: the end of the notes, the newest being last.
        By meeting and By topic, at the end of the acting task's band (``topics.home_band``: a meeting's page is in its home
        task's), before the next band or inner project; at the end of All notes when its lines aren't in view (its band
        folded, or no band with anything in it)."""
        acting = self.acting
        line = write_line_html(acting, m.task(acting).title)
        if g is None:
            return _put_before(html, "inner", line)
        scope, bands = topics.band_tasks(m, whose, self.state.stop_at_projects)
        home = topics.home_band(m, acting, set(bands), set(scope), whose)
        places = g.places()
        n = next((i for i, x in enumerate(places) if isinstance(x, topics.Band) and x.task == home), None)
        if n is None or home in self.state.notes_folded or n + 1 == len(places):
            return html + line
        after = places[n + 1]
        nxt = topics.band_anchor(after.task) if isinstance(after, topics.Band) else topics.inner_anchor(after)
        return _put_before(html, nxt, line, start=html.find(f'<a name="{esc(topics.band_anchor(home))}">'))

    def _date_cell(self, m, row: ws.DateRow) -> str:
        """A date's words: a task's own date (its Due, its Reminder, a meeting) is its title, marked ↑ when it's above the
        task picked and ↳ when it's under; anything else (a key date, a follow-up) is its words with whose it is."""
        title = m.task(row.task).title
        if row.words != title:
            return esc(row.words) + ws.whose_chip(m, row.task, self.picked, [])
        if row.task == self.picked:
            return esc(title)
        arrow = "↑" if row.task in ws.above(m, self.picked) else "↳"
        return f'<a href="wspick:{esc(row.task)}" style="text-decoration: none"><span style="color: {tokens.colour("text2")}">{arrow}</span> {esc(title)}</a>'

    def _outline_parts(self, m, pages_in: list[str], shown: str) -> tuple[list, list]:
        """The outline's entries before and after the page shown (``shown``), as (place, level, day, words). Only the notes
        (release 5.201, decision 892), it names no days."""
        before, after, seen = [], [], False
        quiet = not self.browse.notes_show_added()
        for p in pages_in:
            if p == shown:
                seen = True
                continue
            for e in ws.page_entries(m, p):
                if quiet and e.day:
                    continue
                (after if seen else before).append((("page", e.page, e.heading), e.level, e.day, e.text))
        after.append((("dates",), 1, False, "Dates"))
        return before, after

    def _frame_outline(self, m, pages_in: list[str], acting: str) -> None:
        before, after = self._outline_parts(m, pages_in, acting)
        places: dict[int, tuple] = {}
        n = -2

        def number(items):
            nonlocal n
            out = []
            for place, level, day, text in items:
                places[n] = place
                out.append((n, level, day, text))
                n -= 1
            return out

        b = number(before)
        title = number([(("top",), 1, False, m.task(acting).title)])[0]
        a = number(after)
        self.pane.places = places
        self.pane.outline.set_frame(b, title, a)

    def _show_html(self, m, pages_in: list[str], shown: str, html: str, places: list[tuple], counts: dict[int, int] | None = None) -> None:
        """Notes read in place or All notes in the middle, with the chain's outline round its ``places`` ((kind, key,
        level, day, words): an anchor, or since release 5.157 a band, whose click folds it); ``counts`` by place."""
        before, after = self._outline_parts(m, pages_in, shown)
        entries, targets, shown_counts = [], [], {}
        for place, level, day, text in before:
            entries.append((len(targets), level, day, text))
            targets.append(place)
        current = len(targets)
        entries.append((len(targets), 1, False, m.task(shown).title))
        targets.append(("top",))
        for n, (kind, anchor, level, day, text) in enumerate(places):
            if counts and n in counts:
                shown_counts[len(targets)] = counts[n]
            entries.append((len(targets), level, day, text))
            targets.append((kind, anchor))
        for place, level, day, text in after:
            entries.append((len(targets), level, day, text))
            targets.append(place)
        self.pane.show_all_notes(html, entries, targets, current, shown_counts)

    # ---- the pages and At hand (release 5.275, decisions 1317 to 1326) ----
    def scope_ids(self) -> list[str]:
        """The tasks gathered for the task picked (700), with the stop at a project below (release 5.222)."""
        m = self.browse.model()
        return ws.resource_order(m, self.picked or self.here, self.state.stop_at_projects)

    def gathered(self) -> tuple[list[file_list.FileRow], dict[str, list[ws.Row]]]:
        """Files' rows and the lists for the task picked, read once until the model or what's picked changes."""
        b = self.browse
        m = b.model()
        stop = self.state.stop_at_projects  # a project below stops it, unless Include inner projects (release 5.222)
        key = (id(m), self.picked, stop)
        if self._gathered is None or self._gathered[0] != key:
            pages = b.pages()
            rows = file_list.rows(pages, self.picked, stop, pins.last_uses(b.conn))
            self._gathered = (key, rows, ws.work_lists(pages, self.picked, stop))
        return self._gathered[1], self._gathered[2]

    def draw_pages(self) -> None:
        """The strip's counts and scope, each page's rows, and At hand."""
        b = self.browse
        m = b.model()
        if self.here not in m.tasks:
            return
        self._cards()
        rows, lists = self.gathered()
        stop = self.state.stop_at_projects
        self.scope.say(ws.scope_words(m, self.here, self.picked, stop), *(("wsback:", "Back to this task", "Alt+Left")
                                                                           if self.picked != self.here else ()))
        meetings_rows = lists["summary"] + lists["meetings"]
        self.tabs.set_counts({"files": len(rows), "emails": len(lists["emails"]), "meetings": len(meetings_rows),
                              "decisions": len(lists["decisions"])})
        pages = b.pages()
        self.files.show(rows, pages)
        picked_meeting = bool(self.picked in m.tasks and m.tasks[self.picked].meeting)
        self.emails.show_rows(lists["emails"], pages, self.picked, ws.page_commands(self.picked, "emails"))
        self.meetings_page.show_rows(meetings_rows, m, self.picked, ws.page_commands(self.picked, "meetings", picked_meeting))
        self.decisions.show_rows(lists["decisions"], m, self.picked, ws.page_commands(self.picked, "decisions"))
        hand = self.hand = file_list.at_hand(rows, pages, self.picked, lists["emails"], lists["meetings"])
        fm = self.at_hand.fontMetrics()
        room = AT_HAND_WIDTH - 110  # less the mark, the day and the column's margins

        def fit(name: str) -> str:
            return fm.elidedText(name, Qt.TextElideMode.ElideRight, room)

        bar = self.at_hand.verticalScrollBar()
        y = bar.value()
        self.at_hand.setHtml(ws.at_hand_html(hand.groups, fit))
        QTimer.singleShot(0, bar, lambda: bar.setValue(y))

    def show_page(self, key: str) -> None:
        """Alt+1 to Alt+5, or a tab: that page in the middle (decision 1317), the keyboard on it."""
        if key not in self.pages_by_key:
            return
        if key != "notes":
            self.pane.notes.save_now()
        self.page = key
        self.stack.setCurrentWidget(self.pages_by_key[key])
        self.tabs.set_current(key)
        if key == "emails":
            self.emails.focus_rows()
        elif key != "notes":
            tree = self.pages_by_key[key].tree
            tree.setFocus(Qt.FocusReason.ShortcutFocusReason)
            # the row the keyboard's on is chosen, so it's drawn as chosen: a current row left unchosen is drawn by Windows' own
            # style, in its grey
            item = tree.currentItem()
            if item is None or item.data(0, HEAD_ROLE) is not None:
                item = first_row(tree)
            if item is not None and not item.isSelected():
                tree.setCurrentItem(item)

    def find(self) -> None:
        """Ctrl+F: the page shown's filter box; on Notes, Files' (the page with the most to filter)."""
        page = self.pages_by_key.get(self.page)
        if not hasattr(page, "filter"):
            self.show_page("files")
            page = self.files
        page.filter.setFocus(Qt.FocusReason.ShortcutFocusReason)
        page.filter.selectAll()

    def _list_opened(self, page: str, href: str) -> None:
        """A row of Emails, Meetings or Decisions clicked or Entered: a meeting's notes on the Notes page, Alt+Left coming
        back to this page and row (decision 1317); the rest as their links go."""
        if href.startswith("wsmeet:"):
            self.came_from_pages[:] = [(page, href, True)]  # the last place left is the one Alt+Left goes back to
            self.on_link(href)
            self.show_page("notes")
            return
        self.on_link(href)

    def open_conversation(self, conversation_id: str) -> None:
        """A ``conv:`` link, from At hand, the notes or anywhere in the window (decision 1327): Emails with the
        conversation opened and its newest email chosen; Alt+Left goes back to the page it came from."""
        if self.page == "notes":
            self.pane.notes.save_now()
        came = self.page
        if not self.emails.open_conversation(conversation_id):
            self.host.say("That conversation isn't here any more: the captures of its emails were discarded.", True)
            return
        if came != "emails":
            if came == "notes" and self.meeting and self.came_from_pages:
                # from a meeting's notes: Alt+Left comes back to them, and then to Meetings, as their banner says
                self.came_from_pages.append((came, "", False))
            else:
                self.came_from_pages[:] = [(came, "", False)]  # the last place left is the one Alt+Left goes back to
        self.show_page("emails")
        if came != "emails":
            self.host.say(f"The conversation, on Emails. Alt+Left comes back to {page_name(came)}.")

    def _back_to_page(self) -> bool:
        """Alt+Left, first: the page and row a link came from (decision 1317). Whether there was one."""
        if not self.came_from_pages:
            return False
        page, href, read = self.came_from_pages.pop()
        if read and self.meeting:
            self.pane.notes.save_now()
            self.meeting = ""
            self.render()
        self.show_page(page)
        target = self.pages_by_key.get(page)
        if isinstance(target, (ListPage, EmailsPage)) and href:
            target.select_href(href)
        self.host.say(f"Back to {page_name(page)}.")
        return True

    def _cards(self):
        """The window's file card (decision 1326), made once the workspace is in its window."""
        if self.file_cards is None and self.window() is not self:
            from docrepo.ui.file_card import FileCards

            self.file_cards = FileCards(self.window(), lambda: self.browse.ctx.settings.task_cards, self.file_facts)
            self.files.cards = self.file_cards
            self.files.tree.task_cards = self.file_cards
            self.at_hand.file_cards = self.file_cards
        return self.file_cards

    def file_facts(self, key: str):
        rows, _lists = self.gathered()
        r = file_list.find(rows, key)
        return file_list.card_facts(r, self.browse.pages()) if r is not None else None

    def _at_hand_row(self, href: str) -> file_list.FileRow | None:
        if not href.startswith("wsfile:"):
            return None
        rows, _lists = self.gathered()
        return file_list.find(rows, href.removeprefix("wsfile:"))

    def _at_hand_menu(self, href: str, at: QPoint) -> bool:
        """A right-click on a file in At hand (decision 1325): Files' menu for it. False for anything else."""
        r = self._at_hand_row(href)
        if r is None:
            return False
        menu = self.files.row_menu(r)
        try:
            self.host.run_menu(menu, at)
        finally:
            menu.deleteLater()
        return True

    def _at_hand_drag(self, href: str):
        r = self._at_hand_row(href)
        return self.files.drag_mime(r) if r is not None else None

    # ---- picking ----
    def pick(self, task_id: str) -> None:
        """A click in the chain (664): a parent's notes read in the middle, a subtask's edited there (684), this task back.
        The pages, At hand and Dates gather what's picked (700)."""
        m = self.browse.model()
        if task_id not in m.tasks:
            return
        self.pane.notes.save_now()
        self._left_notes()
        self.came_from_pages.clear()  # a page left for a meeting's notes isn't gone back to once another task is picked
        if task_id != self.picked:  # Show every change isn't kept: the card is another task's now (decision 902)
            self.state.every_change = False
        self.picked, self.meeting, self.editing = task_id, "", ""
        self.render()
        if task_id != self.here:
            self.host.say(f"{'Reading' if task_id in ws.above(m, self.here) else 'Editing'} {m.task(task_id).title}'s notes here. "
                          "Alt+Left comes back to this task's.")

    def back(self) -> None:
        """Alt+Left, or Back to this task's notes: first the page a link came from (release 5.275, decision 1317); then this
        task picked again; or, after a double-click on its own lines in the project's notes or All notes (release 5.202,
        decision 899), back to those notes where they were."""
        if self._back_to_page():
            return
        if self.came_from_notes is not None and self.picked == self.here and not self.meeting:
            mode, scroll = self.came_from_notes
            self.pane.notes.save_now()
            self._left_notes()
            self.render()
            bar = self.pane.verticalScrollBar()
            bar.setValue(scroll)
            QTimer.singleShot(0, lambda: bar.setValue(scroll))
            self.host.say(f"Back to {notes_name(mode)}.")
            return
        if self.picked != self.here or self.meeting:
            self.pick(self.here)

    def _left_notes(self) -> None:
        """The switch as it was before a double-click wrote in place: that was only for the while (decision 899)."""
        if self.came_from_notes is not None:
            self.mode = self.came_from_notes[0]
            self.came_from_notes = None

    def edit_in_place(self, capture: str, line: str = "", spot: LineClick | None = None, at_end: bool = False) -> None:
        """A click (since release 5.269), a double-click, or the pencil, on this task's own lines in the project's notes or
        All notes (release 5.202, decision 899): its page in the middle to write in, in place, at that capture's block
        (``NotesEdit.go_to``) and the line clicked in it (``line``; for lines typed on the page, that line from the top);
        Alt+Left goes back. Not kept: the switch stays as it was.

        Since release 5.269 (the design workspace's ``docs/mods/notes-tasks-plan.md``, release M): with ``spot``, where the
        click was (CW9, decision 1308), the caret goes to the same place in the line's words (``place_in_line``) and the page
        is scrolled so the caret's line sits at the height that was clicked; ``at_end``, the write line or Enter (CW10 and
        CW11, decisions 1309 and 1310), puts the caret at the end of the page's last line that shows, so Enter starts the
        next."""
        b = self.browse
        mode, _whose = self.notes_shown(b.model())
        self.came_from_notes = (mode, self.pane.verticalScrollBar().value())
        self.mode = "page"
        self.render()
        notes = self.pane.notes
        if at_end:
            at, found = self._last_line(), True
        else:
            found = bool(capture) and notes.go_to(capture, b._refs_of(capture))
            # The line clicked, from its block on (lines typed after a capture's are in its block), or the page's top.
            at = self._line_after(notes.textCursor().block() if found else notes.document().begin(), line) if line else None
        if at is not None:
            notes.reveal(at)
            c = QTextCursor(at)
            c.setPosition(at.position() + (len(at.text()) if at_end else place_in_line(at.text(), spot)))
            notes.setFocus()
            notes.setTextCursor(c)
            found = True
        elif found and spot is not None:  # the line wasn't found: at the end of the block's line, nothing picked (CW9)
            c = notes.textCursor()
            c.clearSelection()
            notes.setTextCursor(c)
        if found and spot is not None:
            self._keep = (spot.y, time.monotonic() + KEEP_LINE_FOR)
            self._keep_line(spot.y)
            QTimer.singleShot(0, lambda: self._keep_line(spot.y))
            self._wrote = (time.monotonic(), spot.point)
        elif found:
            QTimer.singleShot(0, self.pane.scroll_to_caret)
        else:
            self.pane.scroll_to(self.pane.notes_head)
            notes.setFocus()
        self.host.say(f"Writing in {b.model().task(self.here).title}'s notes here. Alt+Left goes back to {notes_name(mode)}.")

    def _last_line(self):
        """The page's last line that shows (the quiet page leaves some out, ``NotesEdit.hidden_here``): where the write line
        and Enter write (CW10); the page's one line when it's empty."""
        notes = self.pane.notes
        b = notes.document().lastBlock()
        while b.isValid() and notes.hidden_here(b) and b.previous().isValid():
            b = b.previous()
        return b

    def _keep_line(self, y: int) -> None:
        """Scroll so the caret's line sits at ``y`` on the screen (global): where the clicked line of All notes was (CW9)."""
        notes, bar = self.pane.notes, self.pane.verticalScrollBar()
        if not notes.isVisible():
            return
        now = notes.viewport().mapToGlobal(notes.cursorRect().center()).y()
        bar.setValue(bar.value() + now - y)

    def _range_changed(self, *_range) -> None:
        """The page grows as Qt lays it out after it's shown, after the caret was put: the clicked line is put back at its
        height each time, for a moment (``KEEP_LINE_FOR``)."""
        if self._keep is None:
            return
        y, until = self._keep
        if time.monotonic() > until or self.pane.all_mode:
            self._keep = None
            return
        self._keep_line(y)

    def _eats_click(self, event) -> bool:
        """The rest of a double-click whose first click wrote (CW9): its second press, the double-click and their release
        reach the page now under the pointer, where they'd pick a word or move the caret; they're the click's, so nothing
        more happens. Only within the double-click time and near where the click was."""
        kinds = (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick, QEvent.Type.MouseButtonRelease)
        if self._wrote is None or event.type() not in kinds:
            return False
        when, at = self._wrote
        near = (event.globalPosition().toPoint() - at).manhattanLength() <= QApplication.startDragDistance()
        if time.monotonic() - when > QApplication.doubleClickInterval() / 1000 or not near:
            self._wrote = None
            return False
        if event.type() == QEvent.Type.MouseButtonRelease:
            self._wrote = None
        return True

    def _line_after(self, start, line: str):
        """The first line of the page being edited, from ``start`` on, whose words are ``line`` and that shows; or None."""
        notes, want = self.pane.notes, _words(line)
        b = start
        while want and b.isValid():
            if _words(b.text()) == want and not notes.hidden_here(b):
                return b
            b = b.next()
        return None

    def go_place(self, place: tuple) -> None:
        """An outline entry that isn't a heading of the page shown: another page's (its notes picked, then its heading), Dates,
        or the shown page's top."""
        kind = place[0]
        if kind == "dates":
            self.pane.scroll_to(self.dates)
        elif kind == "band":  # All notes By meeting or By topic: a band folds or unfolds, and stays in view (713)
            self.state.notes_folded ^= {place[1]}
            self.render()
            QTimer.singleShot(0, lambda: self.pane.scroll_to_anchor(topics.band_anchor(place[1])))
        elif kind == "top":
            self.pane.scroll_to(self.pane.notes_head)
        elif kind == "page":
            task_id, heading = place[1], place[2]
            if task_id != self.picked or self.meeting:
                if task_id == self.here and self.mode == "all":
                    self.set_mode("page")
                self.pick(task_id)
            QTimer.singleShot(0, lambda: self._to_heading(task_id, heading))

    def _to_heading(self, task_id: str, heading: int) -> None:
        if heading < 0:
            self.pane.scroll_to(self.pane.notes_head)
            return
        if self.pane.all_mode:
            body = self.browse.model().pages.get(task_id, "")
            hs = ws.headings(body)
            if heading < len(hs):
                text = hs[heading][2]
                n = next((i for i, (_n, _l, _d, words) in enumerate(self.pane.all_outline.entries()) if words == text), None)
                if n is not None:
                    self.pane._all_picked(n)
            return
        outline = self.pane.notes.outline(every=True)  # every heading, as ``ws.headings`` counts them (release 5.201)
        if heading < len(outline):
            self.pane.jump_to(outline[heading][0])

    def set_mode(self, mode: str) -> None:
        """Project, All notes or This page (release 5.202, decision 900; This page or All notes since release 5.140), for
        this task: kept in the workspace's own key, apart from the task page's switch, which is unchanged."""
        if mode not in ws.NOTES_MODES:
            return
        self.pane.notes.save_now()
        self.mode = mode
        self.came_from_notes = None
        self.browse.ctx.keep_state(ws.NOTES_KEY + self.here, mode)
        self.render()

    def set_inner(self, on: bool) -> None:
        """Include inner projects ticked or not (release 5.222, the project plan's decision 986; *Claude's call*: kept per
        task in the workspace's own key, ``ws.INNER_KEY``, beside the notes' switch's): on, the notes, Dates and the
        pages gather the projects below as they did before; off, each is one folded entry in the notes."""
        self.pane.notes.save_now()
        self.state.inner_projects = on
        self.state.inner_open = set()
        self.browse.ctx.keep_state(ws.INNER_KEY + self.picked, "1" if on else "")  # the task in view's
        self.render()
        self.host.say("Gathering the projects inside it too." if on else "Each project inside gathers its own work.")

    def set_group(self, group: str) -> None:
        """All notes By day, By meeting or By topic (release 5.157, decision 709), for the task whose All notes shows (the
        project's, since release 5.202, while Project does); kept as its task page keeps it."""
        if group not in topics.GROUPS:
            return
        whose = self.notes_shown(self.browse.model())[1]
        folds = self.browse._page_folds(whose)
        folds["notes_group"] = group
        self.browse.ctx.keep_state(f"page_folds:{whose}", json.dumps(folds))
        self.render()

    # ---- the quick entry bar (678, 701 and 702) ----
    def quick_entry(self, text: str, note: bool) -> None:
        if self.card.more_open and not note:  # opened into Log progress's form: Enter logs it all (decision 764)
            self._log_card()
            return
        line = " ".join(text.split())
        if not line:
            return
        (self._keep_note if note else self._keep_update)(self.acting, line)
        self.card.box.clear()

    # ---- the card opened into Log progress's form (release 5.175, decisions 763 and 764) ----
    def _card_more(self, on: bool) -> None:
        """More, or Less: opened, the form starts as Log progress opens on the task, keeping the words typed."""
        if on:
            self.card_form.reset(self.acting, [], keep_line=True)
            self.card_form.render(self.browse.model())

    def _card_follows(self, m) -> None:
        """Another task acted on while the card is open: the form follows it, as it would open on that task."""
        if self.card.more_open and self.card_form.task != self.acting:
            self.card_form.reset(self.acting, [], keep_line=True)
        if self.card.more_open:
            self.card_form.render(m)

    def _log_card(self) -> None:
        """Enter in the opened card: the same log Log progress keeps (``progress.log_progress``, with the form's values), for
        the workspace's task, with no email. Said in the status line; the card closes, as the window does."""
        b, form, task = self.browse, self.card_form, self.acting
        stopped = form.check()
        if stopped is not None:
            form.say(*stopped)
            form.focus(stopped[0])
            return

        def stop(key: str, words: str) -> None:
            key = key if key in form.problems else "content"
            form.say(key, words)
            form.focus(key)

        values = form.values()
        done = guarded(lambda: progress.log_progress(b.conn, b.ctx.data_root, b.ctx.fs, b.ctx.settings, task_id=task, at=b._now(),
                                                     **values), task, stop)
        if done is None:
            return
        self.card.box.clear()
        self.card.set_more(False)
        b.ctx.today_changed()
        b.refresh()
        said = said_after(b.model(), done, values["state"], b.today())
        self.host.say(f"{said} Done for today." if done.done_today and not done.back else said)

    def _keep_update(self, task_id: str, line: str) -> None:
        """Enter: an Update capture on the task, its words the current status, with Undo (678)."""
        b, host = self.browse, self.host
        old = b.model().task(task_id).current_status
        draft = CaptureDraft(content=line, task=task_id, types={"update"}, update={"current_status": line})
        try:
            result = save_capture(b.conn, b.ctx.data_root, b.ctx.fs, b.ctx.settings, draft, b._now())
        except (SaveError, TaskError, WriteRefused, OSError, sqlite3.Error, ValueError) as e:
            host.say(f"The update wasn't kept: {e}", error=True)
            return
        b.ctx.today_changed()
        b.refresh()
        capture = result.capture_id

        def undo() -> None:
            def both():
                if capture:
                    edits.discard_capture(b.conn, b.ctx.data_root, b.ctx.fs, capture, "undone", b._now())
                return edits.change_task(b.conn, b.ctx.data_root, b.ctx.fs, b.ctx.settings, task_id, b._now(), current_status=old)
            if host.do(both):
                host.say("The update is undone: the latest update is as it was, and its capture is in the Discarded view.")

        host.say_undo(f"Kept as an update on {b.model().task(task_id).title}: its latest update now.", undo)

    def _keep_note(self, task_id: str, line: str) -> None:
        """Shift+Enter: the line on the task's notes under today's day, the status as it was, with Undo (701)."""
        b, host = self.browse, self.host
        b.save_open_notes()
        today = b.today()
        before = b.model().pages.get(task_id, "")
        after = ws.note_page(before, line, today)
        out = host.do(lambda: edits.save_page(b.conn, b.ctx.data_root, b.ctx.fs, task_id, after, b._now()))
        if out is None:
            return

        def undo() -> None:
            now = b.model().pages.get(task_id, "")
            back = before if now == after else ws.without_note(now, line, today)
            if host.do(lambda: edits.save_page(b.conn, b.ctx.data_root, b.ctx.fs, task_id, back, b._now())):
                host.say("The note is off the page again.")

        host.say_undo(f"Noted on {b.model().task(task_id).title}'s notes, under {long_date(today, today)}.", undo)

    def _later(self, at: QPoint) -> None:
        m = self.browse.model()
        item = ws.today_item(m, self.acting)
        self.host.later_menu(self.acting, item.id if item is not None else None, at)

    def done_for_today(self) -> None:
        """Done for today (666, 687): off Today as done, said on its window's line, and the window stays."""
        item = ws.today_item(self.browse.model(), self.here)
        if item is not None:
            self.browse.close_today_item(item.id, "Done", tell=self.host.tell)

    # ---- Dates (681, 698 and 699) ----
    def _edit_day(self, key: str) -> None:
        self.editing = key
        self._draw_dates_only()

    def _day_left(self) -> None:
        self.editing = ""
        self._draw_dates_only()

    def _draw_dates_only(self) -> None:
        b = self.browse
        self._draw_middle_dates(b.model(), b.today())

    def _draw_middle_dates(self, m, today) -> None:
        rows = list(self._rows.values())
        whose = "of this task, its parents and its subtasks" if self.picked == self.here else f"of {m.task(self.picked).title}, above it and under it"
        self.dates.show_rows(rows, today, show_earlier=self.show_earlier, editing=self.editing, words=whose,
                             cell=lambda r: self._date_cell(m, r), shown_when=lambda r: long_date(r.day, today))
        if self.dates.box is not None:
            self.dates.box.setFocus()

    def _toggle_earlier(self) -> None:
        self.show_earlier = not self.show_earlier
        self._draw_dates_only()

    def _day_typed(self, key: str, text: str) -> None:
        b = self.browse
        row = self._rows.get(key)
        if row is None:
            return
        day = ws.read_day(text, b.today(), b._workdays())
        if day is None:
            self.host.say(f'"{text.strip()}" isn\'t a day: try tomorrow, fri, 24 nov, or +3 for three workdays.', error=True)
            return
        self.editing = ""
        if day == row.day:
            self._draw_dates_only()
            return
        self.change_day(row, day)

    def change_day(self, row: ws.DateRow, day) -> None:
        """A day changed in Dates, with Undo: the same call back to the old day."""
        b, host = self.browse, self.host
        args = (b.conn, b.ctx.data_root, b.ctx.fs, b.ctx.settings)
        out = host.do(lambda: ws.change_day(*args, row, day, b._now(), b.model()))
        if out is None:
            return
        moved = replace(row, day=day)
        words = f"{row.kind} of {b.model().task(row.task).title}: {long_date(day, b.today())}."

        def undo() -> None:
            if host.do(lambda: ws.change_day(*args, moved, row.day, b._now(), b.model())):
                host.say(f"{row.kind} of {b.model().task(row.task).title} is back on {long_date(row.day, b.today())}.")

        host.say_undo(words + (f" {out.moved}" if getattr(out, "moved", "") else ""), undo)

    def _date_menu(self, key: str, at: QPoint) -> None:
        b = self.browse
        row = self._rows.get(key)
        if row is None:
            return
        menu = QMenu(self)
        if row.field:
            menu.addAction("Change the day…", lambda: self._edit_day(key))
        if row.key_date is not None:
            menu.addAction(icon("tick"), "Done", lambda: self._key_date_done(row))
            menu.addAction("Take it off", lambda: self._take_off(row))
        menu.addSeparator()
        menu.addAction("Quick edit…", lambda: b.quick_edit(row.task, QRect(QCursor.pos(), QSize(1, 1))))
        menu.addAction(f"Open {task_tile.page_title(b.model().task(row.task).title, 40)}",
                       lambda: self.host.show_elsewhere("task", row.task))
        self.host.run_menu(menu, at)
        menu.deleteLater()

    def _key_date_done(self, row: ws.DateRow) -> None:
        b, host = self.browse, self.host
        out = host.do(lambda: ws.key_date_done(b.conn, b.ctx.data_root, b.ctx.fs, row, True, b._now()))
        if out is not None:
            host.say_undo(out.message, lambda: host.do(lambda: ws.key_date_done(b.conn, b.ctx.data_root, b.ctx.fs, row, False, b._now())))

    def _take_off(self, row: ws.DateRow) -> None:
        b, host = self.browse, self.host
        args = (b.conn, b.ctx.data_root, b.ctx.fs, b.ctx.settings)
        held: list = []

        def go():
            out, rows = ws.take_off(*args, row, b._now())
            held[:] = rows
            return out

        if host.do(go) is not None:
            host.say_undo(f"Took the key date {row.words} off {b.model().task(row.task).title}.",
                          lambda: host.do(lambda: ws.put_back(*args, row.task, held, b._now())))

    # ---- Add a date (release 5.205, decisions 912 and 913) ----
    def add_date_menu(self) -> QMenu:
        """Dates' Add a date: Key date… and Plant event… typed in the small box, Due… in Quick edit at its Due, and
        Reminder… in Edit task's More options (912), each on the task the workspace acts on."""
        b = self.browse
        menu = QMenu(self)
        do = {"key_date": lambda: self.add_key_date(), "plant": lambda: self.add_key_date(plant=True), "due": self._due_in_quick_edit,
              "reminder": lambda: b.edit_task(self.acting, more=True, parent=self.host.top())}
        for key, words in ws.ADD_DATE:
            menu.addAction(words, do[key])
        return menu

    def _add_date(self) -> None:
        button = self.dates.add_button
        menu = self.add_date_menu()
        self.host.run_menu(menu, button.mapToGlobal(button.rect().bottomLeft()))
        menu.deleteLater()

    def _due_in_quick_edit(self) -> None:
        """Add a date's Due…: Quick edit beside Dates' heading, the cursor in its Due (912)."""
        b = self.browse
        button = self.dates.add_button
        b.quick_edit(self.acting, QRect(button.mapToGlobal(QPoint(0, 0)), button.size()))
        q = getattr(b, "quick_window", None)
        if q is not None and "due" in q.dates:
            q.dates["due"].line.setFocus()
            q.dates["due"].line.selectAll()

    def add_key_date(self, plant: bool = False) -> None:
        """Add a date's Key date… or, with ``plant``, Plant event… (912 and 913): its words typed in the small box, read
        as a ``**key date,`` line is, put on the task the workspace acts on, with Undo."""
        b, host = self.browse, self.host
        task_id = self.acting
        title, ask = ws.PLANT_EVENT_ASK if plant else ws.KEY_DATE_ASK
        text = host.ask_text(title, ask.format(task=b.model().task(task_id).title), "")
        if not text or not text.strip():
            return
        kd = ws.read_key_date(text, b.today(), plant=plant)
        if kd.problem:
            typed = " ".join(text.split())
            host.say(f'"{typed}" has no day in it: try Vendor visit by fri, or Turnaround from 7 dec to 18 dec.' if not (kd.start or kd.end)
                     else f'"{typed}": its end is before its start.', error=True)
            return
        row = ws.key_date_row(kd)
        args = (b.conn, b.ctx.data_root, b.ctx.fs, b.ctx.settings)
        held: list = []

        def go():
            out, rows = ws.add_key_date(*args, task_id, row, b._now())
            held[:] = rows
            return out

        if host.do(go) is None:
            return
        words = ws.added_words(b.model(), task_id, row, b.today())
        host.say_undo(words, lambda: host.do(lambda: ws.put_back(*args, task_id, held, b._now())))

    # ---- the drop box (release 5.205, decisions 910 and 911) ----
    def _dropped(self, kind: str, paths: list, zone: str, names) -> None:
        """A drop on the box: the pinned window, as a Note on the task the bar acts on (a parent picked is read only)."""
        from docrepo.ui import workspace_drop

        workspace_drop.hand_over(self.browse, self.acting, kind, paths, zone, names, say=self.host.say)

    # ---- menus ----
    def _new_t_mail(self) -> None:
        from docrepo.ui import t_mails

        t_mails.new_t_mail(self.browse, self.acting)

    def _fill_tmail_menu(self) -> None:
        from docrepo.ui import t_mails

        self._tmail_menu.clear()
        menu = t_mails.latest_menu(self.browse, self.acting, self)
        for a in menu.actions():
            self._tmail_menu.addAction(a)
        self._held_menu = menu

    def _fill_more(self) -> None:
        from docrepo.ui import handover as handover_ui
        from docrepo.ui import task_menus

        b = self.browse
        menu = self._more
        menu.clear()
        menu.addAction(icon("open"), "Task page", self.to_task_page)
        menu.addAction(icon("edit"), "Edit task…\tE", lambda: b.edit_task(self.acting, parent=self.host.top()))
        # A handover folder (release 5.295, decision 1447), said on this window's line.
        menu.addAction(icon("file"), handover_ui.MENU, lambda: handover_ui.for_task(b, self.acting, parent=self.host.top()))
        menu.addMenu(task_menus.add_to_menu(b, self.acting, menu))
        menu.addAction(icon("folder"), "Open folder", lambda: b.reveal(b.ctx.data_root / "Tasks" / self.acting))

    def _tile_menu(self, task_id: str, at: QPoint) -> None:
        """A chain card's right-click: the tile's menu, its first line Open its work window whatever Settings says, as a
        double-click and Enter on a chain card open that task's own work window (release 5.228, decision 1011)."""
        from docrepo.ui import task_tile as tile_ui

        menu = tile_ui.tile_menu(self.browse, task_id, self, work_first=True)
        if menu is not None:
            self.host.run_menu(menu, at)
            menu.deleteLater()

    def _work_on(self, task_id: str) -> None:
        """A double-click or Enter (release 5.228) on a tile in the chain works on that task: its own work window (684; one
        per task since release 5.227, decision 966)."""
        if task_id != self.here:
            open_workspace(self.browse, task_id)

    # ---- links ----
    def on_link(self, href: str) -> None:
        """The workspace's own links first, then those that belong to its window (since release 5.226: a task's or a
        capture's page, the state menu, Got it); the rest are the browse window's, as on the task page, the browse window
        coming forward when one goes to a page there (release 5.227)."""
        kind, _, rest = href.partition(":")
        b = self.browse
        if kind == "wsback":
            self.back()
        elif kind == "wspick":
            m = b.model()
            if rest in m.tasks and (rest in ws.gathered(m, self.here) or rest in ws.under(m, self.picked)):
                self.pick(rest)
            else:
                self.host.show_elsewhere("task", rest)
        elif kind in ("task", "capture"):  # its page, in the browse window (as the browse window's own link does)
            self.host.show_elsewhere(kind, rest)
        elif kind == "conv":  # a conversation, on Emails here, its newest email chosen (release 5.277, decision 1327)
            self.open_conversation(rest.partition("/")[2])
        elif kind == "state":  # the head's state: its menu, at the pointer
            self.host.state_menu(rest, QCursor.pos())
        elif kind == "gotit":  # the status card's Got it (release 5.139, decision 581), said on the window's line
            if rest in b.model().tasks:
                b.got_it(rest, say=self.host.say)
        elif kind == "wsmeet":  # a meeting's notes read in place (685)
            if rest not in b.model().tasks:
                return
            self.pane.notes.save_now()
            if self.page != "notes":
                self.came_from_pages[:] = [(self.page, href, True)]  # from At hand on another page: Alt+Left goes back there
            self.meeting = rest
            self.render()
            self.show_page("notes")
            back = "the page you were on" if self.came_from_pages else "this task's notes"
            self.host.say(f"Reading the notes of {b.model().task(rest).title} in place. Alt+Left comes back to {back}.")
        elif kind == "wsfile":  # At hand's file: opened as Files' Enter opens it (decision 1325)
            r = self._at_hand_row(href)
            if r is not None:
                self.files.open_row(r)
        elif kind == "wsclosed":
            self.show_closed = not self.show_closed
            self._draw_chain(b.model(), b.pages(), b.today())
        elif kind == "notesgo":  # Edit there (668): that page at those lines, in the browse window (since release 5.227)
            task_id, _, capture = rest.partition(":")
            line, spot = self.pane.all_view.take_clicked(), self.pane.all_view.take_spot()
            if task_id not in b.model().tasks:
                return
            end = capture == AllNotesView.END  # the write line or Enter: at the page's end (release 5.269, CW10 and CW11)
            if task_id == self.acting and self.pane.all_mode and not self.reading():  # its own lines: here (decision 899)
                self.edit_in_place("" if end else capture, line, spot, at_end=end)
                return
            m = b.model()  # its page in the browse window, brought forward; this window stays open (release 5.227, decision 1007)
            self.host.show_elsewhere("task", task_id, None if end else capture or None,
                                     said=f"Editing {m.task(task_id).title}'s notes on its own page. "
                                          f"The work window of {m.task(self.here).title} is still open.")
        elif kind == "allnotes":
            if b.meetings_link(rest, self.state, self.notes_shown(b.model())[1]):  # a project's Meetings heading (5.266)
                pass
            elif rest.startswith("fold:"):  # a band's fold (release 5.157, decision 713)
                self.state.notes_folded ^= {rest.removeprefix("fold:")}
            elif rest == "earlier":
                self.state.notes_weeks = self.state.notes_weeks + all_notes.WEEKS if self.state.notes_weeks else 0
            elif rest == "everything":
                self.state.notes_weeks = 0
            elif rest.startswith("only:"):
                self.state.notes_only = rest.removeprefix("only:")
            elif rest.startswith("inner:"):  # an inner project's notes in place, or folded (release 5.222, decision 986)
                self.state.inner_open ^= {rest.removeprefix("inner:")}
            self.render()
        elif kind == decision_register.LINK:  # Copy: the decisions listed here, as they're gathered (release 5.222)
            m = b.model()
            if rest in m.tasks:
                decision_register.put(self.host.say, ws.decision_register(b.pages(), rest, self.state.stop_at_projects))
        elif kind == "history" and rest in ("every", "updates"):  # the card's Show every change (release 5.203, decision 902)
            self.state.every_change = rest == "every"
            self.render()
        elif kind == "prepare":  # Prepare for Copilot… on Meetings (release 5.287, decision 1258): over this window
            from docrepo.ui import meeting_prepare

            meeting_prepare.prepare(b, rest, parent=self.host.top(), say=self.host.say)
        elif kind == "new":
            b.open_capture(task=rest, mode="new_task")
        else:
            self.from_browse(lambda: b.on_link(QUrl(href)))

    def from_browse(self, run) -> None:
        """``run``, one of the browse window's own (a link, a reference): when it went to a page there, the browse window
        comes forward with it (release 5.227), as the work window is beside it, not in it."""
        b = self.browse
        before = (b.view, b.sel)
        run()
        if (b.view, b.sel) != before:
            self.host.browse_forward()

    def to_task_page(self) -> None:
        """Task page: its page in the browse window, brought forward; the work window stays open (decision 1007)."""
        self.pane.notes.save_now()
        self.host.show_elsewhere("task", self.here)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt's name
        """On the page being written in, the rest of a double-click whose click wrote is that click's (release 5.269,
        ``_eats_click``). (Esc in a page's filter box clears it, and only then closes the window: the page's own.) Its
        window becoming the active one finds each shown meeting's bar again (release 5.292, MG16: ``meeting_bar.recheck``),
        drawing nothing else."""
        if event.type() == QEvent.Type.ActivationChange and watched is getattr(self, "_top", None):
            if watched.isActiveWindow():
                meeting_bar.recheck(self.browse)
            return False
        if watched is self.pane.notes.viewport() and self._eats_click(event):
            return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, e) -> None:  # noqa: N802 - Qt's name
        """Esc closes its window (release 5.227, decision 967); a day being typed in Dates is left first. Enter, while its
        All notes shows and the keyboard is on the window rather than in a box or a list, writes at the end of the acting
        task's page, as it does in All notes itself (release 5.269, CW11: decision 1310)."""
        if e.key() == Qt.Key.Key_Escape:
            e.accept()
            if self.editing:
                self._day_left()
            else:
                self.host.leave()
            return
        enter = e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (e.modifiers() & ~Qt.KeyboardModifier.KeypadModifier)
        if enter and self.pane.all_mode and self.pane.all_view.writes_for and QApplication.focusWidget() in (self, self.pane):
            e.accept()
            self.on_link(f"notesgo:{self.pane.all_view.writes_for}:{AllNotesView.END}")
            return
        super().keyPressEvent(e)

    def text(self) -> str:
        """What it shows, as words, for the tests."""
        parts = [self.title.text(), self.facts.text(), self.chain.text(), self.card.text(),
                 self.pane.of_label.text(), self.pane.banner.text(), self.pane.text(), self.tabs.text(), self.files.text(),
                 self.emails.text(), self.meetings_page.text(), self.decisions.text(), self.at_hand.toPlainText()]
        parts += [f"{r.day} {r.kind} {r.words}" for r, _ in self.dates.shown.values()]
        return "\n".join(x for x in parts if x)


#: For how long, in seconds, after a click writes, the clicked line is put back at its height as the page settles (CW9).
KEEP_LINE_FOR = 1.0


def _put_before(html: str, anchor: str, piece: str, start: int = 0) -> str:
    """``piece`` put in All notes' ``html`` before the paragraph whose named anchor is ``anchor`` (the first after
    ``start``), or at the end when there's none (release 5.269, the write line's place)."""
    at = html.find(f'<a name="{esc(anchor)}">', max(0, start))
    p = html.rfind("<p ", 0, at) if at >= 0 else -1
    return html[:p] + piece + html[p:] if p >= 0 else html + piece


def notes_name(mode: str) -> str:
    """The notes the switch shows, as Alt+Left's words say them: "All notes", or "the project's notes"."""
    return "All notes" if mode == "all" else "the project's notes"


#: The marks a line's words leave off their front (``_words``): a bullet, a box or a tick, as either side may draw them.
_MARKS = "•◦▪‣-*☐☑✓ "


def _word_places(text: str) -> tuple[str, list[int]]:
    """A line's words (``_words``) and where each of their characters is in ``text``, as Qt has the line: no picture, a
    run of spaces one space between words, none at either end, no bullet, box or tick in front (release 5.269, CW9:
    decision 1308). A place in one line's words is the same place in another line with the same words."""
    chars: list[str] = []
    places: list[int] = []
    gap = -1  # where a run of spaces after a word started
    for i, ch in enumerate(text):
        if ch == "\ufffc":
            continue
        if ch.isspace():
            if chars and gap < 0:
                gap = i
            continue
        if gap >= 0:
            chars.append(" ")
            places.append(gap)
            gap = -1
        chars.append(ch)
        places.append(i)
    n = 0
    while n < len(chars) and chars[n] in _MARKS:
        n += 1
    return "".join(chars[n:]), places[n:]


def _words(text: str) -> str:
    """A line's words as the page being edited and All notes both show them: no bullet, box or picture, spacing aside."""
    return _word_places(text)[0]


def place_in_line(text: str, spot: LineClick | None) -> int:
    """Where in a page's line (``text``, as Qt has it) the caret goes for a click on All notes (CW9, decision 1308): the
    click's place in its line's words, matched by its position in those words, so a word that's on the line twice is never
    taken for the other; at the line's end with no click, or where the two lines' words aren't the same."""
    if spot is None:
        return len(text)
    words, places = _word_places(spot.text)
    mine, at = _word_places(text)
    if words != mine:
        return len(text)
    n = bisect_left(places, spot.at)
    return at[n] if n < len(at) else len(text)


# ---- the work windows (release 5.227, decisions 965, 966 and 1005) ----
def opened(browse: BrowseWindow, task_id: str | None = None) -> Workspace | None:
    """The workspace of ``task_id``'s open work window, or with None of the one opened last; None when there's none
    (release 5.226, decision 1005): how the tests reach it."""
    windows = browse.work_windows
    if task_id is not None:
        win = windows.get(task_id)
    else:
        win = next(reversed(windows.values()), None)
    return win.workspace if win is not None else None


def made(browse: BrowseWindow) -> list[Workspace]:
    """Every open work window's workspace (``BrowseWindow.workspaces``), in the order they were opened."""
    return [win.workspace for win in browse.work_windows.values()]


def open_workspace(browse: BrowseWindow, task_id: str):
    """Work on it (663): the task's work window (``work_window.open_work_window``), brought forward when it's open, the
    browse window left as it is (release 5.227, decision 965). The window, or None for a task that's gone."""
    from docrepo.ui.work_window import open_work_window

    return open_work_window(browse, task_id)


def work_key(browse: BrowseWindow) -> None:
    """W: the selected task's work window, and it's the task you're working on (release 5.177, decision 826)."""
    if browse._typing():
        return
    if browse.sel and browse.sel[0] == "task":
        from docrepo.ui import current_ui

        current_ui.work_on(browse, browse.sel[1])


def add_key(browse: BrowseWindow) -> None:
    """Shift+W: the selected task at the bottom of Now, nothing opened (release 5.219, the design workspace's
    ``docs/mods/card-and-now-plan.md``, decision 949)."""
    if browse._typing():
        return
    if browse.sel and browse.sel[0] == "task":
        from docrepo.ui import current_ui

        current_ui.add_to_now(browse, browse.sel[1])


def open_row(browse: BrowseWindow, task_id: str) -> None:
    """A task row's double-click or Enter: as Settings' Open a task in says, its work window or its page, and the other
    with Shift (release 5.174, decision 815, in place of 667's Today only and 572's page). A discarded task's opens nothing,
    Enter as the double-click (release 5.228, the design workspace's docs/mods/views-standard-plan.md, row 13)."""
    from docrepo.ui import task_open

    t = browse.model().tasks.get(task_id)
    if t is None or t.discarded:
        return
    task_open.open_task(browse, task_id, other=task_open.shift_held())
