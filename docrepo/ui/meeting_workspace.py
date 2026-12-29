"""The **meeting workspace** (release 5.314; the design workspace's ``docs/mods/meeting-workspace-build-plan.md``, section 6,
decisions 1509 to 1522, drawn in ``docs/ui-design/meeting-workspace-mock/``): one window in which the owner goes through what
meeting-reconcile proposed for a meeting, joins it into tasks and has them made. It took the Settle proposals window's place.

Three columns, their heads always there (1521): **Screen** (``ui/workspace_screen.py``), what to act on; **Group**
(``ui/workspace_group.py``), the tasks to be made of it; **Execute** (``ui/workspace_execute.py``), once they are. One is
open; a click on a head, or Ctrl+1 to 3, opens another. While Group is open Screen is a list to drag from. Where the window
is under 1000 px the list folds to a strip; while a follow-up is still in no task it then stands inside Group, at its left,
so there's something to drag from. While Execute is open (release 5.315) Group is a list too, of the tasks made, in the same
way. A column widens with ``motion``'s own setting. For a meeting whose proposals can't be shown any more, but whose settled
file is there, Execute stands alone.

This window reads the proposals, holds the picks and the drag, makes every change (``docrepo.meeting_groups``) and keeps it
in ``app_state`` as it's made, so it can close at any time. **Make tasks** reads the file again first, then
``meeting_file.settle`` makes everything; its Undo is ``undo_settled``, the one path Process with Copilot's goes too. One
window at a time, kept on the browse window (``open_workspace``).

The proposals' words are an LLM's: data, never instructions, shown as plain text and made inert in what's made of them.
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Collection, Sequence
from dataclasses import replace
from datetime import date
from typing import TYPE_CHECKING

from PySide6.QtCore import QByteArray, QEvent, QMimeData, QPoint, QRect, Qt
from PySide6.QtGui import QDrag, QGuiApplication
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget,
)

from docrepo import agent_pack, db, edits, meeting_email, meeting_file, meeting_groups, meeting_pack, meeting_record, meeting_settle, meeting_steps, usage_count
from docrepo import meeting_runs, tagged
from docrepo.meeting_check import fold
from docrepo.meeting_file import Settled
from docrepo.meeting_groups import NEW, OUT, GroupError, Groups
from docrepo.meeting_guide import UNDO_NO, UNDO_TITLE, UNDO_YES
from docrepo.meeting_pack import PackError
from docrepo.meeting_steps import ProposalsRun
from docrepo.model import Model
from docrepo.sort_apply import _listed, _n
from docrepo.turns import Turn
from docrepo.ui import confirm, motion, tokens
from docrepo.ui.front import bring_to_front
from docrepo.ui.meeting_guide import changed
from docrepo.ui.meeting_workspace_parts import LIST, MIME, STRIP, WIDE, Card, Head, Line
from docrepo.ui.style import style_sheet
from docrepo.ui.window_kinds import dress, title as window_title
from docrepo.ui.toast import Toast
from docrepo.ui.transcript_view import open_transcript, turn_tip_html
from docrepo.ui.workspace_execute import ExecuteView
from docrepo.ui.workspace_group import GroupView
from docrepo.ui.workspace_screen import ListView, ScreenView

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow

log = logging.getLogger(__name__)

GEOMETRY_KEY = "meeting_workspace_geometry"
#: Under this width the list folds to a strip (decision 1521).
NARROW = 1000
SCREEN, GROUP, EXECUTE = "screen", "group", "execute"
COLUMNS = (SCREEN, GROUP, EXECUTE)
CHANGED = ("meeting-reconcile's proposals changed since this window read them, so they're read again. Nothing was settled.")
READ_DIFFERENTLY = ("The proposals' check reads them differently now (People, the transcript or the record has changed), so they're shown "
                    "again. Nothing was settled.")
OPENS_TURN = "Ctrl+click opens the transcript here"
#: How many of the people at the meeting the window's top names.
NAMED = 6


def workspace_of(browse: BrowseWindow) -> MeetingWorkspace | None:
    return getattr(browse, "meeting_workspace", None)


def open_workspace(browse: BrowseWindow, meeting_id: str, column: str | None = None, card: str | None = None) -> MeetingWorkspace:
    """The meeting workspace on a meeting: made once, kept on the browse window, and read again each time it's opened. One
    open on this meeting, and on the file as it is, is raised as it is. ``column`` opens on that one, and ``card`` on a
    task's card in Execute, moved in when it isn't there (release 5.315)."""
    win = workspace_of(browse)
    if win is None:
        win = MeetingWorkspace(browse)
        browse.meeting_workspace = win
    raised = win.isVisible() and win.meeting == meeting_id and win.current()
    if raised and column is not None and win.open_at != column:
        if column == EXECUTE and not win.can_execute():
            raised = False  # what it shows isn't what was settled: Execute alone is
        else:
            win.open_column(column)
    if not raised:
        if win.isVisible():
            win.close()
        win.place()
        win.load(meeting_id, column)
    win.open_it()
    if card is not None and win.can_execute() and win.open_at == EXECUTE:
        win.execute_view.bring(card)
    return win


def undo_settled(browse: BrowseWindow, settled: Settled, parent: QWidget, say: Callable[[str, bool], None],
                 sure: bool = False) -> edits.Outcome | None:
    """A settle taken back (decision 1507), from the workspace, Process with Copilot's settled line, or its question before
    going back a step: the one path. What it made is read again from docs.db, so it works after DocRepo was closed and never
    on another settle's; one that had work on its tasks since is refused, naming them (1508); then the owner is asked, on
    Keep it, unless they've just said so (``sure``). A workspace open on the meeting shows its groups again. What it did, or
    why it didn't, is said by ``say``. None when nothing was taken back."""
    ctx = browse.ctx
    kept = meeting_file.load_settled(browse.conn, settled.digest, ctx.data_root)
    if kept is None:
        say("What this settle made isn't kept for an Undo any more, so nothing was taken back.", True)
        return None
    blocked = meeting_file.undo_blocked(browse.conn, browse.model(), kept)
    if blocked:
        say(meeting_file.refused_words(blocked), True)
        return None
    made = meeting_file.made_words(kept)
    text = (f"{made} will be taken back, and the proposals offered again with your choices." if made else
            "It made nothing to take back. The proposals are offered again with your choices.")
    if kept.spellings:
        text += " The spellings it added stay."
    if not sure and not confirm.ask(parent, UNDO_TITLE, text, UNDO_YES, UNDO_NO, danger=True):
        return None
    try:
        out = meeting_file.undo_settle(browse.conn, ctx.data_root, ctx.fs, ctx.settings, kept, ctx.now())
    except edits.EditError as e:
        say(str(e), True)
        return None
    usage_count.step("meeting.undo")  # release 5.322
    ctx.keep(out.model)  # release 5.308: the Model the undo read after its writes
    changed(browse)
    win = workspace_of(browse)
    if win is not None and win.meeting == kept.meeting and win.isVisible():
        win.load(kept.meeting, GROUP)
    say(out.message + "".join(f" Problem: {p}" for p in out.problems), bool(out.problems))
    return out


def _offer(run: ProposalsRun) -> tuple:
    """What a reading of the proposals offers, and what it stops: two readings alike in this settle alike."""
    report = run.report
    return (report.stopped, tuple((p.id, p.kind) for p in report.offered()),
            tuple(sorted({f.where for f in report.problems})))


class Column(QFrame):
    """One of the three: its head over its view. The view is given the width it's going to have at once and the column shows
    as much of it as it's wide, so nothing's laid out twice while it widens."""

    def __init__(self, win: MeetingWorkspace, number: int, name: str) -> None:
        super().__init__(win, objectName="mwColumn")
        self.head = Head(win, number, name)
        self.head.setParent(self)
        self.view: QWidget | None = None
        self.tools: QWidget | None = None  # buttons at its head's right
        self.mode, self.room = "", 0
        self.setProperty("last", number == len(COLUMNS))

    def set_mode(self, mode: str, room: int) -> None:
        """``room``: the width it's going to have."""
        self.room = room
        if mode != self.mode:
            self.mode = mode
            self.setProperty("mode", mode)
            self.style().unpolish(self)
            self.style().polish(self)
        self.lay_out()

    def hold(self, view: QWidget | None) -> None:
        if self.view is not None and self.view is not view and self.view.parentWidget() is self:
            self.view.hide()
        self.view = view
        if view is not None:
            view.setParent(self)
            view.show()
        self.lay_out()

    def lay_out(self) -> None:
        edge = 0 if self.property("last") else 1
        tall, inner = tokens.SIZE["mw_head"], max(0, self.room - edge)
        strip = self.mode == STRIP
        self.head.setGeometry(0, 0, max(0, self.width() - edge) if strip else inner, self.height() if strip else tall)
        if self.view is not None and self.view.parentWidget() is self:
            self.view.setVisible(not strip)
            self.view.setGeometry(0, tall, inner, max(0, self.height() - tall))
        if self.tools is not None:
            self.tools.setVisible(self.mode == WIDE and self.tools.isEnabled())
            need = self.tools.sizeHint()
            self.tools.setGeometry(inner - need.width(), (tall - need.height()) // 2, need.width(), need.height())
            self.tools.raise_()
            self.head.room = need.width() if self.mode == WIDE and self.tools.isEnabled() else 0

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        self.lay_out()


class MeetingWorkspace(QWidget):
    """The meeting workspace: see the module's notes."""

    def __init__(self, browse: BrowseWindow) -> None:
        super().__init__(None, Qt.WindowType.Window)
        self.browse = browse
        self.setObjectName("browse")
        self.setStyleSheet(style_sheet())
        dress(self, "meeting", "Workspace")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(640, 480)
        self.meeting = self.title = ""
        self.run: ProposalsRun | None = None
        self.groups: Groups | None = None
        self.settled: Settled | None = None
        #: Execute stands alone: the tasks were made, and the proposals can't be shown any more (release 5.315).
        self.alone = False
        self.turns: dict[str, Turn] = {}
        self.labels: list[tagged.Label] = []
        self.open_at = SCREEN
        self.picked: list[str] = []
        self.anchor: str | None = None
        self.cursor: str | None = None
        self.dragging: list[str] | None = None
        self._dropped: str | None = None
        self._pressed_picked = False
        self._placed = False
        self.popup: QWidget | None = None
        self.empty: QWidget | None = None
        self._spelt: tuple[object, dict[tuple[str, str], list[str]]] = (None, {})
        self.top = QWidget(self, objectName="mwTop")
        self.top.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        line = QHBoxLayout(self.top)
        line.setContentsMargins(18, 10, 18, 10)
        line.setSpacing(12)
        self._who_words = ""
        self.title_label, self.who_label = QLabel(objectName="mwTitle"), QLabel(objectName="mwWho")
        for label in (self.title_label, self.who_label):
            label.setTextFormat(Qt.TextFormat.PlainText)
        line.addWidget(self.title_label)
        line.addWidget(self.who_label, 1)
        self.columns = {name: Column(self, i, name.capitalize()) for i, name in enumerate(COLUMNS, 1)}
        for name, col in self.columns.items():
            col.head.opened.connect(lambda n=name: self.open_column(n))
        self.columns[SCREEN].head.takes = lambda: self.columns[SCREEN].mode != WIDE and self._can_come_out()
        self.screen_view, self.list_view = ScreenView(self), ListView(self)
        self.group_view, self.execute_view = GroupView(self), ExecuteView(self)
        self.columns[GROUP].hold(self.group_view)
        self.columns[GROUP].tools = self.group_view.tools
        self.group_view.tools.setParent(self.columns[GROUP])
        self.columns[EXECUTE].hold(self.execute_view)
        self.toast = Toast(self)
        self.toast.label.setTextFormat(Qt.TextFormat.PlainText)

    # ---- reading ----
    def model(self) -> Model:
        return self.browse.model()

    def today(self) -> date:
        return self.browse.ctx.now().date()

    def still(self) -> bool:
        """The tasks are made: everything shows as it was, and nothing changes till they're taken back."""
        return self.settled is not None

    def can_execute(self) -> bool:
        """Execute has something to show: the tasks are made."""
        return self.still() or self.alone

    def load(self, meeting_id: str, column: str | None = None) -> None:
        """Read meeting-reconcile's proposals for the meeting and show them where the owner left them, or the tasks made of
        them, or Execute alone when only the settled file is there, or why there's nothing. What's typed is kept first."""
        self.commit()
        self.execute_view.clear()
        self.alone = False
        self.meeting, self.settled, self.groups, self.run = meeting_id, None, None, None
        self.picked, self.anchor, self.cursor = [], None, None
        self._spelt = (None, {})
        ctx, model = self.browse.ctx, self.model()
        t = model.tasks.get(meeting_id)
        self.title = t.title if t is not None else meeting_id
        self.setWindowTitle(window_title("meeting", "Workspace", self.title))
        try:
            run = meeting_steps.read_proposals(self.browse.conn, ctx.data_root, ctx.settings, model, meeting_id)
        except PackError as e:
            if not self._execute_alone(model):
                self._show_empty("The proposals can't be read", str(e))
            return
        if run is None:
            if self._execute_alone(model):
                return
            self._show_empty("There's nothing to screen", "meeting-reconcile's proposals for this meeting aren't in Copilot's folder.", again=True)
            return
        done = meeting_file.is_settled(self.browse.conn, ctx.data_root, run.digest)
        settled = meeting_file.load_settled(self.browse.conn, run.digest, ctx.data_root) if done else None
        usable = not run.report.stopped and bool(run.report.offered())
        if (done and (settled is None or not usable) or column == EXECUTE and not done) and self._execute_alone(model):
            return
        if done and (settled is None or not usable):
            self._show_empty("These proposals are settled", "What was approved is made, and the settled file is kept in Imports.")
            return
        if not usable:
            if self._execute_alone(model):
                return
            codes = tuple(dict.fromkeys(f.kind for f in run.report.problems))[:3]
            self._show_empty("The proposals can't be used", meeting_settle.code_words(codes[0]) if codes else "It proposes nothing.", codes, again=True)
            return
        self.run, self.settled = run, settled
        self.labels = tagged.read_labels(self.browse.conn)
        self.turns = {x.id.upper(): x for x in run.turn_list()}
        ws = meeting_groups.of_settled(settled, run.report, run.mode) if settled is not None else \
            meeting_groups.load(self.browse.conn, run.digest, run.report, run.mode)
        self.groups = Groups(ws, run.report, model, meeting_id)
        self._show_columns()
        self.title_label.setText(self.title)
        self._who_words = self._who(model)
        if self.still():
            self.execute_view.load()
            if column is None and self.execute_view.board is not None and self.execute_view.board.total:
                column = EXECUTE  # where the owner left it
        self.screen_view.current = None
        self.screen_view.build()
        self.screen_view.scroll.verticalScrollBar().setValue(0)
        self.open_column(column or (GROUP if settled is not None or ws.blocks else SCREEN), glide=False, by_owner=False)

    def _execute_alone(self, model: Model) -> bool:
        """Execute alone, for a meeting settled before what an Undo needs was kept, or whose proposals are gone from Copilot's
        folder or written again since; False when it has no settled file."""
        if not self.execute_view.load():
            return False
        self.alone = True
        self._show_columns()
        for name in (SCREEN, GROUP):
            self.columns[name].hide()
        self.turns = {}
        self.title_label.setText(self.title)
        self._who_words = self._who(model)
        self.open_at = EXECUTE
        self.refresh()
        self.setFocus()
        self.execute_view.start()
        return True

    def _who(self, model: Model) -> str:
        """"Meeting, 23 December · Priya, Tom and you": the day, and who spoke, or is on the meeting."""
        t = model.tasks.get(self.meeting)
        said = "Meeting"
        if t is not None:
            try:
                day = date.fromisoformat(meeting_pack.meeting_day(model, t))
                said += f", {day.day} {day:%B}" + (f" {day.year}" if day.year != self.today().year else "")
            except ValueError:
                pass
        me = model.people[self.browse.ctx.settings.me].name if self.browse.ctx.settings.me in model.people else ""
        names = list(dict.fromkeys(x.speaker for x in self.turns.values() if x.speaker))
        if not names and t is not None:
            names = [model.person_name(p) for p in dict.fromkeys([*t.leads, *t.assignees])]
        others = [n for n in names if n != me]
        named = others[:NAMED] + ([_n(len(others) - NAMED, "more", "more")] if len(others) > NAMED else [])
        return f"{said} · {_listed([*named, *(['you'] if me in names and me else [])])}" if named else said

    def current(self) -> bool:
        """The window shows the proposals as they are now: read, not the empty state, with the same digest, and settled or not
        as they are."""
        run = self.run
        if self.alone:
            found = meeting_email.settled_file(self.browse.conn, self.browse.ctx.data_root, self.meeting)
            return found is not None and self.execute_view.found is not None and found[0] == self.execute_view.found[0]
        if run is None or self.empty is not None:
            return False
        try:
            now = meeting_record.read_proposals(self.browse.ctx.settings.copilot_folder, self.meeting)
        except PackError:
            return False
        return (now is not None and meeting_file.digest(now) == run.digest
                and meeting_file.is_settled(self.browse.conn, self.browse.ctx.data_root, run.digest) == self.still())

    # ---- nothing to show (decision 1282) ----
    def _show_columns(self) -> None:
        if self.empty is not None:
            self.empty.hide()
            self.empty.deleteLater()
            self.empty = None
        for w in (self.top, *self.columns.values()):
            w.show()

    def _show_empty(self, title: str, why: str, codes: Sequence[str] = (), again: bool = False) -> None:
        self._show_columns()
        for w in (self.top, *self.columns.values()):
            w.hide()
        self.empty = page = QWidget(self, objectName="mcEmpty")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.addStretch(2)

        def said(words: str, name: str) -> None:
            label = QLabel(words, objectName=name)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            lay.addWidget(label)

        said(title, "mcTitle")
        said(why, "mcLine")
        if codes:
            said(", ".join(codes), "mcCode")
        if again:
            said(f"Nothing in it is offered. In VS Code, in a new chat, run /meeting-reconcile {self.meeting} again; Process with Copilot offers "
                 "it when its new file is there.", "mcGrey")
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.copy_button = QPushButton("Copy the pack's path")
        self.copy_button.clicked.connect(lambda _=False: self.copy_path())
        buttons.addWidget(self.copy_button)
        close = QPushButton("Close", objectName="primary")
        close.clicked.connect(lambda _=False: self.close())
        buttons.addWidget(close)
        buttons.addStretch(1)
        lay.addSpacing(12)
        lay.addLayout(buttons)
        lay.addStretch(3)
        page.setGeometry(self.rect())
        page.show()
        self.toast.raise_()
        close.setFocus()

    def pack_path(self) -> str:
        return str(agent_pack.root_of(self.browse.ctx.data_root) / meeting_pack.FOLDER / self.meeting)

    def copy_path(self) -> None:
        QGuiApplication.clipboard().setText(self.pack_path())
        self.say("The pack's path is copied.")

    # ---- the columns (decision 1521) ----
    def open_column(self, name: str, glide: bool = True, by_owner: bool = True) -> None:
        """Open a column; the others give up their room. Execute waits for the tasks. ``by_owner`` False: the one it opens
        on, which isn't counted as used (release 5.322)."""
        if self.groups is None or (name == EXECUTE and not self.can_execute()):
            return
        self.commit()
        if by_owner and name != self.open_at:
            usage_count.step(f"meeting.{name}")  # release 5.322: one of the three columns
        self.open_at = name
        self.refresh(glide)
        self.setFocus()
        if name == SCREEN:
            self.screen_view.go_to(self.screen_view.current)
        elif name == EXECUTE:
            self.execute_view.start()

    def _wants_tray(self) -> bool:
        """The list stands inside Group: the window's too narrow for its column, and there's still something to drag."""
        g = self.groups
        return (g is not None and self.width() < NARROW and self.open_at == GROUP and not self.still()
                and (bool(g.loose()) or not g.ready()))

    def _wants_made_tray(self) -> bool:
        """The tasks made stand inside Execute: Group has no room for them as a list, and there's still one to move in."""
        return (self.open_at == EXECUTE and self.can_execute() and (self.alone or self.width() < NARROW)
                and self.execute_view.has_list())

    def check_tray(self) -> None:
        """The tasks' list taken into Execute, or out of it, once what's left to move in changed."""
        if (self.execute_view.middle.indexOf(self.execute_view.made_list) >= 0) != self._wants_made_tray():
            self.lay_out()

    def modes(self) -> dict[str, tuple[str, int]]:
        """Each column's look and width, for the one that's open and the window's width."""
        strip, wide = tokens.SIZE["mw_strip"], self.width()
        out = {x: (STRIP, 0 if self.alone else strip) for x in COLUMNS}
        if self.open_at != SCREEN and wide >= NARROW and not self.alone:
            out[SCREEN if self.open_at == GROUP else GROUP] = (LIST, tokens.SIZE["mw_list"])
        out[self.open_at] = (WIDE, wide - sum(w for x, (_m, w) in out.items() if x != self.open_at))
        return out

    def lay_out(self, glide: bool = False) -> None:
        """The columns at their widths, at once or widening to them."""
        tall = self.top.sizeHint().height()
        self.top.setGeometry(0, 0, self.width(), tall)
        room = self.width() - self.title_label.sizeHint().width() - 3 * tokens.SPACE["xl"]
        self.who_label.setText(self.who_label.fontMetrics().elidedText(self._who_words, Qt.TextElideMode.ElideRight, max(room, 0)))
        if self.empty is not None:
            self.empty.setGeometry(self.rect())
            return
        if self.groups is None and not self.alone:
            return
        modes = self.modes()
        ends = [modes[x][1] for x in COLUMNS]
        starts = [self.columns[x].width() for x in COLUMNS]
        self._place_list(modes)
        for x in COLUMNS:
            self.columns[x].set_mode(*modes[x])
        self._heads(modes)

        def step(t: float) -> None:
            x = 0
            for i, name in enumerate(COLUMNS):
                w = self.width() - x if i == len(COLUMNS) - 1 else round(starts[i] + (ends[i] - starts[i]) * t)
                self.columns[name].setGeometry(QRect(x, tall, max(0, w), max(0, self.height() - tall)))
                x += w

        if glide and starts != ends:
            motion.animate(self, "columns", 0, 1, motion.COLUMN_MS, step)
        else:
            motion.stop(self, "columns")
            step(1)

    def _place_list(self, modes: dict[str, tuple[str, int]]) -> None:
        """Screen's column holds its rows open, else its list; the list stands in Group while the window's narrow."""
        tray = self._wants_tray()
        lv, col = self.list_view, self.columns[SCREEN]
        name = "mwTray" if tray else "mwStack"
        if lv.objectName() != name:
            self._name(lv, name)
        if tray:
            if col.view is lv:
                col.hold(None)
            self.group_view.hold_list(lv)
            lv.show()
        else:
            self.group_view.middle.removeWidget(lv)
            lv.setMinimumWidth(0)
            lv.setMaximumWidth(16777215)
            if modes[SCREEN][0] != LIST and lv.parentWidget() is not col:
                lv.hide()
        if modes[SCREEN][0] == WIDE:
            if col.view is not self.screen_view:
                col.hold(self.screen_view)
        elif not tray and (col.view is not lv or lv.parentWidget() is not col):
            col.hold(lv)
        # the tasks made: Group's column while it's a list, else inside Execute, else away
        ml, group, view = self.execute_view.made_list, self.columns[GROUP], self.execute_view
        if modes[GROUP][0] == LIST:
            view.hold_list(None)
            if ml.objectName() != "mwStack":
                self._name(ml, "mwStack")
            if group.view is not ml or ml.parentWidget() is not group:
                group.hold(ml)
            return
        if group.view is not self.group_view:
            group.hold(self.group_view)
        if self._wants_made_tray():
            if ml.objectName() != "mwTray":
                self._name(ml, "mwTray")
            view.hold_list(ml)
            ml.show()
        else:
            view.hold_list(None)
            ml.setParent(view)
            ml.hide()

    @staticmethod
    def _name(w: QWidget, name: str) -> None:
        w.setObjectName(name)
        w.style().unpolish(w)
        w.style().polish(w)

    def _heads(self, modes: dict[str, tuple[str, int]]) -> None:
        g, still, board = self.groups, self.still(), self.execute_view.board
        cards = meeting_runs.head_words(board) if board is not None else ""
        if g is None:
            self.columns[EXECUTE].head.show_as(count=cards, open_=True, done=board is not None and board.finished, off=False, strip=False)
            return
        made = len(self.settled.follow_ups) if self.settled is not None else 0
        blocks = len(g.ws.blocks)
        counts = {SCREEN: f"{len(g.ready()):,} approved", GROUP: f"{_n(made, 'task')} made" if still else f"{_n(blocks, 'task')} so far" if blocks else "",
                  EXECUTE: cards}
        done = {SCREEN: still or bool(blocks), GROUP: still, EXECUTE: board is not None and board.finished}
        for x in COLUMNS:
            self.columns[x].head.show_as(count=counts[x], open_=x == self.open_at, done=done[x], off=x == EXECUTE and not still,
                                         strip=modes[x][0] == STRIP)
        tools = self.group_view.tools
        if tools.isEnabled() == still:
            tools.setEnabled(not still)
            self.columns[GROUP].lay_out()

    def show_heads(self) -> None:
        if self.groups is not None or self.alone:
            self._heads(self.modes())

    def cards_changed(self) -> None:
        """Something about the cards changed elsewhere: an email opened, sent or set aside, or the meeting done with."""
        if not self.can_execute():
            return
        if self.open_at == EXECUTE:
            self.execute_view.refresh()
        elif self.execute_view.reread():
            self.show_heads()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        was = self._wants_tray()
        self.lay_out()
        if self.groups is not None and self.open_at == GROUP:
            self.list_view.refresh()
            if was != self._wants_tray():
                self.group_view.refit()

    # ---- what's shown ----
    def _use(self) -> None:
        """Tasks and People as docs.db has them now, read once a drawing."""
        m = self.model()
        if self.groups is not None and self.groups.model is not m:
            self.groups.use(m)

    def refresh(self, glide: bool = False) -> None:
        """Everything that's showing and isn't as it was."""
        if self.groups is None:
            if self.alone:
                self.lay_out()
                self.execute_view.refresh()
            return
        self._use()
        ready = set(self.groups.ready())
        self.picked = [x for x in self.picked if x in ready]
        if self.cursor not in ready:
            self.cursor = None
        self.lay_out(glide)
        if self.open_at == SCREEN:
            self.screen_view.refresh()
            return
        if self.open_at == GROUP:
            self.group_view.refresh()
        else:
            self.execute_view.refresh()
        self.list_view.refresh()

    def _keep(self) -> None:
        """What the owner has done, kept (decision 1520): in ``app_state``, which no Model reads."""
        assert self.run is not None and self.groups is not None
        conn, key, ws = self.browse.conn, self.run.digest, self.groups.ws

        def keep() -> None:
            with db.transaction(conn):
                meeting_groups.save_workspace(conn, key, ws)

        self.browse.ctx.rolled_back(keep)

    def groups_changed(self) -> None:
        self._keep()
        self.refresh()

    # ---- Screen's changes ----
    def approve(self, row: str, on: bool) -> bool:
        g = self.groups
        if g is None or self.still():
            return False
        self._use()
        try:
            g.approve(row, on)
        except GroupError as e:
            self.say(str(e), error=True)
            return False
        usage_count.step("meeting.screen")  # release 5.322
        self._keep()
        if self.open_at == SCREEN:
            self.screen_view.refresh_row(row)
            self.screen_view.show_counts()
            self._heads(self.modes())
        else:
            self.refresh()
        return True

    def _change(self, row: str, **change: object) -> None:
        g = self.groups
        if g is None or self.still():
            return
        was = g.choice(row)
        new = replace(was, **change)  # type: ignore[arg-type]
        if new == was:
            return
        if meeting_file.is_added(row):
            g.ws.added = [new if c.id == row else c for c in g.ws.added]
        else:
            g.ws.choices[row] = new
        self._keep()
        self.screen_view.refresh_row(row)

    def set_words(self, row: str, text: str) -> None:
        """A row's words, or a spelling's term, as the owner has them; the file's own words again are no change."""
        g = self.groups
        assert g is not None
        p = g.proposal(row)
        if p.kind == "spelling":
            self._change(row, term=None if text == " ".join((p.term or "").split()) else text)
        else:
            self._change(row, text=None if text == " ".join((p.text or "").split()) else text)

    def set_person(self, row: str, person: str) -> None:
        self._change(row, person=person)

    def add_follow_up(self, words: str) -> str | None:
        """A follow-up of the owner's own (decision 1480), approved; its row."""
        g = self.groups
        if g is None or self.still():
            return None
        try:
            row = g.add(words)
        except GroupError as e:
            self.say(str(e), error=True)
            return None
        self._keep()
        here = self.screen_view.current
        self.screen_view.build()
        if self.open_at == SCREEN:
            self.screen_view.go_to(row)
            self.screen_view.added.setFocus()
            self.screen_view.scroll.reveal(self.screen_view.added)
            self._heads(self.modes())
        else:
            self.screen_view.current = here
            self.refresh()
            self.list_view.add_line.setFocus()
            self.list_view.scroll.reveal(self.list_view.add_line)
        return row

    # ---- what a row needs of the run ----
    def turn_tip(self, turn_id: str) -> str:
        run = self.run
        return turn_tip_html(run.turn_list(), turn_id, run.confirmed, OPENS_TURN) if run is not None else ""

    def open_turn(self, turn_id: str) -> None:
        open_transcript(self.browse, self.meeting, turn_id)

    def spelling_goes(self, row: str) -> list[str]:
        """Where a spelling's words go, kept while the Model and its choice are the same (it reads every label's spellings)."""
        g = self.groups
        assert g is not None
        if self._spelt[0] is not g.model:
            self._spelt = (g.model, {})
        key = (row, repr(g.choice(row)))
        if key not in self._spelt[1]:
            self._spelt[1][key] = meeting_settle.spelling_goes(g.proposal(row), g.choice(row), g.model.people, self.labels)
        return list(self._spelt[1][key])

    def warnings_of(self, row: str, but: Collection[str]) -> list[str]:
        """What the check remarked on a row, in words, but for what the row shows some other way."""
        assert self.run is not None
        report = self.run.report
        found = report.proposals.items if report.proposals else []
        places = {row} | {f"items[{i}]" for i, q in enumerate(found) if q.id == row}
        return [meeting_settle.code_words(f.kind) for f in report.warnings if f.where in places and f.kind not in but]

    def stopped_words(self) -> tuple[str, list[str]] | None:
        """What the check stopped, by its place and why, never its words (1281)."""
        assert self.run is not None
        report = self.run.report
        found = report.proposals.items if report.proposals else []
        lines = []
        for i, q in enumerate(found):
            if q.ok:
                continue
            places = {q.id or f"items[{i}]", f"items[{i}]"}
            kinds = list(dict.fromkeys(f.kind for f in report.problems if f.where in places))
            what = f"{(q.kind or 'item').capitalize()} {q.id}" if q.id else f"Item {i + 1} in the file"
            lines.append(f"{what}: {meeting_settle.code_words(kinds[0]) if kinds else 'it could not be used'} ({', '.join(kinds)})")
        return (f"{_n(len(lines), 'more')} stopped by the check, so not offered", lines) if lines else None

    def person_rows(self) -> list[tuple[str, str, str]]:
        found = sorted((p for p in self.model().people.values() if p.status == "active"), key=lambda p: fold(p.name))
        return [(p.id, p.name, " ".join(fold(x) for x in (p.name, *p.aliases))) for p in found]

    # ---- Group's moves (1515 to 1519) ----
    def acting(self) -> list[str]:
        """What a key or a button acts on: the follow-ups picked, in order, else the one the keys are on."""
        g = self.groups
        if g is None:
            return []
        return [x for x in g.ready() if x in self.picked] or ([self.cursor] if self.cursor else [])

    def move(self, rows: Sequence[str], to: str) -> bool:
        """Follow-ups moved to a block, a new one or out: what a drop, a key and a menu all do."""
        g = self.groups
        if g is None or self.still() or not rows:
            return False
        self.commit()
        self._use()
        steps = len(g.history)
        try:
            b = g.move(rows, to)
        except GroupError as e:
            self.say(str(e), error=True)
            return False
        if len(g.history) == steps and b is None:
            return False
        usage_count.step("meeting.group")  # release 5.322
        self.picked, self.anchor = [], None
        self.cursor = self._next_loose(rows) if to != OUT else rows[0]
        self.groups_changed()
        f = self.group_view.frame(b.id) if b is not None else None
        if f is not None:
            self.group_view.scroll.reveal(f)
        self._show_cursor()
        return True

    def _next_loose(self, rows: Sequence[str]) -> str | None:
        """The next follow-up in no task, after those moved, for the keys to go on with."""
        g = self.groups
        assert g is not None
        order, loose = g.ready(), set(g.loose())
        at = max((order.index(x) for x in rows if x in order), default=-1)
        return next((x for x in order[at + 1:] + order[:at + 1] if x in loose), None)

    def edit_block(self, block_id: str, change: dict[str, str]) -> None:
        g = self.groups
        if g is None or self.still():
            return
        self._use()
        try:
            kept = [g.edit(block_id, name, value) for name, value in change.items()]
        except GroupError as e:
            self.say(str(e), error=True)
            return
        if any(kept):
            self._keep()
        self.refresh()

    def put_under(self, block_id: str, makes: Sequence[str], end: str) -> bool:
        assert self.groups is not None
        self._use()
        return self.groups.put_under(block_id, makes, end)

    def undo_move(self) -> None:
        g = self.groups
        if g is None or self.still():
            return
        self.commit()
        if g.undo():
            self.groups_changed()

    def suggest(self) -> None:
        g = self.groups
        if g is None or self.still():
            return
        self.commit()
        self._use()
        n = g.suggest()
        if not n:
            self.say("No two of the follow-ups left have the same parent and owner.")
            return
        self.groups_changed()

    def ungroup(self) -> None:
        g = self.groups
        if g is not None and not self.still():
            self.commit()
            g.ungroup()
            self.groups_changed()

    # -- picking --
    def press_card(self, row: str, mods: Qt.KeyboardModifier) -> None:
        g = self.groups
        if g is None:
            return
        self.setFocus()  # what's typed in a field is kept
        self._pressed_picked = row in self.picked
        if mods & Qt.KeyboardModifier.ShiftModifier:
            self._run_to(row)
        elif mods & Qt.KeyboardModifier.ControlModifier:
            self.picked = [x for x in self.picked if x != row] if row in self.picked else [*self.picked, row]
            self.anchor = row
        elif row not in self.picked:
            self.picked, self.anchor = [row], row
        self.cursor = row
        self._show_picks()

    def release_card(self, row: str, mods: Qt.KeyboardModifier) -> None:
        """A plain click on one picked already: it alone, or none when it was alone."""
        if mods & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier) or not self._pressed_picked:
            return
        self.picked = [] if self.picked == [row] else [row]
        self.anchor = row
        self._show_picks()

    def _run_to(self, row: str) -> None:
        assert self.groups is not None
        order = self.groups.ready()
        start = self.anchor if self.anchor in order else self.cursor if self.cursor in order else row
        a, b = sorted((order.index(start), order.index(row)))
        self.picked, self.anchor = order[a:b + 1], start

    def _show_picks(self) -> None:
        self.list_view.refresh()
        self.group_view.show_picks()

    def _show_cursor(self) -> None:
        card = self.list_view.cards.get(self.cursor or "")
        if card is not None and self.list_view.isVisible():
            self.list_view.scroll.reveal(card)
            return
        for f in self.group_view.board.frames:
            if self.cursor in f.cards:
                self.group_view.scroll.reveal(f.cards[self.cursor])

    # -- dragging (1517) --
    def _can_come_out(self) -> bool:
        g = self.groups
        return g is not None and any(g.holding(x) for x in self.dragging or ())

    def run_drag(self, drag: QDrag) -> None:
        drag.exec(Qt.DropAction.MoveAction)

    def drag_cards(self, card: Card, at: QPoint) -> None:
        """A drag begun on a card: it, or every one picked when it's one of them. The move is made once the drag is over, as
        the cards are drawn again then."""
        rows = self.acting() if card.row in self.picked else [card.row]
        mime = QMimeData()
        mime.setData(MIME, QByteArray(b"follow-up"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.setPixmap(card.picture(len(rows)))
        drag.setHotSpot(at)
        self.dragging, self._dropped = rows, None
        try:
            self.run_drag(drag)
        finally:
            self.dragging = None
            self.group_view.board.show_over(None)
            self.group_view.scroll.stop_edge()
            self.list_view.scroll.stop_edge()
            self.columns[SCREEN].head.set_over(False)
        to, self._dropped = self._dropped, None
        if to is not None:
            self.move(rows, to)

    def drop_on(self, to: str) -> None:
        self._dropped = to

    # -- a follow-up's menu --
    def menu_of(self, row: str) -> QMenu:
        """Every block by number and name, New task and Remove, for this follow-up or all those picked with it."""
        g = self.groups
        assert g is not None
        rows = self.acting() if row in self.picked else [row]
        menu = QMenu(self)
        held = {b.id for x in rows if (b := g.holding(x)) is not None}
        for b in g.ws.blocks:
            if held != {b.id}:
                name = g.view(b).name
                n = g.number(b)
                a = menu.addAction(f"Move to {n}. {name[:60].rstrip()}{'…' if len(name) > 60 else ''}".replace("&", "&&"), lambda i=b.id: self.move(rows, i))
                if n < 10:
                    a.setShortcut(str(n))
        menu.addAction("New task", lambda: self.move(rows, NEW)).setShortcut("N")
        if held:
            menu.addAction("Remove from this task", lambda: self.move(rows, OUT)).setShortcut("Backspace")
        return menu

    def show_menu(self, row: str, at: QPoint) -> None:
        self.setFocus()
        self.cursor = row
        self._show_picks()
        self.run_menu(self.menu_of(row), at)

    def run_menu(self, menu: QMenu, at: QPoint) -> None:
        menu.exec(at)
        menu.deleteLater()

    # ---- Make tasks (1520) ----
    def do_make(self) -> edits.Outcome | None:
        """Make tasks: what's typed kept first, not while a Due can't be read; the file read and checked again against People,
        the transcript and the record as they are now (one written again since, or that the check now reads differently, is
        shown again, nothing made); then ``meeting_file.settle`` makes the parents, the tasks and the rest in one step."""
        run, g = self.run, self.groups
        if run is None or g is None or self.still():
            return None
        bad = self.group_view.commit() or ", ".join(g.blank_due())
        if bad:
            self.say(f"Task {bad}'s Due can't be read as a date, so nothing is made yet.", error=True)
            return None
        ctx = self.browse.ctx
        try:
            now = meeting_steps.read_proposals(self.browse.conn, ctx.data_root, ctx.settings, self.model(), self.meeting)
        except PackError:
            now = None
        if now is None or now.digest != run.digest:
            self.load(self.meeting)
            self.say(CHANGED, error=True)
            return None
        if _offer(now) != _offer(run):
            self.load(self.meeting)
            self.say(READ_DIFFERENTLY, error=True)
            return None
        history = g.history
        self.run = run = now
        self.groups = g = Groups(g.ws, run.report, self.model(), self.meeting)
        g.history = history
        self._keep()
        h = g.hand()
        try:
            out = meeting_file.settle(self.browse.conn, ctx.data_root, ctx.fs, ctx.settings, self.meeting, run.report, run.text,
                                      h.choices, ctx.now(), h.merges, run.known_turns(), h.added, h.parents)
        except edits.EditError as e:
            self.say(str(e), error=True)
            return None
        usage_count.step("meeting.make")  # release 5.322
        self.settled = out.undo
        self.picked, self.cursor = [], None
        ctx.keep(out.model)  # release 5.308: the Model Settle read after its writes, so nothing reads docs.db again
        self.execute_view.load()
        changed(self.browse)
        self.screen_view.build()
        self.refresh()
        self.group_view.execute_button.setFocus()
        self.say(out.message + "".join(f" Problem: {p}" for p in out.problems), error=bool(out.problems))
        return out

    def made_lines(self) -> tuple[str, str, list[Line]]:
        """What Make tasks made: how many, the rest in words, and a line for each parent and task."""
        s, g = self.settled, self.groups
        assert s is not None and g is not None
        m, me = g.model, self.browse.ctx.settings.me
        lead = f"{_n(len(s.follow_ups), 'task')} made" + (f", and {_n(len(s.parents), 'parent task')}." if s.parents else ".")
        others = meeting_file.made_words(replace(s, follow_ups=[], parents=[]))
        words = "They're on your task list now, each with its notes." if s.follow_ups else "No follow-up was approved."
        if others:
            words += f" Also made: {others}."
        held = self.execute_view.held
        lines = [self._line("Parent", x, m, me, 0) for _p, x in s.parents] + [self._line(x, x, m, me, held.get(x, 1)) for x, _c in s.follow_ups]
        return lead, words, lines

    @staticmethod
    def _line(head: str, task: str, m: Model, me: str | None, held: int) -> Line:
        t = m.tasks.get(task)
        if t is None or t.discarded:
            return Line(head, t.title if t is not None else task, "Discarded since")
        path = " › ".join(m.tasks[x].title for x in reversed(m.ancestors_of(task)) if x in m.tasks)
        who = "" if head == "Parent" else " and ".join(m.person_name(x) for x in t.assignees) or "No owner"
        where = " · ".join(x for x in (who, f"under {path}" if path else "at the top", f"{held:,} follow-ups" if held > 1 else "") if x)
        return Line(head, t.title, where, task)

    def still_words(self) -> str:
        return ("The tasks are made. Undo them in Group to change what's approved." if not self.blocked() else
                "The tasks are made, and worked on since, so what's approved stays as it is.")

    def blocked(self) -> list[str]:
        """Why what's made can't be taken back; none when it can."""
        assert self.settled is not None
        return meeting_file.undo_blocked(self.browse.conn, self.model(), self.settled)

    def unmake(self) -> edits.Outcome | None:
        """Undo: the tasks taken away and the groups back (``undo_settled``)."""
        if self.settled is None:
            return None
        return undo_settled(self.browse, self.settled, self, self.say)

    def open_task(self, task_id: str) -> None:
        self.browse.go_task(task_id)
        bring_to_front(self.browse)

    # ---- keys ----
    def typing(self) -> bool:
        return isinstance(self.focusWidget(), (QLineEdit, QPlainTextEdit))

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        key, mods = event.key(), event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        ctrl = mods == Qt.KeyboardModifier.ControlModifier
        if key == Qt.Key.Key_Escape:
            self._escape()
        elif self.groups is None and not self.alone:
            super().keyPressEvent(event)
        elif ctrl and Qt.Key.Key_1 <= key <= Qt.Key.Key_3:
            self.open_column(COLUMNS[key - Qt.Key.Key_1])
        elif ctrl and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.open_at == EXECUTE:
                if self.execute_view.draft_button.isEnabled():
                    self.execute_view.draft()
            elif self.still():
                self.open_column(EXECUTE)
            elif self.open_at == SCREEN:
                self.open_column(GROUP)
            else:
                self.do_make()
        elif self.typing() or not self._column_key(event, key, mods):
            super().keyPressEvent(event)

    def _escape(self) -> None:
        """Out of a box, then nothing picked, then closed."""
        if self.typing():
            self.setFocus()
        elif self.picked:
            self.picked = []
            self._show_picks()
        else:
            self.close()

    def _column_key(self, event, key: int, mods: Qt.KeyboardModifier) -> bool:
        if self.open_at == SCREEN:
            return self.screen_view.key(event)
        if self.open_at != GROUP or self.still():
            return False
        ctrl, shift = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier
        g = self.groups
        assert g is not None
        if mods == ctrl and key == Qt.Key.Key_Z:
            self.undo_move()
        elif key in (Qt.Key.Key_Up, Qt.Key.Key_Down) and mods in (Qt.KeyboardModifier.NoModifier, ctrl, shift):
            self._step(-1 if key == Qt.Key.Key_Up else 1, mods)
        elif mods:
            return False
        elif key == Qt.Key.Key_Space and self.cursor:
            row = self.cursor
            self.picked = [x for x in self.picked if x != row] if row in self.picked else [*self.picked, row]
            self.anchor = row
            self._show_picks()
        elif Qt.Key.Key_1 <= key <= Qt.Key.Key_9:
            n = key - Qt.Key.Key_1
            if n >= len(g.ws.blocks):
                self.say(f"There's no task {n + 1} yet.")
            else:
                self.move(self.acting(), g.ws.blocks[n].id)
        elif key == Qt.Key.Key_N:
            self.move(self.acting(), NEW)
        elif key in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
            self.move(self.acting(), OUT)
        elif key == Qt.Key.Key_F2:
            b = next((b for x in self.acting() if (b := g.holding(x)) is not None), None)
            f = self.group_view.frame(b.id) if b is not None else None
            if f is None:
                self.say("Pick a follow-up in a task to name that task.")
            else:
                self.group_view.scroll.reveal(f)
                f.name.setFocus()
                f.name.selectAll()
        elif key == Qt.Key.Key_Menu and self.cursor:
            self.show_menu(self.cursor, self.mapToGlobal(QPoint(self.width() // 2, self.height() // 2)))
        else:
            return False
        return True

    def _step(self, by: int, mods: Qt.KeyboardModifier) -> None:
        """Up and Down pick the next follow-up; with Shift the run to it; with Ctrl they only move."""
        assert self.groups is not None
        order = self.groups.ready()
        if not order:
            return
        at = order.index(self.cursor) + by if self.cursor in order else 0 if by > 0 else len(order) - 1
        row = order[max(0, min(len(order) - 1, at))]
        if mods & Qt.KeyboardModifier.ShiftModifier:
            self._run_to(row)
        elif not mods:
            self.picked, self.anchor = [row], row
        self.cursor = row
        self._show_picks()
        self._show_cursor()

    # ---- the window ----
    def say(self, text: str, error: bool = False) -> None:
        self.toast.say(text, error=error)

    def commit(self) -> None:
        """What's typed in a row or a block, kept before it's drawn over."""
        self.execute_view.commit()
        if self.groups is not None and not self.still():
            self.screen_view.end_edit()
            self.group_view.commit()

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """Come back to after work elsewhere: tasks and People as they are now, and whether an Undo still can be."""
        super().changeEvent(event)
        if event.type() != QEvent.Type.ActivationChange or not self.isVisible() or not self.isActiveWindow():
            return
        if self.groups is not None and self.groups.model is not self.model():
            self.refresh()
        elif self.can_execute() and self.open_at == EXECUTE:
            self.execute_view.check_now()

    def place(self) -> None:
        """Its first size: the screen's work area less a margin (1509); then as the owner left it."""
        if self._placed:
            return
        self._placed = True
        saved = db.get_state(self.browse.conn, GEOMETRY_KEY)
        if saved and self.restoreGeometry(QByteArray.fromHex(saved.encode("ascii", "ignore"))):
            return
        where = self.browse if self.browse.isVisible() else None
        screen = (where.screen() if where is not None else None) or QGuiApplication.primaryScreen()
        area, m = screen.availableGeometry(), tokens.SPACE["xxl"]
        self.setGeometry(area.adjusted(m, m + tokens.SPACE["xxxl"], -m, -m))  # its title bar over it

    def open_it(self) -> None:
        bring_to_front(self)
        if self.empty is None:
            self.setFocus()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """Everything is kept as it's done; what's typed is kept now, and the window's place."""
        self.commit()
        if self.popup is not None:
            self.popup.close()
        try:
            self.browse.ctx.keep_state(GEOMETRY_KEY, bytes(self.saveGeometry().toHex()).decode("ascii"))
        except Exception as e:  # noqa: BLE001 - a size that isn't kept never stops the window closing
            log.warning("meeting workspace: its size wasn't kept: %s", type(e).__name__)
        super().closeEvent(event)
