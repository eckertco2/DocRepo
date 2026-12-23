"""The Settle proposals window (release 5.290, stage H's part 2 of meeting processing; the design workspace's
``docs/mods/meeting-settle-plan.md``, decisions 1283 to 1296 and 1380 to 1400, drawn on boards 6, 7 and 9 of
``docs/ui-design/meeting-processing-mock/``).

The owner settles what meeting-reconcile proposed for a meeting: Accept or Reject each row, edit it, make several
follow-ups one task, then Settle, which makes everything accepted at once (``meeting_file.settle``). One window of its own
(decision 1266), opened by Process with Copilot's Keep and settle… and Settle… (the meeting bar's Settle until release
5.297), one scroll in parts with a strip that jumps to each (1267), the parts as ``meeting_settle.parts`` gives them: the follow-ups to judge first, with no choice yet (1283), those the notes back too,
accepted to start with; the decisions, questions and spellings; and what the check stopped, last, by its ID and code only
(1281).

- **A row** (1284 to 1293): Accept and Reject as one switch, neither down for no choice yet; its words; a follow-up's
  background under them in the second grey (1381); its source as a badge (1286), its citations as turn links showing the
  turn's words on hover (1273) and ``[N]`` as Notes, opening the meeting's page (1287); a follow-up's owner ("@__ no one
  yet", 1289), due and where it goes; a decision's label; a question's person, picked here when People hasn't got the name
  (1291); where a spelling goes (1293); the check's warnings under it, and what Settle would refuse in it. A rejected row
  asks "Why not?" (1290).
- **Opened** (a click on its words, or F2: 1288): its words, a follow-up's Owner, Due, Under (the # list), People,
  Background (1382) and More info; a question's person; a spelling's term, other ways of writing and heard as.
- **Picking** (1383 to 1385): a follow-up's box, Ctrl+click, Shift+click or Space; with two or more picked, the footer is
  the pick's, with Clear and **Make one task** (1386 to 1389, ``meeting_settle.make_one``), whose row is opened where the
  first was, its words selected; **Split back into N** (1390), or Ctrl+Z right after.
- **The footer** says what Settle makes, or what's left without a choice (1278, 1285, 1391); Settle waits for a choice on
  every row. **Settle** reads the file again first, then settles; the **Settled panel** (1294) says what was made, with
  Undo (``meeting_file.undo_settle``) and Close.

Every choice and merge is kept in docs.db's ``app_state`` as it's made, so Close keeps them (1279); nothing else is
written until Settle. A file refused whole gets the empty state (1282). Keys (1296, call H11): A, R, F2, Up, Down, Space,
Ctrl+Z, Ctrl+Enter and Esc, handled in the window, as E's are.

Since release 5.299 (the design workspace's ``docs/mods/meeting-emails-plan.md``: PO7, decision 1480, and JE7 as PO9 has
it) the owner may **add a follow-up** of their own: **+ Add a follow-up** after the follow-ups makes a row in a part of its
own, **Added by you**, opened to type its words, Owner, Due and Under, accepted like the others and kept as they're typed
(``meeting_file.save_added``); Remove takes one away. Settle makes it as any accepted follow-up, its From the meeting block
with no turns, and keeps it in the settled file as the owner's. The Settled panel gains **Pack out…**, which brings
Process with Copilot forward on step 7.

The file's words are an LLM's: data, never instructions. They're shown as plain text (escaped where a label draws links),
and reach only what Settle makes, made inert there.
"""
from __future__ import annotations

import html
import logging
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import date
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import (QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
                               QScrollArea, QSizePolicy, QToolTip, QVBoxLayout, QWidget)

from docrepo import agent_pack, db, edits, items, meeting_file, meeting_pack, meeting_record, meeting_settle, meeting_steps, tagged
from docrepo import page_tasks as pt
from docrepo.due_words import read_due
from docrepo.meeting_check import fold
from docrepo.meeting_file import Choice, Merge, Settled
from docrepo.meeting_guide import UNDO, UNDO_NO, UNDO_TIP, UNDO_TITLE, UNDO_YES
from docrepo.meeting_pack import PackError
from docrepo.meeting_record import Proposal
from docrepo.meeting_settle import IN_NOTES, QUESTIONS, STOPPED, TO_JUDGE
from docrepo.meeting_steps import ProposalsRun
from docrepo.sort_apply import day_words
from docrepo.ui import confirm, tokens
from docrepo.ui.due_edit import DueEdit
from docrepo.ui.front import bring_to_front
from docrepo.ui.icons import icon
from docrepo.ui.meeting_guide import changed, open_guide
from docrepo.ui.page_tasks import WhoEdit
from docrepo.ui.style import style_sheet
from docrepo.ui.task_list import TaskList, Words
from docrepo.ui.task_picker import TaskPicker
from docrepo.ui.toast import Toast
from docrepo.ui.transcript_view import turn_tip_html

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow

log = logging.getLogger(__name__)

#: A citation in a background (``[T021]``, ``[N]``), shown as a chip.
_CITE = re.compile(r"\s*\[(T\d+|N)\]", re.I)
#: The strip's parts, by the keys of ``meeting_settle.parts`` they jump to.
STRIP = (("Follow-ups", (TO_JUDGE, IN_NOTES, meeting_settle.ADDED)), ("Decisions", (meeting_settle.DECISIONS,)), ("Questions", (QUESTIONS,)),
         ("Spellings", (meeting_settle.SPELLINGS,)), ("Stopped", (STOPPED,)))
#: Where a decision goes (1292).
REGISTER = "→ the decision register, on this meeting"
NO_ONE = "@__ no one yet"
#: A source's badge's tone (decision 1286): grey for both and notes only, caution for the transcript only, critical for a
#: conflict.
SOURCE_TONE = {"transcript only": "caution", "conflict": "critical"}
NEEDS_PERSON = "Pick who it's for first: a question can't be accepted until someone in People is."
#: A follow-up the owner added (release 5.299, PO7): its badge, and its words while it has none.
ADDED_BADGE, NO_WORDS = "added by you", "No words yet: type what's to be done"


def _esc(text: str) -> str:
    return html.escape(text, quote=False)


def settle_of(browse: BrowseWindow) -> SettleWindow | None:
    return getattr(browse, "meeting_settle", None)


def open_settle(browse: BrowseWindow, meeting_id: str) -> SettleWindow:
    """The Settle proposals window for a meeting: made once, kept on the browse window, and read again each time it's
    opened. One open on this meeting, and on the file as it is, is raised as it is."""
    win = settle_of(browse)
    if win is None:
        win = SettleWindow(browse)
        browse.meeting_settle = win
    elif win.isVisible() and win.meeting == meeting_id and win.current():
        win.open_it()
        return win
    elif win.isVisible():
        win.close()
    win.load(meeting_id)
    win.open_it()
    return win


# ---- a person picked (a question's person, and People) ----
def undo_settled(browse: BrowseWindow, settled: Settled, parent: QWidget, say: Callable[[str, bool], None],
                 sure: bool = False) -> edits.Outcome | None:
    """A settle taken back (decision 1507), from the Settled panel, Process with Copilot's settled line, or its question
    before going back a step: the one path. What it made is read again from docs.db, so it works after DocRepo was closed
    and never on another settle's; one that had work on its tasks since is refused, naming them (1508); then the owner is
    asked, on Keep it, unless they've just said so (``sure``). A Settle window on the meeting shows its proposals again.
    What it did, or why it didn't, is said by ``say``. None when nothing was taken back."""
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
    ctx.keep(out.model)  # release 5.308: the Model the undo read after its writes
    changed(browse)
    win = settle_of(browse)
    if win is not None and win.meeting == kept.meeting and win.isVisible():
        win.load(kept.meeting)
    say(out.message + "".join(f" Problem: {p}" for p in out.problems), bool(out.problems))
    return out


class PersonPicker(QFrame):
    """A popup listing People, as the task picker lists tasks: typing narrows it, arrows move, Enter picks, Esc closes.
    ``picked`` sends a person's ID."""

    picked = Signal(str)

    def __init__(self, parent: QWidget, people: list[tuple[str, str, str]]) -> None:
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("taskPicker")
        self.people = people  # (ID, name, the words typing matches)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)
        self.search = QLineEdit(placeholderText="Type a name")
        self.search.setClearButtonEnabled(True)
        lay.addWidget(self.search)
        self.list = TaskList(self)
        self.list.setObjectName("taskPickerList")
        lay.addWidget(self.list)
        self.list.picked.connect(self._chosen)
        self.search.textChanged.connect(self._narrow)
        self.search.installEventFilter(self)
        self._narrow("")

    def _narrow(self, typed: str) -> None:
        key = fold(typed)
        found = [items.Option(name, name, "", pid) for pid, name, words in self.people
                 if not key or any(w.startswith(key) for w in [words, *words.split()])]
        self.list.show_rows(found or [Words("No one in People matches.", heading=False)])
        self.adjustSize()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt's name
        if watched is self.search and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Escape:
                self.close()
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab, Qt.Key.Key_Down, Qt.Key.Key_Up):
                return self.list.handle_key(key)
        return super().eventFilter(watched, event)

    def _chosen(self, o: items.Option) -> None:
        self.close()
        self.picked.emit(o.ref)

    def popup(self, at: QPoint) -> None:
        self.show()
        self.adjustSize()
        screen = QGuiApplication.screenAt(at) or self.screen() or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        self.move(max(area.left(), min(at.x(), area.right() - self.width())),
                  max(area.top(), min(at.y(), area.bottom() - self.height())))
        self.raise_()
        self.search.setFocus()


def _offer(run: ProposalsRun) -> tuple:
    """What a reading of the proposals offers, and what it stops: two readings alike in this settle alike."""
    report = run.report
    return (report.stopped, tuple((p.id, p.kind) for p in report.offered()),
            tuple(sorted({f.where for f in report.problems})))


class _Row(QFrame):
    """A row's card: a press on it is the window's (a pick with Ctrl or Shift, else the row with focus, opened when the
    press is on its words)."""

    def __init__(self, win: SettleWindow, row_id: str) -> None:
        super().__init__(objectName="mcRow")
        self.win, self.row_id = win, row_id
        self.words: QLabel | None = None
        self.box: QCheckBox | None = None
        self.accept: QPushButton | None = None
        self.reject: QPushButton | None = None
        self.why: QLineEdit | None = None

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if event.button() == Qt.MouseButton.LeftButton:
            hit = self.childAt(event.position().toPoint())
            self.win.row_pressed(self.row_id, event.modifiers(), hit is not None and hit is self.words)
            event.accept()
            return
        super().mousePressEvent(event)


class SettleWindow(QWidget):
    """The Settle proposals window: see the module's notes."""

    def __init__(self, browse: BrowseWindow) -> None:
        super().__init__(None, Qt.WindowType.Window)
        self.browse = browse
        self.setObjectName("browse")
        self.setStyleSheet(style_sheet())
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.resize(860, 820)
        self.meeting = self.title = ""
        self.run: ProposalsRun | None = None
        self.choices: dict[str, Choice] = {}
        self.merges: list[Merge] = []
        #: The follow-ups the owner added (release 5.299, PO7), in the order typed.
        self.added: list[Choice] = []
        self.picked: list[str] = []
        self.anchor: str | None = None
        self.current_row: str | None = None
        self.opened: str | None = None
        self.just_made: str | None = None  # a merge Ctrl+Z splits, until the next change to any row
        self.settled: tuple[meeting_file.Settled, str, object] | None = None
        self.content: QWidget | None = None
        self.empty: QWidget | None = None
        self.frames: dict[str, _Row] = {}
        self.editors: dict[str, QWidget] = {}
        self.filled: dict[str, str] = {}  # each opened field's text as it was filled: one still so keeps its stored value
        self.unread: dict[str, tuple[str, str]] = {}  # the opened row's Owner or Due that can't be read: (typed, why)
        self.popup: QFrame | None = None
        self._drawing = False  # a widget losing focus as the window is drawn again commits nothing
        # Since release 5.308 (decision 1490): while rows are drawn, one Model and one table of the rows' proposals serve
        # them all; the opened row's editors are known by the row they were drawn in, so drawing that row again (and only
        # it) starts them afresh; the turns a citation may link, worked out once per reading; and a spelling's words, kept
        # while the Model they were worked out from is the shared one.
        self._draw_model = None
        self._draw_by_id: dict[str, Proposal] | None = None
        self._editors_of: str | None = None
        self._turns: tuple[ProposalsRun, set[str]] | None = None
        self._spelt: tuple[object, dict[tuple[str, str], list[str]]] | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.toast = Toast(self)

    # ---- reading ----
    def load(self, meeting_id: str) -> None:
        """Read meeting-reconcile's proposals for the meeting and draw the window, or its empty state. What's typed in
        the window as it was is kept first, with the file it was typed for (never onto a row of the file read now)."""
        self._commit_typed()
        self.frames, self.editors, self.filled, self.unread = {}, {}, {}, {}
        self._editors_of, self._spelt = None, None
        self.meeting, self.settled = meeting_id, None
        self.picked, self.anchor, self.opened, self.just_made, self.current_row = [], None, None, None, None
        ctx, model = self.browse.ctx, self._model()
        t = model.tasks.get(meeting_id)
        self.title = t.title if t is not None else meeting_id
        self.setWindowTitle(f"Settle proposals · {self.title} · DocRepo")
        try:
            run = meeting_steps.read_proposals(self.browse.conn, ctx.data_root, ctx.settings, model, meeting_id)
        except PackError as e:
            self.run = None
            self._show_empty("The proposals can't be read", str(e), ())
            return
        self.run = run
        if run is None:
            self._show_empty("There's nothing to settle", "meeting-reconcile's proposals for this meeting aren't in "
                             "Copilot's folder.", ())
            return
        if meeting_file.is_settled(self.browse.conn, ctx.data_root, run.digest):
            self._show_empty("These proposals are settled", "What was accepted is made, and the settled file is kept in "
                             "Imports.", ())
            return
        if run.report.stopped or not run.report.offered():
            codes = tuple(dict.fromkeys(f.kind for f in run.report.problems))[:3]
            self._show_empty("The proposals can't be used", meeting_settle.code_words(codes[0]) if codes
                             else "It proposes nothing.", codes)
            return
        self.labels = tagged.read_labels(self.browse.conn)
        start = meeting_file.starting(run.report, run.mode)
        kept = meeting_file.load_choices(self.browse.conn, run.digest)
        self.choices = {k: kept.get(k, c) for k, c in start.items()}
        follow = {p.id for p in run.report.offered("follow-up")}
        merges, taken = [], set()
        for g in meeting_file.load_merges(self.browse.conn, run.digest):  # one that no longer fits the file is dropped
            if all(x in follow and x not in taken for x in g.rows):
                merges.append(g)
                taken.update(g.rows)
        self.merges = merges
        self.added = meeting_file.load_added(self.browse.conn, run.digest)
        self._draw()

    def current(self) -> bool:
        """The window shows the proposals as they are now: read, not the empty state, with the same digest."""
        run = self.run
        if run is None or self.empty is not None or self.settled is not None:
            return False
        try:
            now = meeting_record.read_proposals(self.browse.ctx.settings.copilot_folder, self.meeting)
        except PackError:
            return False
        return now is not None and meeting_file.digest(now) == run.digest

    def _set_content(self, widget: QWidget) -> None:
        if self.content is not None:
            self.content.hide()
            self.content.deleteLater()
        self.content = widget
        self.layout().addWidget(widget)
        widget.show()  # at once, not at Qt's queued show, so what's asked of it right after is so
        self.toast.raise_()

    # ---- the empty state (decision 1282) ----
    def _show_empty(self, title: str, why: str, codes: tuple[str, ...]) -> None:
        self.empty = page = QWidget(objectName="mcEmpty")
        self.frames, self.editors, self.filled, self.unread = {}, {}, {}, {}
        self._editors_of = None
        outer = QHBoxLayout(page)
        column = QWidget()
        column.setMaximumWidth(520)
        outer.addStretch(1)
        outer.addWidget(column, 4)
        outer.addStretch(1)
        lay = QVBoxLayout(column)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addStretch(2)
        lay.addWidget(QLabel(title, objectName="mcTitle"), 0, Qt.AlignmentFlag.AlignHCenter)
        line = QLabel(why, objectName="mcLine")
        line.setTextFormat(Qt.TextFormat.PlainText)
        line.setWordWrap(True)
        line.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(line)
        if codes:
            lay.addWidget(QLabel(", ".join(codes), objectName="mcCode"), 0, Qt.AlignmentFlag.AlignHCenter)
        if codes or title.startswith("There's nothing"):
            todo = QLabel(f"Nothing in it is offered. In VS Code, in a new chat, run /meeting-reconcile {self.meeting} "
                          "again; the meeting's page offers Settle when its new file is there.", objectName="mcGrey")
            todo.setWordWrap(True)
            todo.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            lay.addSpacing(6)
            lay.addWidget(todo)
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
        self._set_content(page)
        close.setFocus()

    def pack_path(self) -> str:
        return str(agent_pack.root_of(self.browse.ctx.data_root) / meeting_pack.FOLDER / self.meeting)

    def copy_path(self) -> None:
        QGuiApplication.clipboard().setText(self.pack_path())
        self.toast.say("The pack's path is copied.")

    # ---- what a row stands for ----
    def _by_id(self) -> dict[str, Proposal]:
        """Every row's proposal by its ID: the file's offered, and since release 5.299 the owner's added ones (PO7)."""
        if self.run is None:
            return {}
        if self._draw_by_id is not None:  # rows being drawn (release 5.308): worked out once for them all
            return self._draw_by_id
        return {**{p.id: p for p in self.run.report.offered()}, **{c.id: meeting_file.added_proposal(c) for c in self.added}}

    def _model(self):
        """The shared Model; while rows are drawn, the one read when the drawing began (release 5.308, F8)."""
        return self._draw_model if self._draw_model is not None else self.browse.model()

    def added_of(self, row_id: str) -> Choice | None:
        """An owner's follow-up's choice (PO7), by its ID."""
        return next((c for c in self.added if c.id == row_id), None)

    def merge_of(self, row_id: str) -> Merge | None:
        return next((g for g in self.merges if g.id == row_id), None)

    def choice(self, row_id: str) -> Choice:
        g = self.merge_of(row_id)
        if g is not None:
            return g.choice
        return self.added_of(row_id) or self.choices.get(row_id) or Choice(row_id)

    def values(self, row_id: str, edits_too: bool = True) -> tuple[meeting_file._Row, list[str]]:
        """A row's values as Settle would make them (``meeting_file._row``, ``_merged``), and what Settle would refuse in
        it; without ``edits_too``, as proposed (what an edit is compared with)."""
        model, by_id = self._model(), self._by_id()
        g = self.merge_of(row_id)
        if g is not None:
            return meeting_file._merged(model, self.meeting, g if edits_too else replace(g, choice=Choice(g.id, g.choice.accepted)),
                                        by_id)
        c = self.choice(row_id)
        return meeting_file._row(model, self.meeting, by_id[row_id], c if edits_too else Choice(row_id, c.accepted))

    def kind_of(self, row_id: str) -> str:
        return "follow-up" if self.merge_of(row_id) is not None else self._by_id()[row_id].kind

    def order(self) -> list[str]:
        """Every row the window offers, in its order (a merge in its first row's place)."""
        assert self.run is not None
        return [x for part in meeting_settle.parts(self.run.report, self.merges, self.added) if part.key != STOPPED
                for x in part.rows]

    def pickable(self, row_id: str) -> bool:
        """A follow-up of its own, not rejected (decisions 1383 and 1384), and not one the owner added (PO7: Make one task
        is for the file's)."""
        return (self.merge_of(row_id) is None and row_id in self._by_id() and self.kind_of(row_id) == "follow-up"
                and not meeting_file.is_added(row_id) and self.choice(row_id).accepted is not False)

    def undecided(self) -> list[str]:
        return [x for x in self.order() if self.choice(x).accepted is None]

    # ---- the window ----
    def _draw(self) -> None:
        """The window drawn again from its state, the scroll kept: a Why not? typed and not yet kept is kept first, as
        drawing again takes its box away."""
        run = self.run
        assert run is not None
        self._commit_why()
        keep = self.scroll.verticalScrollBar().value() if self.content is not None and self.empty is None and \
            getattr(self, "scroll", None) is not None and self.settled is None else 0
        self.empty = None
        self._drawing = True
        self._drawn_from()
        try:
            self._build(run, keep)
        finally:
            self._drawing = False
            self._draw_model = self._draw_by_id = None
        self.setFocus()

    def _drawn_from(self) -> None:
        """One Model and one table of the rows' proposals for the rows about to be drawn (release 5.308, F8)."""
        self._draw_by_id = None
        self._draw_model = self.browse.model()
        self._draw_by_id = self._by_id()

    def _redraw_rows(self, ids: list[str | None]) -> None:
        """Only these rows drawn again (release 5.308, decision 1490), each where its card was, then the counts, the row
        with focus and the picks shown again: what a choice, a row opened or closed, or a row's people, Under or person
        changes is the row's own (the parts, their order and their heads don't depend on any of them). The whole window
        is drawn when it isn't showing the rows, or a row isn't drawn yet. A Why not? typed and not yet kept is kept
        first, as ``_draw`` does; the opened row's editors start afresh when the row they were drawn in is drawn again."""
        rows = [x for x in dict.fromkeys(ids) if x]
        if self.run is None or self.settled is not None or self.empty is not None or self.content is None \
                or any(x not in self.frames for x in rows):
            self._draw()
            return
        self._commit_why()
        self._drawn_from()
        try:
            self._drawing = True
            try:
                if self._editors_of in rows:
                    self.editors, self._editors_of = {}, None
                    self.filled = {k: v for k, v in self.filled.items() if k.startswith("why:")}
                for row_id in rows:
                    self.filled.pop(f"why:{row_id}", None)
                    old = self.frames[row_id]
                    lay = old.parentWidget().layout()
                    at = lay.indexOf(old)
                    new = self._row(row_id)
                    lay.insertWidget(at, new)
                    new.show()  # at once, not at Qt's queued show, so what's asked of it right after is so
                    lay.removeWidget(old)
                    old.hide()
                    old.deleteLater()
            finally:
                self._drawing = False
            self._counts()
            self._show_current()
            self._show_picks()
        finally:
            self._draw_model = self._draw_by_id = None
        self.setFocus()

    def _build(self, run: ProposalsRun, keep: int) -> None:
        self.frames, self.editors, self.filled = {}, {}, {}
        self._editors_of = None
        page = QWidget(objectName="mcPage")
        root = QVBoxLayout(page)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._header(run))
        self.scroll = QScrollArea(objectName="mcScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        body = QWidget(objectName="mcBody")
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(24, 12, 24, 24)
        self.body.setSpacing(8)
        self.parts: dict[str, QWidget] = {}
        if self.settled is not None:
            self.body.addWidget(self._settled_panel())
        else:
            add_drawn = False
            for part in meeting_settle.parts(run.report, self.merges, self.added):
                if part.key not in meeting_settle.FOLLOW_UP_PARTS and not add_drawn:
                    self.body.addLayout(self._add_line())
                    add_drawn = True
                self._part(part)
            if not add_drawn:
                self.body.addLayout(self._add_line())
        self.body.addStretch(1)
        self.scroll.setWidget(body)
        root.addWidget(self.scroll, 1)
        if self.settled is None:
            root.addWidget(self._footer())
        self._set_content(page)
        if self.settled is None:
            self._counts()
            self._show_current()
            self._show_picks()
            scroll = self.scroll
            scroll.verticalScrollBar().setValue(keep)
            QTimer.singleShot(0, scroll, lambda: scroll.verticalScrollBar().setValue(keep))  # once it's laid out

    def reveal(self, row_id: str | None) -> None:
        """Scroll a row into view, now and once the window is laid out."""
        frame = self.frames.get(row_id or "")
        if frame is None:
            return
        self.scroll.ensureWidgetVisible(frame)
        scroll = self.scroll
        QTimer.singleShot(0, frame, lambda: scroll.ensureWidgetVisible(frame))

    def _header(self, run: ProposalsRun) -> QWidget:
        head = QWidget(objectName="mcHead")
        lay = QVBoxLayout(head)
        lay.setContentsMargins(24, 18, 24, 10)
        lay.setSpacing(4)
        lay.addWidget(QLabel(f"Proposals from {self.title}", objectName="mcTitle"))
        kept = meeting_steps.kept_words(run.kept, self.browse.ctx.now().date())
        rest = "" if self.settled is not None else " Nothing is made until you press Settle; what you pick is kept if you close."
        line = QLabel(kept + rest, objectName="mcLine")
        line.setWordWrap(True)
        line.setTextFormat(Qt.TextFormat.PlainText)
        lay.addWidget(line)
        strip = QHBoxLayout()
        strip.setSpacing(6)
        self.jumps: dict[str, QPushButton] = {}
        for name, _keys in STRIP:
            b = QPushButton(name, objectName="mcJump")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _=False, n=name: self.jump(n))
            strip.addWidget(b)
            self.jumps[name] = b
        strip.addStretch(1)
        hint = QLabel("One page: these jump to each part", objectName="mcGrey")
        strip.addWidget(hint)
        lay.addSpacing(6)
        lay.addLayout(strip)
        if self.settled is not None:  # the Settled panel has no parts to jump to
            for w in (*self.jumps.values(), hint):
                w.hide()
        return head

    def jump(self, name: str) -> None:
        keys = dict(STRIP).get(name, ())
        w = next((self.parts[k] for k in keys if k in self.parts), None)
        if w is not None:
            self.scroll.verticalScrollBar().setValue(max(0, w.y() - 8))

    def _part(self, part: meeting_settle.Part) -> None:
        box = QWidget(objectName="mcPart")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 10, 0, 0)
        lay.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(QLabel(f"{part.head.upper()} · {len(part.rows)}", objectName="mcPartHead"))
        head.addSpacing(8)
        head.addWidget(QLabel(part.note, objectName="mcPartNote"))
        head.addStretch(1)
        lay.addLayout(head)
        self.body.addWidget(box)
        self.parts[part.key] = box
        if part.key == STOPPED:
            for x in part.rows:
                lay.addWidget(self._stopped_row(x))
            return
        for x in part.rows:
            lay.addWidget(self._row(x))

    # ---- a row ----
    def _rich(self, words: str, name: str) -> QLabel:
        label = QLabel(words, objectName=name)
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
        label.linkHovered.connect(self._hovered)
        label.linkActivated.connect(self._clicked)
        return label

    def _cites(self, cites: list[str]) -> str:
        """Citations as links: a turn shows its words on hover (1273); ``N`` is Notes, opening the meeting's page (1287)."""
        out = []
        for c in cites:
            if c.upper() == "N":
                out.append('<a href="notes:">Notes</a>')
            elif c.upper() in self._turn_ids():
                out.append(f'<a href="turn:{_esc(c)}">{_esc(c)}</a>')
            else:
                out.append(_esc(c))
        return " ".join(out)

    def _turn_ids(self) -> set[str]:
        """The turns a citation links, worked out once per reading of the file (release 5.308, F8)."""
        run = self.run
        if run is None:
            return set()
        if self._turns is None or self._turns[0] is not run:
            self._turns = (run, {t.id.upper() for t in run.turn_list()})
        return self._turns[1]

    def turn_tip(self, turn_id: str) -> str:
        """A cited turn's words for its hover, from the clean transcript when there is one (1273)."""
        run = self.run
        return turn_tip_html(run.turn_list(), turn_id, run.confirmed) if run is not None else ""

    def _hovered(self, href: str) -> None:
        if href.startswith("turn:"):
            QToolTip.showText(QCursor.pos(), self.turn_tip(href[5:]), self)
        elif href.startswith("notes:"):
            QToolTip.showText(QCursor.pos(), "Opens the meeting's notes", self)
        else:
            QToolTip.hideText()

    def _clicked(self, href: str) -> None:
        if href.startswith("turn:"):
            QToolTip.showText(QCursor.pos(), self.turn_tip(href[5:]), self)
        elif href.startswith("notes:"):
            self.browse.go_task(self.meeting)
            bring_to_front(self.browse)
        elif href.startswith("pick:"):
            self.pick_person(href[5:])

    def _badge(self, words: str, name: str, value: str) -> QLabel:
        b = QLabel(words, objectName=name)
        b.setTextFormat(Qt.TextFormat.PlainText)
        b.setProperty("tone", value)
        return b

    def _switch(self, frame: _Row, row_id: str) -> QWidget:
        """Accept and Reject as one switch, neither down for no choice yet (1284)."""
        w = QFrame(objectName="msSwitch")
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        accepted = self.choice(row_id).accepted
        for words, name, on, value in (("Accept", "msAccept", accepted is True, True), ("Reject", "msReject", accepted is False, False)):
            b = QPushButton(words, objectName=name)
            b.setIcon(icon("tick" if value else "close", size=12))
            b.setCheckable(True)
            b.setChecked(on)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip("A" if value else "R")
            b.clicked.connect(lambda _=False, rid=row_id, v=value: self.set_choice(rid, v))
            lay.addWidget(b)
            if value:
                frame.accept = b
            else:
                frame.reject = b
        return w

    def _row(self, row_id: str) -> _Row:
        frame = _Row(self, row_id)
        frame.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(5)
        self.frames[row_id] = frame
        kind, c = self.kind_of(row_id), self.choice(row_id)
        g = self.merge_of(row_id)
        p = self._by_id().get(row_id) or self._by_id()[g.rows[0]]  # type: ignore[union-attr]
        r, wrong = self.values(row_id)
        top = QHBoxLayout()
        top.setSpacing(10)
        if kind == "follow-up" and g is None and not meeting_file.is_added(row_id):
            box = QCheckBox()
            box.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            box.setAccessibleName(f"Pick {row_id}")
            box.clicked.connect(lambda on, rid=row_id: self.set_picked(rid, on))
            frame.box = box
            top.addWidget(box, 0, Qt.AlignmentFlag.AlignTop)
        words = QLabel(self._words_of(row_id, p, r), objectName="msWords")
        words.setTextFormat(Qt.TextFormat.PlainText)
        words.setWordWrap(True)
        words.setCursor(Qt.CursorShape.PointingHandCursor)
        words.setToolTip("Click or F2 to edit it")
        frame.words = words
        top.addWidget(words, 1)
        if g is not None:
            top.addWidget(self._badge(f"{len(g.rows)} follow-ups in one", "msMerged", ""), 0, Qt.AlignmentFlag.AlignTop)
        top.addWidget(self._switch(frame, row_id), 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(top)
        if self.opened == row_id:
            self._editors_of = row_id
            lay.addWidget(self._opened(row_id, kind, p, r, g))
        else:
            if kind == "follow-up" and r.background:
                lay.addWidget(self._background(r.background))
            lay.addLayout(self._facts(row_id, kind, p, r, g))
            if kind == "spelling":
                for line in self._spelling_goes(row_id, p, c):
                    said = QLabel(line, objectName="mcGrey")
                    said.setTextFormat(Qt.TextFormat.PlainText)
                    said.setWordWrap(True)
                    lay.addWidget(said)
        self._warnings(lay, row_id, p, wrong if c.accepted else [])
        if c.accepted is False:
            lay.addLayout(self._why_not(frame, row_id, c))
        return frame

    def _spelling_goes(self, row_id: str, p: Proposal, c: Choice) -> list[str]:
        """``meeting_settle.spelling_goes`` for a spelling's row, kept while the shared Model it was worked out with is the
        same one and the row's choice is as it was (release 5.308, F8: it reads every glossary label's spellings). The
        labels are the ones read when the file was."""
        model = self._model()
        if self._spelt is None or self._spelt[0] is not model:
            self._spelt = (model, {})
        key = (row_id, repr(c))
        found = self._spelt[1].get(key)
        if found is None:
            found = self._spelt[1][key] = meeting_settle.spelling_goes(p, c, model.people, self.labels)
        return list(found)

    def _words_of(self, row_id: str, p: Proposal, r: meeting_file._Row) -> str:
        if p.kind == "spelling":
            return " ".join((self.choice(row_id).text or p.text).split())
        return r.words or p.text or (NO_WORDS if p.source == meeting_file.OWNER else "")

    def _background(self, text: str) -> QLabel:
        """A follow-up's background in the second grey, its citations as turn chips (1381)."""
        cites = [m.group(1).upper() for m in _CITE.finditer(text)]
        words = _CITE.sub("", text).strip()
        label = self._rich(f'{_esc(words)} <span style="font-family:Consolas">{self._cites(list(dict.fromkeys(cites)))}</span>',
                           "msBackground")
        return label

    def _facts(self, row_id: str, kind: str, p: Proposal, r: meeting_file._Row, g: Merge | None) -> QHBoxLayout:
        """The row's line of facts: a follow-up's owner, due, badge, citations and where it goes; a decision's label; a
        question's person; a spelling's badge and citations."""
        model = self._model()
        line = QHBoxLayout()
        line.setSpacing(8)
        if kind == "follow-up":
            who = model.person_name(r.owner) if r.owner and r.owner in model.people else NO_ONE
            line.addWidget(self._badge(who, "msWho", "" if r.owner else "none"))
            if r.due:
                line.addWidget(QLabel(self._day(r.due), objectName="mcGrey"))
        elif kind == "decision":
            line.addWidget(self._badge(p.label, "msBadge", "label"))
        elif kind == "question":
            if r.person and r.person in model.people:
                line.addWidget(self._badge(model.person_name(r.person), "msWho", ""))
            else:
                pick = QPushButton("Pick who", objectName="mcPick")
                pick.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                pick.setIcon(icon("chevron-down", size=12))
                pick.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
                pick.clicked.connect(lambda _=False, rid=row_id: self.pick_person(rid))
                line.addWidget(pick)
        if p.source == meeting_file.OWNER:  # the owner's own (PO7): no source to weigh, no citations
            line.addWidget(self._badge(ADDED_BADGE, "msBadge", ""))
            where = self._where(kind, r)
            if where:
                w = QLabel(where, objectName="mcGrey")
                w.setTextFormat(Qt.TextFormat.PlainText)
                line.addWidget(w)
            line.addStretch(1)
            return line
        sources = [self._by_id()[x].source for x in g.rows] if g is not None else [p.source]
        source = meeting_file._cautious(sources)
        line.addWidget(self._badge(source, "msBadge", SOURCE_TONE.get(source, "")))
        cites = list(dict.fromkeys(x for q in ([self._by_id()[x] for x in g.rows] if g is not None else [p]) for x in q.cites))
        line.addWidget(self._rich(f'<span style="font-family:Consolas">{self._cites(cites)}</span>', "mcTurns"))
        where = self._where(kind, r)
        if where:
            w = QLabel(where, objectName="mcGrey")
            w.setTextFormat(Qt.TextFormat.PlainText)
            line.addWidget(w)
        line.addStretch(1)
        return line

    def _day(self, iso: str) -> str:
        try:
            return day_words(date.fromisoformat(iso))
        except ValueError:
            return iso

    def _where(self, kind: str, r: meeting_file._Row) -> str:
        model = self._model()
        if kind == "follow-up":
            t = model.tasks.get(r.under)
            return f"under {t.title}" if t is not None else ""
        if kind == "decision":
            return REGISTER
        if kind == "question" and r.person in model.people:
            return f"→ {model.person_name(r.person)}'s agenda"
        return ""

    def _warnings(self, lay: QVBoxLayout, row_id: str, p: Proposal, wrong: list[str]) -> None:
        """The check's warnings under the row, in the caution colour (1280), each with its code; then what Settle would
        refuse in it as it stands."""
        g = self.merge_of(row_id)
        ids = set(g.rows) if g is not None else {row_id}
        assert self.run is not None
        items_ = self.run.report.proposals.items if self.run.report.proposals else []
        places = ids | {f"items[{i}]" for i, q in enumerate(items_) if q.id in ids}
        for f in self.run.report.warnings:
            if f.where in places:
                fix = ' <a href="pick:' + _esc(row_id) + '">Pick who</a>' if f.kind == meeting_record.PERSON_NOT_IN_PEOPLE else ""
                code = (f'<span style="font-family:Consolas;color:{tokens.colour("text3")}">'
                        f'{_esc(f.kind).replace("-", chr(0x2011))}</span>')
                lay.addWidget(self._rich(f"{_esc(meeting_settle.code_words(f.kind))}{fix} {code}", "mcWarn"))
        for w in wrong:
            label = QLabel(w, objectName="mcWarn")
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            lay.addWidget(label)

    def _why_not(self, frame: _Row, row_id: str, c: Choice) -> QHBoxLayout:
        """A rejected row's "Why not?" (1290), kept with the rejection."""
        line = QHBoxLayout()
        line.setSpacing(8)
        why = QLineEdit(placeholderText="Why not? In a few words")
        why.setText(c.reason)
        self.filled[f"why:{row_id}"] = c.reason
        why.setAccessibleName("Why not?")
        digest = self.run.digest if self.run is not None else ""
        why.editingFinished.connect(lambda rid=row_id, box=why, d=digest: self._edit(rid, digest=d, reason=box.text().strip()))
        frame.why = why
        line.addWidget(QLabel("Why not?", objectName="msField"))
        line.addWidget(why, 1)
        line.addWidget(QLabel("kept, to tune the agents", objectName="mcGrey"))
        return line

    def _stopped_row(self, where: str) -> QFrame:
        """A stopped item (1281): what and where, the reason in words and its codes; never its own words."""
        assert self.run is not None
        items_ = self.run.report.proposals.items if self.run.report.proposals else []
        index = next((i for i, q in enumerate(items_) if (q.id or f"items[{i}]") == where and not q.ok), None)
        places = {where} | ({f"items[{index}]"} if index is not None else set())
        found = [f for f in self.run.report.problems if f.where in places]
        q = items_[index] if index is not None else None
        kind = q.kind if q is not None and q.kind else "item"
        what = f"{kind.capitalize()} {where}" if q is not None and q.id else f"An item, number {index + 1 if index is not None else '?'} in the file"
        row = QFrame(objectName="mcRow")
        lay = QHBoxLayout(row)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(10)
        lay.addWidget(QLabel("⊘", objectName="mcStop"))
        name = QLabel(what, objectName="mcLabel")
        name.setTextFormat(Qt.TextFormat.PlainText)
        lay.addWidget(name)
        said = QLabel(meeting_settle.code_words(found[0].kind) if found else "", objectName="mcGrey")
        said.setWordWrap(True)
        lay.addWidget(said, 1)
        lay.addWidget(QLabel(", ".join(dict.fromkeys(f.kind for f in found)), objectName="mcCode"))
        return row

    # ---- an opened row (1288, 1382) ----
    def _opened(self, row_id: str, kind: str, p: Proposal, r: meeting_file._Row, g: Merge | None) -> QWidget:
        box = QWidget(objectName="msOpened")
        grid = QGridLayout(box)
        grid.setContentsMargins(0, 4, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        model = self._model()
        n = 0

        def field(label: str, widget: QWidget) -> None:
            nonlocal n
            grid.addWidget(QLabel(label, objectName="msField"), n, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(widget, n, 1)
            n += 1

        def fill(name: str, widget: QLineEdit | QPlainTextEdit, text: str) -> None:
            """A field filled with its row's value, that text remembered: a field still so when the row is kept keeps
            its stored value, unread (so a Due shown as "Thu 10 Dec" is never read back as next year's)."""
            self.filled[name] = text
            shown = self.unread[name][0] if name in self.unread else text  # what was typed and can't be read, kept
            if isinstance(widget, QPlainTextEdit):
                widget.setPlainText(shown)
            else:
                widget.setText(shown)
            self.editors[name] = widget

        def unread_line(name: str) -> None:
            """The plain line under Owner or Due saying what can't be read in it, shown only then."""
            nonlocal n
            said = QLabel(objectName="msUnread")
            said.setTextFormat(Qt.TextFormat.PlainText)
            said.setWordWrap(True)
            self.editors[f"{name}:said"] = said
            grid.addWidget(said, n, 1)
            n += 1

        if kind != "spelling":
            words = QLineEdit()
            fill("words", words, r.words)
            words.setAccessibleName("Its words")
            words.editingFinished.connect(self._commit_open)
            words.installEventFilter(self)
            field("Words", words)
        if kind == "follow-up":
            owner = WhoEdit(self._names())
            owner.setPlaceholderText("No one yet")
            fill("owner", owner, model.person_name(r.owner) if r.owner and r.owner in model.people else "")
            owner.editingFinished.connect(self._commit_open)
            field("Owner", owner)
            unread_line("owner")
            due = DueEdit(lambda: self.browse.ctx.now().date())
            fill("due", due, self._day(r.due) if r.due else "")
            due.editingFinished.connect(self._commit_open)
            field("Due", due)
            unread_line("due")
            under = QPushButton(f"# {model.tasks[r.under].title}" if r.under in model.tasks else "Pick a task", objectName="mcPick")
            under.setIcon(icon("chevron-down", size=12))
            under.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            under.clicked.connect(lambda _=False, rid=row_id: self.pick_under(rid))
            self.editors["under"] = under
            field("Under", under)
            background = QPlainTextEdit()
            fill("background", background, r.background)
            background.setFixedHeight(64)
            background.setAccessibleName("Background: why it's asked")
            background.installEventFilter(self)
            field("Background", background)
            if g is not None:
                field("In its notes", self._lines(g))
            people = QWidget()
            pl = QHBoxLayout(people)
            pl.setContentsMargins(0, 0, 0, 0)
            pl.setSpacing(6)
            for pid in r.people:
                chip = QPushButton(f"{model.person_name(pid) if pid in model.people else pid}  ×", objectName="mcOption")
                chip.setToolTip("Take them off")
                chip.clicked.connect(lambda _=False, rid=row_id, x=pid: self.set_people(rid, [y for y in r.people if y != x]))
                pl.addWidget(chip)
            add = QPushButton("+ Add", objectName="mcLink")
            add.clicked.connect(lambda _=False, rid=row_id: self.pick_person(rid, people=True))
            pl.addWidget(add)
            pl.addStretch(1)
            field("People", people)
            more = QPlainTextEdit()  # lines kept: a merged row's more info is its rows', a line each
            fill("more", more, r.more)
            more.setPlaceholderText("Anything more, for its item on the meeting")
            more.setFixedHeight(52)
            more.setAccessibleName("More info")
            more.installEventFilter(self)
            field("More info", more)
            notes = []
            base = self.values(row_id, edits_too=False)[0]
            if not base.owner and r.owner:
                notes.append("Owner was no one yet")
            if g is not None:
                notes.append("Owner, due and Under from the first row")
            notes.append("its people and more info go in its item on the meeting")
            grid.addWidget(QLabel(" · ".join(notes), objectName="mcGrey"), n, 1)
            n += 1
            if meeting_file.is_added(row_id):
                remove = QPushButton("Remove", objectName="mcLink")
                remove.setToolTip("Take this follow-up you added away")
                remove.clicked.connect(lambda _=False, rid=row_id: self.remove_added(rid))
                self.editors["remove"] = remove
                grid.addWidget(remove, n, 1, Qt.AlignmentFlag.AlignLeft)
                n += 1
            if g is not None:
                split = QPushButton(f"Split back into {len(g.rows)}", objectName="mcLink")
                split.setToolTip("Puts the rows back as they were, each with its own choice")
                split.clicked.connect(lambda _=False, gid=g.id: self.split(gid))
                self.editors["split"] = split
                grid.addWidget(split, n, 1, Qt.AlignmentFlag.AlignLeft)
                n += 1
        elif kind == "question":
            person = QPushButton(model.person_name(r.person) if r.person in model.people else "Pick who", objectName="mcPick")
            person.setIcon(icon("chevron-down", size=12))
            person.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            person.clicked.connect(lambda _=False, rid=row_id: self.pick_person(rid))
            self.editors["person"] = person
            field("Ask", person)
        elif kind == "spelling":
            term = QLineEdit()
            fill("term", term, r.term)
            term.editingFinished.connect(self._commit_open)
            field("Term", term)
            written = QLineEdit()
            fill("also_written", written, ", ".join(r.also_written))
            written.setPlaceholderText("Other ways it's written, comma-separated")
            written.editingFinished.connect(self._commit_open)
            field("Also written", written)
            heard = QLineEdit()
            fill("heard_as", heard, ", ".join(r.heard_as))
            heard.setPlaceholderText("How a transcript misheard it, comma-separated")
            heard.editingFinished.connect(self._commit_open)
            field("Heard as", heard)
        grid.setColumnStretch(1, 1)
        self._mark_unread()
        return box

    def _lines(self, g: Merge) -> QWidget:
        """A merge's rows as its checklist lines (1388): each with its badge, citations, owner and due."""
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        model, by_id = self._model(), self._by_id()
        for x in g.rows:
            r = meeting_file._row(model, self.meeting, by_id[x], g.before.get(x) or Choice(x))[0]
            who = " · ".join(y for y in (model.person_name(r.owner) if r.owner in model.people else "",
                                         self._day(r.due) if r.due else "") if y)
            line = (f"☐ {_esc(r.words)} <span style=\"color:{tokens.colour('text3')}\">{_esc(by_id[x].source)} "
                    f"<span style=\"font-family:Consolas\">{self._cites(by_id[x].cites)}</span>"
                    f"{' · ' + _esc(who) if who else ''}</span>")
            lay.addWidget(self._rich(line, "mcWords"))
        return box

    def _names(self) -> items.Names:
        from docrepo.save import item_names

        return item_names(self._model(), self.browse.ctx.settings)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt's name
        if event.type() == QEvent.Type.FocusOut and watched in (self.editors.get("background"), self.editors.get("more")):
            self._commit_open()
        elif watched is self.editors.get("words") and event.type() == QEvent.Type.KeyPress and self.just_made is not None \
                and self.opened == self.just_made and event.key() == Qt.Key.Key_Z \
                and event.modifiers() == Qt.KeyboardModifier.ControlModifier \
                and not watched.isModified():  # Ctrl+Z right after Make one task, its words not typed over (1390)
            self.split(self.just_made)
            return True
        return super().eventFilter(watched, event)

    def _commit_open(self) -> bool:
        """What's typed in the opened row kept as its edits (True when an edit was kept: release 5.308). Only a field edited since it was filled is read (one as it
        was keeps its stored value), each compared with the row as proposed (an edit back to that is no edit). Owner is
        one name in People (blank for no one), Due in words; one of them that can't be read isn't kept, and stays in its
        box, marked, with a line saying why (``unread``), so the row stays open and Settle waits until it's fixed or put
        back."""
        row_id = self.opened
        if row_id is None or not self.editors or self.run is None or self.settled is not None or self._drawing:
            return False
        try:
            kind = self.kind_of(row_id)
            base = self.values(row_id, edits_too=False)[0]
        except KeyError:
            return False
        change: dict[str, object] = {}
        read: list[str] = []

        def edited(name: str) -> str | None:
            """The field's text when it's been changed since it was filled, else None."""
            w = self.editors.get(name)
            if isinstance(w, QPlainTextEdit):
                text = w.toPlainText()
            elif isinstance(w, QLineEdit):
                text = w.text()
            else:
                return None
            return None if text == self.filled.get(name) else text

        def one_line(text: str) -> str:
            return " ".join(text.split())

        words = edited("words")
        if words is not None and kind != "spelling":
            change["text"] = None if one_line(words) == base.words else one_line(words)
            read.append("words")
        unread: dict[str, tuple[str, str]] = {}
        if kind == "follow-up":
            owner = edited("owner")
            if owner is not None:
                got, why = self._read_owner(owner)
                if why:
                    unread["owner"] = (owner, why)
                else:
                    change["owner"] = None if (got or None) == (base.owner or None) else got
                    read.append("owner")
            due = edited("due")
            if due is not None:
                if not due.strip():
                    change["due"] = None if not base.due else ""
                    read.append("due")
                else:
                    r = read_due(due, self.browse.ctx.now().date())
                    if r.ok:
                        change["due"] = None if r.iso == base.due else r.iso
                        read.append("due")
                    else:
                        why = (r.problem or "Can't read that as a date").rstrip(".")
                        unread["due"] = (due, f"Due: {why}. Fix it or put it back.")
            background = edited("background")
            if background is not None:
                background = one_line(background)
                change["background"] = None if background == base.background else background
                read.append("background")
                bad = [x for x in meeting_file.cites_of(background)[1] if x not in self.run.known_turns()]
                if bad:
                    self.toast.say(f"The background cites {', '.join(bad)}, which the meeting hasn't got: Settle refuses "
                                   "it until it's taken out.", error=True)
            more = edited("more")
            if more is not None:  # its lines kept, as a merged row's are
                more = "\n".join(x.rstrip() for x in more.strip().splitlines())
                change["more_info"] = None if more == base.more else more
                read.append("more")
        elif kind == "spelling":
            term = edited("term")
            if term is not None:
                change["term"] = None if one_line(term) == base.term else one_line(term)
                read.append("term")
            for name in ("also_written", "heard_as"):
                text = edited(name)
                if text is not None:  # comma-separated, as the box says
                    values = [one_line(x) for x in text.split(",") if x.strip()]
                    change[name] = None if values == getattr(base, name) else values
                    read.append(name)
        if unread != self.unread:
            self.unread = unread
            self._mark_unread()
        kept = self._edit(row_id, **change)
        for name in read:  # kept now: its text is the stored value's
            w = self.editors.get(name)
            self.filled[name] = w.toPlainText() if isinstance(w, QPlainTextEdit) else w.text() if isinstance(w, QLineEdit) \
                else self.filled.get(name, "")
        return kept

    def _read_owner(self, text: str) -> tuple[str, str]:
        """An Owner typed: one person in People ("" for no one), or why it can't be read."""
        found, unknown = pt.people_of(text, self._names())
        if unknown:
            names = ", ".join(f"“{x}”" for x in unknown)
            verb = "isn't" if len(unknown) == 1 else "aren't"
            return "", f"Owner can't be read: {names} {verb} in People. Add them there first, or put it back."
        if len(found) > 1:
            return "", "A task has one owner: keep one name here; the others can go in People below."
        return (found[0][0] if found else ""), ""

    def _mark_unread(self) -> None:
        """The opened row's Owner and Due boxes marked, and their lines shown, while they can't be read."""
        for name in ("owner", "due"):
            box, said = self.editors.get(name), self.editors.get(f"{name}:said")
            if box is None or said is None:
                continue
            bad = self.unread.get(name)
            if bool(box.property("unread")) != (bad is not None):
                box.setProperty("unread", bad is not None)
                box.style().unpolish(box)
                box.style().polish(box)
            said.setText(bad[1] if bad else "")
            said.setVisible(bad is not None)

    def _say_unread(self, then: str) -> None:
        """Why the opened row can't be left yet: its Owner or Due can't be read. The row shown, its box given the keyboard."""
        names = " and ".join({"owner": "Owner", "due": "Due"}[x] for x in self.unread)
        self.toast.say(f"{self.opened}'s {names} can't be read, so {then}: fix it or put it back.", error=True)
        self.reveal(self.opened)
        box = self.editors.get(next(iter(self.unread)))
        if box is not None:
            box.setFocus()

    # ---- changes ----
    def _save(self) -> None:
        """The choices, merges and added follow-ups kept, as one change (release 5.308, decision 1490). They're in
        ``app_state``, which no Model reads, so the shared Model is kept as it is (``AppContext.rolled_back``, as
        ``keep_state`` keeps a window's own state)."""
        assert self.run is not None
        conn, key = self.browse.conn, self.run.digest
        choices, merges, added = self.choices, self.merges, self.added

        def keep() -> None:
            with db.transaction(conn):
                meeting_file.save_choices(conn, key, choices)
                meeting_file.save_merges(conn, key, merges)
                meeting_file.save_added(conn, key, added)

        self.browse.ctx.rolled_back(keep)

    def _commit_why(self) -> None:
        """Every rejected row's Why not? kept as it's typed now: Settle and drawing again take no focus from it, so its
        box may not have finished editing. A box still as it was filled is left alone, so a reason kept since it was
        drawn stays."""
        if self.run is None or self.settled is not None or self._drawing:
            return
        for row_id, frame in list(self.frames.items()):
            if frame.why is not None and self.choice(row_id).accepted is False:
                text = frame.why.text().strip()
                if text != self.filled.get(f"why:{row_id}", "").strip() and text != self.choice(row_id).reason:
                    self._edit(row_id, reason=text)

    def _commit_typed(self) -> None:
        """What's typed and not yet kept: the opened row's fields and every Why not?."""
        self._commit_open()
        self._commit_why()

    def _edit(self, row_id: str, redraw: bool = False, digest: str | None = None, **change: object) -> bool:
        """A row's edit kept at once (1279): its choice, or a merge's own. Nothing while the window is being drawn (a box
        losing focus as it goes), and nothing from a box made for another reading of the file (``digest``). Since release
        5.308 nothing either, whole drawing included, when it changes nothing (A on a row already accepted: the row
        shows that already). True when it was kept."""
        if self.run is None or self.settled is not None or self._drawing:
            return False
        if digest is not None and digest != self.run.digest:
            return False
        g = self.merge_of(row_id)
        before = self.choice(row_id)
        after = replace(before, **change)  # type: ignore[arg-type]
        if after == before:
            return False
        if g is not None:
            g.choice = after
        elif meeting_file.is_added(row_id):
            self.added = [after if c.id == row_id else c for c in self.added]
        else:
            self.choices[row_id] = after
        self.just_made = None
        self._save()
        if redraw:
            self._draw()
        else:
            self._counts()
        return True

    def _show_choice(self, row_id: str) -> None:
        """A row's switch as its choice is: a click on a switch already down lets Qt's checkable button go up, and when
        that changes nothing the row isn't drawn again (release 5.308)."""
        frame = self.frames.get(row_id)
        accepted = self.choice(row_id).accepted
        for b, on in ((frame.accept, accepted is True), (frame.reject, accepted is False)) if frame is not None else ():
            if b is not None and b.isChecked() != on:
                b.setChecked(on)

    def set_choice(self, row_id: str, accepted: bool | None) -> bool:
        """Accept or Reject a row (1284, 1296); a question with no one in People to ask can't be accepted (1291). A row
        picked and rejected is unpicked (1384). Since release 5.308 (decision 1490) only the row is drawn again, and
        nothing when the choice is as it was."""
        if self.run is None or row_id not in self.order():
            return False
        typed = self._commit_open()
        if accepted and self.kind_of(row_id) == "question" and self.values(row_id)[0].person not in self._model().people:
            self.toast.say(NEEDS_PERSON, error=True)
            self._draw()
            return False
        if accepted is False and row_id in self.picked:
            self.picked.remove(row_id)
        self.current_row = row_id
        if self._edit(row_id, accepted=accepted):
            self._redraw_rows([row_id, self.opened if typed else None])
        elif typed:  # what was typed in the opened row is kept: that row drawn again, as its words may show elsewhere
            self._redraw_rows([self.opened])
            self._show_choice(row_id)
        else:
            self._show_choice(row_id)
            self._show_current()
        if accepted is False:
            frame = self.frames.get(row_id)
            if frame is not None and frame.why is not None:
                self.reveal(row_id)
                frame.why.setFocus()
        return True

    def set_people(self, row_id: str, people: list[str]) -> None:
        base = self.values(row_id, edits_too=False)[0].people
        typed = self._commit_open()
        if self._edit(row_id, people=None if people == base else people) or typed:
            self._redraw_rows([row_id, self.opened if typed else None])

    def pick_under(self, row_id: str) -> TaskPicker:
        """Under (the # list): the open task it goes under."""
        self._commit_open()
        picker = TaskPicker(self, self.browse.model, None)
        picker.picked.connect(lambda task_id, rid=row_id: self.set_under(rid, task_id))
        picker.setMinimumWidth(360)
        under = self.editors.get("under")
        at = under.mapToGlobal(QPoint(0, under.height() + 2)) if under is not None else QCursor.pos()
        self.popup = picker
        picker.popup(at)
        return picker

    def set_under(self, row_id: str, task_id: str | None) -> None:
        if not task_id:
            return
        base = self.values(row_id, edits_too=False)[0].under
        if self._edit(row_id, task=None if task_id == base else task_id):
            self._redraw_rows([row_id])

    def person_rows(self) -> list[tuple[str, str, str]]:
        m = self._model()
        found = sorted((p for p in m.people.values() if p.status == "active"), key=lambda p: fold(p.name))
        return [(p.id, p.name, " ".join(fold(x) for x in (p.name, *p.aliases))) for p in found]

    def pick_person(self, row_id: str, people: bool = False) -> PersonPicker:
        """A question's person (1291), or a follow-up's People's + Add."""
        self._commit_open()
        picker = PersonPicker(self, self.person_rows())
        if people:
            picker.picked.connect(lambda pid, rid=row_id: self.set_people(
                rid, list(dict.fromkeys([*self.values(rid)[0].people, pid]))))
        else:
            picker.picked.connect(lambda pid, rid=row_id: self.set_person(rid, pid))
        frame = self.frames.get(row_id)
        self.popup = picker
        picker.popup(frame.mapToGlobal(QPoint(14, frame.height())) if frame is not None else QCursor.pos())
        return picker

    def set_person(self, row_id: str, person_id: str) -> None:
        p = self._by_id().get(row_id)
        if p is None or person_id not in self._model().people:
            return
        if self._edit(row_id, person=None if person_id == p.person_id else person_id):
            self._redraw_rows([row_id])

    # ---- the row with focus, and opening it ----
    def row_pressed(self, row_id: str, modifiers, on_words: bool) -> None:
        """A press on a row: Ctrl toggles its pick, Shift picks the run from the last picked (1383); else it's the row
        with focus, opened when the press was on its words (1288)."""
        if modifiers & Qt.KeyboardModifier.ControlModifier and self.pickable(row_id):
            self.set_picked(row_id, row_id not in self.picked)
            return
        if modifiers & Qt.KeyboardModifier.ShiftModifier and self.pickable(row_id):
            self.pick_run(row_id)
            return
        self.current_row = row_id
        if on_words and self.opened != row_id:
            self.open_row(row_id)
        else:
            self._show_current()
            self.setFocus()

    def open_row(self, row_id: str | None) -> None:
        """Open a row to edit it (F2), or close the one open (``None``), keeping what's typed; not while the open row's
        Owner or Due can't be read. Another row opened ends Ctrl+Z's split of a merge just made."""
        self._commit_open()
        if self.unread and row_id != self.opened:
            self._say_unread("it stays open")
            return
        if row_id != self.just_made:
            self.just_made = None
        was, self.opened = self.opened, row_id
        if row_id is not None:
            self.current_row = row_id
        self._redraw_rows([was, row_id])  # release 5.308: the row closed and the row opened, the rest as they are
        frame = self.frames.get(row_id or "")
        if frame is not None:
            self.reveal(row_id)
            words = self.editors.get("words")
            if isinstance(words, QLineEdit) and words.isVisibleTo(self):
                words.setFocus()

    def move_focus(self, step: int) -> None:
        rows = self.order()
        if not rows:
            return
        i = rows.index(self.current_row) if self.current_row in rows else -1
        self.current_row = rows[max(0, min(len(rows) - 1, i + step))] if i >= 0 else rows[0]
        self._show_current()
        self.reveal(self.current_row)

    def _show_current(self) -> None:
        for row_id, frame in self.frames.items():
            on = row_id == self.current_row
            if frame.property("current") != on:
                frame.setProperty("current", on)
                frame.style().unpolish(frame)
                frame.style().polish(frame)

    # ---- picking (1383 to 1385) ----
    def set_picked(self, row_id: str, on: bool) -> None:
        if on and not self.pickable(row_id):
            return
        if on and row_id not in self.picked:
            self.picked.append(row_id)
            self.anchor = row_id
        elif not on and row_id in self.picked:
            self.picked.remove(row_id)
        self.current_row = row_id
        self._show_picks()
        self._show_current()

    def pick_run(self, row_id: str) -> None:
        rows = [x for x in self.order() if self.pickable(x)]
        if self.anchor not in rows:
            self.set_picked(row_id, True)
            return
        a, b = rows.index(self.anchor), rows.index(row_id)
        for x in rows[min(a, b):max(a, b) + 1]:
            if x not in self.picked:
                self.picked.append(x)
        self.current_row = row_id
        self._show_picks()
        self._show_current()

    def picked_in_order(self) -> list[str]:
        return [x for x in self.order() if x in self.picked]

    def clear_picks(self) -> None:
        self.picked, self.anchor = [], None
        self._show_picks()

    def _show_picks(self) -> None:
        """Every follow-up's box shown once one is picked (1383), a rejected row's disabled (1384); the footer the pick's
        while two or more are picked (1385)."""
        showing = bool(self.picked)
        for row_id, frame in self.frames.items():
            if frame.box is not None:
                frame.box.setVisible(showing)
                frame.box.setChecked(row_id in self.picked)
                frame.box.setEnabled(self.pickable(row_id))
            on = row_id in self.picked
            if frame.property("picked") != on:
                frame.setProperty("picked", on)
                frame.style().unpolish(frame)
                frame.style().polish(frame)
        self._counts()

    # ---- a follow-up of the owner's own (release 5.299, PO7) ----
    def _add_line(self) -> QHBoxLayout:
        line = QHBoxLayout()
        line.setContentsMargins(0, 2, 0, 0)
        add = QPushButton("+ Add a follow-up", objectName="mcLink")
        add.setToolTip("A follow-up of your own, typed here: settled with the rest, with no citations")
        add.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        add.clicked.connect(lambda _=False: self.add_follow_up())
        self.add_button = add
        line.addWidget(add)
        line.addStretch(1)
        return line

    def add_follow_up(self) -> str | None:
        """+ Add a follow-up (PO7): a row of the owner's, accepted, opened to type its words, Owner, Due and Under."""
        if self.run is None or self.settled is not None:
            return None
        self._commit_open()
        if self.unread:
            self._say_unread("a new follow-up waits")
            return None
        row_id = meeting_file.next_added_id(self.added)
        self.added.append(Choice(row_id, accepted=True))
        self._save()
        self.picked, self.anchor, self.just_made = [], None, None
        self.open_row(row_id)
        return row_id

    def remove_added(self, row_id: str) -> None:
        """Remove: a follow-up the owner added taken away, with what was typed in it."""
        if self.added_of(row_id) is None:
            return
        self.added = [c for c in self.added if c.id != row_id]
        if self.opened == row_id:
            self.opened, self.unread = None, {}
        if self.current_row == row_id:
            self.current_row = None
        self._save()
        self._draw()

    # ---- one task from several (1386 to 1390) ----
    def make_one(self) -> Merge | None:
        """Make one task of the follow-ups picked: one row where the first was, accepted, opened, its words selected."""
        if self.run is None:
            return None
        self._commit_open()
        if self.unread:
            self._say_unread("one task waits")
            return None
        try:
            g = meeting_settle.make_one(self.picked_in_order(), self.choices, self.run.report, self.merges)
        except ValueError as e:
            self.toast.say(str(e), error=True)
            return None
        self.merges.append(g)
        self._save()
        self.picked, self.anchor = [], None
        self.opened = self.current_row = g.id
        self._draw()
        self.just_made = g.id
        words = self.editors.get("words")
        self.reveal(g.id)
        if isinstance(words, QLineEdit):
            words.setFocus()
            words.selectAll()
        return g

    def split(self, merge_id: str) -> None:
        """Split back (1390): each row as it was before, the merged row's edits dropped."""
        g = self.merge_of(merge_id)
        if g is None:
            return
        self.choices.update(meeting_settle.split(g))
        self.merges = [x for x in self.merges if x.id != merge_id]
        self.just_made = None
        self._save()
        if self.opened == merge_id:
            self.unread = {}  # what couldn't be read in the merged row goes with it
        self.opened, self.current_row = None, g.rows[0]
        self._draw()

    # ---- the footer (1278, 1285, 1385) ----
    def _footer(self) -> QWidget:
        foot = QFrame(objectName="mcFoot")
        lay = QHBoxLayout(foot)
        lay.setContentsMargins(24, 12, 24, 12)
        lay.setSpacing(10)
        self.footer = QLabel(objectName="mcLine")
        self.footer.setWordWrap(True)
        self.footer.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lay.addWidget(self.footer, 1)
        self.clear_button = QPushButton("Clear")
        self.clear_button.setToolTip("Unpick them (Esc)")
        self.clear_button.clicked.connect(lambda _=False: self.clear_picks())
        lay.addWidget(self.clear_button)
        self.make_button = QPushButton("Make one task", objectName="primary")
        self.make_button.setToolTip("Ctrl+Enter")
        self.make_button.clicked.connect(lambda _=False: self.make_one())
        lay.addWidget(self.make_button)
        self.close_button = QPushButton("Close")
        self.close_button.setToolTip("Keeps what you picked (Esc)")
        self.close_button.clicked.connect(lambda _=False: self.close())
        lay.addWidget(self.close_button)
        self.settle_button = QPushButton("Settle", objectName="primary")
        self.settle_button.setToolTip("Ctrl+Enter")
        self.settle_button.clicked.connect(lambda _=False: self.do_settle())
        lay.addWidget(self.settle_button)
        for b in (self.clear_button, self.make_button, self.close_button, self.settle_button):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return foot

    def _counts(self) -> None:
        run = self.run
        if run is None or self.settled is not None or not hasattr(self, "footer"):
            return
        picking = len(self.picked) >= 2
        self.footer.setText(meeting_settle.footer_words(run.report, self.choices, self.merges,
                                                        self.picked_in_order() if picking else (), self._model().people,
                                                        self.added))
        for b in (self.clear_button, self.make_button):
            b.setVisible(picking)
        for b in (self.close_button, self.settle_button):
            b.setVisible(not picking)
        self.settle_button.setEnabled(not self.undecided())
        parts = {p.key: p for p in meeting_settle.parts(run.report, self.merges, self.added)}
        for name, keys in STRIP:
            count = sum(len(parts[k].rows) for k in keys if k in parts)
            self.jumps[name].setText(f"{name} {count}")
            self.jumps[name].setVisible(bool(count))

    # ---- Settle, and the Settled panel (1294) ----
    def do_settle(self) -> edits.Outcome | None:
        """Settle: what's typed kept first (the opened row's fields, every Why not?), not while an Owner or Due can't be
        read; then the file read and checked again, against People, the transcript and the record as they are now (a
        file written again since, or one the check now reads differently, is shown again, nothing settled), then
        ``meeting_file.settle`` with that reading's report and turns, then the Settled panel in the body's place."""
        run = self.run
        if run is None or self.empty is not None or self.settled is not None or len(self.picked) >= 2:
            return None
        self._commit_typed()
        if self.unread:
            self._say_unread("nothing is settled yet")
            return None
        ctx = self.browse.ctx
        try:
            now = meeting_steps.read_proposals(self.browse.conn, ctx.data_root, ctx.settings, self._model(), self.meeting)
        except PackError:
            now = None
        if now is None or now.digest != run.digest:
            self.load(self.meeting)
            self.toast.say("meeting-reconcile's proposals changed since this window read them, so they're read again. "
                           "Nothing was settled.", error=True)
            return None
        if _offer(now) != _offer(run):
            self.load(self.meeting)
            self.toast.say("The proposals' check reads them differently now (People, the transcript or the record has "
                           "changed), so they're shown again. Nothing was settled.", error=True)
            return None
        self.run = run = now
        if self.undecided():
            self.toast.say(f"{', '.join(self.undecided())} {'has' if len(self.undecided()) == 1 else 'have'} no choice yet.",
                           error=True)
            return None
        at = ctx.now()
        try:
            out = meeting_file.settle(self.browse.conn, ctx.data_root, ctx.fs, ctx.settings, self.meeting, run.report, run.text,
                                      self.choices, at, self.merges, run.known_turns(), self.added)
        except edits.EditError as e:
            self.toast.say(str(e), error=True)
            return None
        message = out.message + "".join(f" Problem: {p}" for p in out.problems)
        self.settled = (out.undo, message, at)
        self.picked, self.opened, self.just_made = [], None, None
        ctx.keep(out.model)  # release 5.308: the Model Settle read after its writes, so the window doesn't read docs.db again
        changed(self.browse)
        self._draw()
        return out

    def _settled_panel(self) -> QWidget:
        assert self.settled is not None
        settled, message, at = self.settled
        panel = QFrame(objectName="mcRow")
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(20, 16, 20, 16)
        lay.setSpacing(6)
        words = meeting_settle.settled_words(settled, message, self._model(), self.browse.ctx.settings.me, at)
        for i, line in enumerate(words):
            label = QLabel(line, objectName="mcTitle" if i == 0 else "mcLine")
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            lay.addWidget(label)
        self.settled_lines = words
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.undo_button = QPushButton(UNDO)
        blocked = meeting_file.undo_blocked(self.browse.conn, self._model(), settled)
        self.undo_button.setToolTip(f"Can't be undone: {blocked[0]}" if blocked else UNDO_TIP)
        self.undo_button.clicked.connect(lambda _=False: self.undo())
        buttons.addWidget(self.undo_button)
        close = QPushButton("Close")
        close.clicked.connect(lambda _=False: self.close())
        buttons.addWidget(close)
        # JE7 as PO9 has it (release 5.299): Pack out, step 7 of Process with Copilot, from here
        self.pack_out_button = QPushButton("Pack out…", objectName="primary")
        self.pack_out_button.setToolTip("Process with Copilot on Pack out: ask meeting-email for the summary email")
        self.pack_out_button.clicked.connect(lambda _=False: self.pack_out())
        buttons.addWidget(self.pack_out_button)
        lay.addSpacing(8)
        lay.addLayout(buttons)
        return panel

    def pack_out(self) -> None:
        """Pack out… (JE7, PO9): Process with Copilot brought forward on the meeting, at step 7 now its proposals are
        settled."""
        open_guide(self.browse, self.meeting, self)

    def undo(self) -> edits.Outcome | None:
        """The Settled panel's Undo… (1252): what Settle made taken back, the proposals offered again with their choices, by
        the one path Process with Copilot's Undo… goes too (``undo_settled``, release 5.313)."""
        if self.settled is None:
            return None
        return undo_settled(self.browse, self.settled[0], self, lambda w, e: self.toast.say(w, error=e))

    # ---- keys (1296, call H11) ----
    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        key, mods = event.key(), event.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        typing = isinstance(self.focusWidget(), (QLineEdit, QPlainTextEdit))
        if key == Qt.Key.Key_Escape:
            if self.picked:
                self.clear_picks()
            elif self.opened is not None:
                self.open_row(None)
                self.setFocus()
            else:
                self.close()
            return
        if self.run is None or self.empty is not None or self.settled is not None:
            super().keyPressEvent(event)
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and ctrl:
            if len(self.picked) >= 2:
                self.make_one()
            else:
                self.do_settle()
            return
        if key == Qt.Key.Key_Z and ctrl and self.just_made is not None and not typing:
            self.split(self.just_made)
            return
        if typing:
            super().keyPressEvent(event)
            return
        if key == Qt.Key.Key_F2 and self.current_row is not None:
            self.open_row(self.current_row)
            return
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down) and not mods:
            self.move_focus(-1 if key == Qt.Key.Key_Up else 1)
            return
        if key == Qt.Key.Key_Space and self.current_row is not None and not mods:
            if self.pickable(self.current_row):
                self.set_picked(self.current_row, self.current_row not in self.picked)
            return
        if key in (Qt.Key.Key_A, Qt.Key.Key_R) and not mods and self.current_row is not None:
            self.set_choice(self.current_row, key == Qt.Key.Key_A)
            return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        """Close keeps what's picked and typed (1279): the choices and merges are kept as they're made. An Owner or Due
        that can't be read isn't kept: the row keeps what it had."""
        self._commit_typed()
        if self.popup is not None:
            self.popup.close()
        super().closeEvent(event)

    def open_it(self) -> None:
        if not self.isVisible():
            where = self.browse if self.browse.isVisible() else None
            screen = (where.screen() if where is not None else None) or QGuiApplication.primaryScreen()
            area = screen.availableGeometry()
            self.move(area.x() + (area.width() - self.width()) // 2, area.y() + max(0, (area.height() - self.height()) // 4))
        bring_to_front(self)
        self.setFocus()
