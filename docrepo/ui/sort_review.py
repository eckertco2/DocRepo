"""The sort's review (release 5.264, the email intake's release D; the design workspace's ``docs/mods/email-intake-plan.md``,
decisions 1219 to 1225, drawn on the six boards of ``docs/ui-design/sort-review-mock/``).

A window of its own, one at a time (a second open raises it), opened by the toast's and the Unfiled band's Review and the
Execution wheel's SE, **Review the sort** (``sort.review``). It shows the latest sort: its header (its time, what was done
when it came in, and the batch Undo), two tabs and a footer.

- **Emails**, grouped SURE (a sure one whose step failed, or a sure new task), LIKELY, UNSURE, NOT WORK?, NOT PLACED (one
  the sorter couldn't place, release 5.281, decision 1353) and THE CHECK DROPPED: Enter does the proposal; typing opens
  the ``#`` list's picker on the row, its last line a new task named the words under a task or project picked next; F2
  retypes a proposed new task's title; Delete leaves it unfiled; Space shows the email's capture in the browse tool.
  Done rows fold to one line each with Undo; past three, into one line. The review's pickers find closed tasks too,
  marked "(closed)", for an email whose work has closed since (``ReviewPicker``, release 5.271).
- **Decisions and tasks**: none ticked at first; Space ticks, F2 edits the words, Who (the people list's names) and Due (in
  words) are changed in their boxes, Task or Wait switched, typing moves it to another task; Ctrl+Enter or Make the N
  ticked makes them, with the toast's ten-second Undo. Delete leaves one, not made.
- **Done** (board 6), once nothing waits; or "No sort yet".

Since release 5.281 (decision 1354) the sort files that joined a sort are counted in its title: "The sort of Wed 16 Dec,
07:42, and 4 more files".

Ctrl+Z undoes the last thing done here, back to the first, while the window is open (decision 1219). What changes goes
through ``docrepo.sort_apply``; this module only draws and asks. Around the window: the steps a found sort runs one at a
time (``run_found``), what it says when they're done (``finished``), the batch Undo (``undo_batch``) and the Unfiled view's
band (``add_band``).
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QEvent, QObject, QPoint, Qt, Signal
from PySide6.QtGui import QGuiApplication, QKeyEvent
from PySide6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QSizePolicy, QTabBar,
                               QVBoxLayout, QWidget)

from docrepo import edits, items, sort_apply, sort_file, unfiled_page, usage_count
from docrepo.dates import WEEKDAYS
from docrepo.due_words import shown_iso
from docrepo.model import Capture, Model, Task
from docrepo.sort_apply import DECISION, EMAIL, TASK, WAITING, Item
from docrepo.ui.due_edit import DueEdit
from docrepo.ui.page_tasks import WhoEdit
from docrepo.ui.front import bring_to_front
from docrepo.ui.state_menu import UNDO_MS
from docrepo.ui.style import style_sheet
from docrepo.ui.window_kinds import dress
from docrepo.ui.task_list import Words
from docrepo.ui.task_picker import TaskPicker
from docrepo.ui.toast import Toast
from docrepo.ui.widgets import InfoButton

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow

log = logging.getLogger(__name__)

#: The window's size at 100% (decision 1222).
WIDTH, HEIGHT = 860, 820
#: Done rows each on a line of their own, up to this many; past it they fold into one line (board 5).
FOLD_AFTER = 3
#: The email groups, in order (decision 1222), by ``group_of``.
GROUPS = (("sure", "SURE"), ("likely", "LIKELY"), ("unsure", "UNSURE"), ("not work", "NOT WORK?"), ("unplaced", "NOT PLACED"),
          ("dropped", "THE CHECK DROPPED"))
INTRO = "Each is the sorter's reading of an email's own words. Nothing is made until you tick it and press Make."
PROPOSAL_KEYS = "Space ticks · F2 edits · Ctrl+Enter makes the ticked"
NO_WHO = "A wait needs someone it waits on: give it a Who first."
TICK_FIRST = "Tick the ones to make first: Space ticks."


# ---- the words of a row ----
def when_words(sent: str, today: date) -> str:
    """An email's time as a row shows it: "Wed 16:20" within the last six days, else "Fri 4 Dec"."""
    try:
        at = datetime.fromisoformat(sent)
    except ValueError:
        return sent
    if 0 <= (today - at.date()).days < 7:
        return f"{WEEKDAYS[at.weekday()]} {at:%H:%M}"
    return sort_apply.day_words(at.date())


def group_of(x: Item) -> str:
    """An email's group: dropped, unplaced (one the sorter couldn't place, release 5.281), sure (a sure filing or not-work
    whose step failed, or a sure new task), not work (not sure), or its confidence."""
    if x.dropped:
        return "dropped"
    if x.unplaced:
        return "unplaced"
    if x.confidence == "sure":
        return "sure"
    if x.not_work:
        return "not work"
    return x.confidence if x.confidence in ("likely", "unsure") else "unsure"


def subject_of(c: Capture | None) -> str:
    if c is None:
        return ""
    if c.emails:
        return min(c.emails, key=lambda e: e.pos).subject or "(no subject)"
    return c.title


def _title(m: Model, task_id: str | None) -> str:
    return m.tasks[task_id].title if task_id and task_id in m.tasks else (task_id or "")


def place_words(m: Model, task_id: str | None) -> str:
    """ "in Line 2 reliability": the task's project, when it has one that isn't the task itself."""
    p = m.project_of(task_id) if task_id and task_id in m.tasks else None
    return f"in {_title(m, p)}" if p and p != task_id else ""


def proposal_words(m: Model, x: Item, retitled: str = "") -> tuple[str, str, str]:
    """An email's proposal as (its lead word, its words, where): ("→", "Pump P-101 seal trial", "in Line 2 reliability"),
    ("New task", "Cooling tower fan 2 vibration", "under Cooling water reliability"), ("Not work: put it aside", "", ""), or
    ("No proposal", <the reason in words>, "") for one the check dropped or the sorter couldn't place."""
    if x.dropped:
        return "No proposal", sort_file.reason_words(x.dropped, m, x.proposal.get("task"), capture_id=x.capture), ""
    if x.unplaced:
        return "No proposal", f"The sorter couldn't place it: {x.proposal.get('reason', '')}", ""
    if x.not_work:
        return "Not work: put it aside", "", ""
    if x.project:
        return "New task", retitled or x.new_task or "", f"under {_title(m, x.project)}"
    t = m.tasks.get(x.task or "")
    closed = " (closed)" if t is not None and t.state == "Closed" else ""  # by the email's sent day (release 5.281, 1355)
    return "→", _title(m, x.task) + closed, place_words(m, x.task)


def keys_words(x: Item) -> str:
    """The selected email's keys (boards 1 and 5)."""
    rest = "Delete  Leave it unfiled  ·  Space  Read the email"
    if not x.proposed:
        return "Type a task's name to file it  ·  " + rest
    if x.not_work:
        return "Enter  Put it aside  ·  Type a task's name to file it  ·  " + rest
    if x.project:
        return "Enter  Make it and file it there  ·  F2  Retype its title  ·  Type a task's name to change it  ·  " + rest
    return "Enter  File it there  ·  Type a task's name to change it  ·  " + rest


def done_words(m: Model, x: Item) -> str:
    """A done email's line (boards 4 and 5): what was done."""
    if x.state == sort_apply.LEFT:
        return "Left unfiled"
    if x.put_aside:
        return "Put aside as not work"
    if x.made:
        return f"New task {_title(m, x.made)}, filed there"
    t = m.tasks.get(x.filed_to or "")
    return f"Filed to {_title(m, x.filed_to)}" + (" (closed)" if t is not None and t.state == "Closed" else "")


def done_here_words(done: list[Item]) -> str:
    """The done rows folded into one line (board 5): "Done here: 3 filed, 1 to a new task, 1 left unfiled"."""
    filed = sum(1 for x in done if x.state != sort_apply.LEFT and not x.put_aside)
    new = sum(1 for x in done if x.state != sort_apply.LEFT and not x.put_aside and x.made)
    aside = sum(1 for x in done if x.put_aside)
    left = sum(1 for x in done if x.state == sort_apply.LEFT)
    parts = [f"{filed:,} filed" if filed else "", f"{new:,} to a new task" if new else "", f"{aside:,} put aside" if aside else "",
             f"{left:,} left unfiled" if left else ""]
    return "Done here: " + ", ".join(p for p in parts if p)


def dropped_line(m: Model, found: list[Item]) -> str:
    """Under THE CHECK DROPPED, the decisions and tasks it dropped, counted (board 5); "" for none."""
    gone = [x for x in found if x.part != EMAIL and x.state == sort_apply.DROPPED]
    if not gone:
        return ""
    d = sum(1 for x in gone if x.part == DECISION)
    t = len(gone) - d
    said = " and ".join(p for p in (f"{d:,} decision{'s' if d != 1 else ''}" if d else "", f"{t:,} task{'s' if t != 1 else ''}" if t else "") if p)
    codes = {x.dropped for x in gone}
    why = ""
    if len(codes) == 1:  # one record: its task, and its email for "closed before the email was sent" (release 5.285, 1374)
        one = len(gone) == 1
        reason = sort_file.reason_words(next(iter(codes)) or "", m, gone[0].proposal.get("task") if one else None,
                                        capture_id=gone[0].capture if one else None)
        why = f": {reason[:1].lower()}{reason[1:].rstrip('.')}"
    return f"The check dropped {said} on the other tab too{why}."


def decision_line(m: Model, x: Item, task_id: str, waiting: bool) -> str:
    """A decision's grey line (board 3): "by Dana Reyes · on Pump P-101 seal trial · from Dana Reyes's email of Wed 16:20";
    "on Seal order (closed)" for a closed task, as ``proposal_words`` marks an email's (release 5.285, decision 1374)."""
    by = x.proposal.get("by", "")
    if x.proposal.get("by_person") in m.people:
        by = m.people[x.proposal["by_person"]].name
    t = m.tasks.get(task_id)
    on = f"on {_title(m, task_id)}" + (" (closed)" if t is not None and t.state == "Closed" else "")
    return " · ".join(p for p in (f"by {by}" if by else "", on, _from(m, x), "its email isn't filed yet" if waiting else "") if p)


def task_line(m: Model, x: Item, task_id: str, kind: str, waiting: bool) -> str:
    """A task's grey line (board 3): "under Cooling tower fan 2 vibration", or "on …" for a wait."""
    return " · ".join(p for p in (f"{'on' if kind == 'wait' else 'under'} {_title(m, task_id)}", _from(m, x),
                                  "its email isn't filed yet" if waiting else "") if p)


def _from(m: Model, x: Item) -> str:
    c = m.captures.get(x.capture or "")
    if c is None or not c.emails:
        return ""
    who = sort_apply.sender_of(c)
    sent = unfiled_page.sent_of(c)
    try:
        day = sort_apply.day_words(datetime.fromisoformat(sent).date())
    except ValueError:
        day = ""
    return f"from {who}'s email" + (f" of {day}" if day else "") if who else ""


# ---- around the window ----
def changed(browse: BrowseWindow) -> None:
    """What a change did, shown: the browse window drawn again when it's showing, else marked to be (as a T-mail captured
    is), and its work windows."""
    if browse.isVisible():
        browse.refresh()
    else:
        browse.dirty = True
        browse.redraw_work()
        browse.ctx.today_changed()  # the Today side panel: a wait takes its task off Now (release 5.327)


def review_of(browse: BrowseWindow) -> SortReview | None:
    return getattr(browse, "sort_review", None)


def open_review(browse: BrowseWindow) -> SortReview:
    """Review the sort: the window, made once and brought back (decision 1222)."""
    review = review_of(browse)
    if review is None:
        review = SortReview(browse)
        browse.sort_review = review
    review.open_it()
    return review


def run_found(browse: BrowseWindow, found: sort_apply.Found, later: Callable[[Callable[[], None]], None]) -> None:
    """A sort found: its at-once steps run one at a time, each through ``later`` (``QTimer.singleShot(0, …)``) so the
    windows keep answering (decision 1216); then ``finished``."""
    ctx = browse.ctx
    steps = list(found.steps)

    def step() -> None:
        if not steps:
            finished(browse, found)
            return
        pos = steps.pop(0)
        try:
            sort_apply.apply_step(ctx.conn, ctx.data_root, ctx.fs, found.sort, pos, ctx.now())
        except Exception:  # noqa: BLE001 - a step that fails leaves its email waiting; it never stops the app
            log.exception("a sort's step failed")
        later(step)

    later(step)


def finished(browse: BrowseWindow, found: sort_apply.Found) -> None:
    """A sort's steps done (decision 1220): the windows drawn again; and, while the browse window shows, the toast says what
    it did, with Undo and Review, or that the file couldn't be used. Hidden, nothing pops up: the band and the wheel carry
    it."""
    ctx = browse.ctx
    sort = sort_apply.get_sort(ctx.conn, found.sort)
    changed(browse)
    review = review_of(browse)
    if review is not None and review.isVisible():
        review.redraw()
    if sort is None or not browse.isVisible():
        return
    if sort.failed:
        browse.say(sort_apply.failed_words(sort), error=True)
        return
    words = sort_apply.toast_words(sort_apply.counts(sort_apply.items_of(ctx.conn, sort.id)))
    if words is None:
        return
    undo = (lambda: undo_batch(browse, sort.id)) if sort_apply.can_undo_batch(ctx.conn, sort) else None
    browse.say_two(words, undo, "Review", lambda: open_review(browse))


def undo_batch(browse: BrowseWindow, sort_id: int, say: Callable[[str, bool], None] | None = None) -> bool:
    """The batch Undo (decision 1219), from the toast, the band or the review's header: what it did, said."""
    ctx = browse.ctx
    tell = say or (lambda text, error: browse.say(text, error=error))
    try:
        out = sort_apply.undo_batch(ctx.conn, ctx.data_root, ctx.fs, sort_id, ctx.now())
    except edits.EditError as e:
        tell(str(e), True)
        return False
    ctx.keep(out.model)
    usage_count.step("sort.undo")  # release 5.322
    changed(browse)
    review = review_of(browse)
    if review is not None and review.isVisible():
        review.redraw()
    tell(" ".join(x for x in (out.message, *out.problems) if x), False)
    return True


def band(browse: BrowseWindow) -> QFrame | None:
    """The Unfiled view's band (decision 1221), while the latest sort has something waiting; None otherwise."""
    conn = browse.conn
    sort = sort_apply.latest(conn)
    if sort is None:
        return None
    c = sort_apply.counts(sort_apply.items_of(conn, sort.id))
    if not c.waiting:
        return None
    head, line = sort_apply.band_words(sort, c, browse.today())
    frame = QFrame(objectName="sortBand")
    frame.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    lay = QHBoxLayout(frame)
    lay.setContentsMargins(14, 10, 12, 10)
    lay.setSpacing(12)
    words = QVBoxLayout()
    words.setSpacing(2)
    words.addWidget(QLabel(head, objectName="sortBandHead"))
    said = QLabel(line, objectName="sortBandLine")
    said.setWordWrap(True)
    # A wrapped label asks for a wide minimum; in a narrow list column (the side panel open) the band would be cut off
    # with its buttons, so its words give way and wrap instead.
    said.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    said.setMinimumWidth(120)
    words.addWidget(said)
    lay.addLayout(words, 1)
    n = sort_apply.can_undo_batch(conn, sort)
    if n:
        undo = QPushButton(f"Undo the {n:,}", objectName="subtle")
        undo.setToolTip("Puts back what the sort did when it came in: they wait in the review")
        undo.clicked.connect(lambda _=False: undo_batch(browse, sort.id))
        lay.addWidget(undo, 0, Qt.AlignmentFlag.AlignVCenter)
    review = QPushButton("Review", objectName="primary")
    review.clicked.connect(lambda _=False: open_review(browse))
    lay.addWidget(review, 0, Qt.AlignmentFlag.AlignVCenter)
    return frame


def add_band(browse: BrowseWindow) -> None:
    """The band above the Unfiled view's list, in its tool row (decision 1221)."""
    frame = band(browse)
    if frame is not None:
        browse._filter_widget(frame, "tool")


# ---- the review's pickers ----
def subtask_words(t: Task) -> str:
    """A subtask's row under Right in the review: its name, marked when it's parked or closed."""
    return t.title + (" (parked)" if t.state == "Parked" else "") + (" (closed)" if t.state == "Closed" else "")


class ReviewPicker(TaskPicker):
    """The ``#`` list's picker in the review, for each of its three lists: an email's task, a new task's parent and a
    proposal's task (release 5.271, decisions 1334 and 1335). An email may be months old and its work closed since, so a
    search finds closed tasks too, marked "(closed)", as Task search does (``closed_too``); and Right lists every subtask of
    a task that isn't discarded, parked and closed ones marked, where other pickers list only the open ones. Recent and the
    tree before anything is typed are as in every picker: open work only."""

    def __init__(self, parent: QWidget | None, model_fn: Callable[[], Model]) -> None:
        super().__init__(parent, model_fn, none_entry=None)
        self.closed_too = True

    def _subtasks(self, task_id: str) -> list[items.Option]:
        if task_id not in self.model.tasks:
            return []
        kids = (self.model.task(x) for x in self.model.children_of(task_id))
        return [items.Option(k.title, subtask_words(k), ref=k.id) for k in kids if not k.discarded and self._kept(k.id)]


class EmailPicker(ReviewPicker):
    """The ``#`` list's picker for an email's row (decision 1222): its last line, once words are typed, makes a new task
    named them (``new_task``), under a task or project picked next."""

    new_task = Signal(str)

    def __init__(self, parent: QWidget | None, model_fn: Callable[[], Model]) -> None:
        super().__init__(parent, model_fn)
        self._new: items.Option | None = None

    def list_rows(self, query: str):
        rows = super().list_rows(query)
        self._new = None
        if query:
            rows = [r for r in rows if not (isinstance(r, Words) and not r.heading)]  # not "No open or parked task matches."
            self._new = items.Option(query, f"New task “{query}” under a task or project…")
            rows.append(self._new)
        return rows

    def _chosen(self, o) -> None:
        if self._new is not None and o == self._new:
            words = self.search.text().strip()
            self.close()
            self.new_task.emit(words)
            return
        super()._chosen(o)


class _Body(QWidget):
    """The list's ground, which keeps the keyboard: its keys go to the window first (a scroll area would take the arrows)."""

    def __init__(self, keys: Callable[[QKeyEvent], bool]) -> None:
        super().__init__(objectName="sortList")
        self.keys = keys
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt's name
        if self.keys(event):
            event.accept()
            return
        super().keyPressEvent(event)


class _Row(QFrame):
    """A row: a click selects it."""

    def __init__(self, key: tuple[str, int], clicked: Callable[[tuple[str, int]], None], done: bool = False) -> None:
        super().__init__(objectName="sortRow")
        self.key = key
        self._clicked = clicked
        self.setProperty("done", done)
        self.setProperty("sel", False)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(10, 6, 10, 6)
        self.lay.setSpacing(2)

    def select(self, on: bool) -> None:
        if self.property("sel") == on:
            return  # styled already: a long list isn't polished again row by row (release 5.281's fixes)
        self.setProperty("sel", on)
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self._clicked(self.key)
        super().mousePressEvent(event)


def _label(text: str, name: str, wrap: bool = False) -> QLabel:
    lb = QLabel(text, objectName=name)
    lb.setTextFormat(Qt.TextFormat.PlainText)
    lb.setWordWrap(wrap)
    return lb


def _line(*parts: QWidget, stretch_after: int | None = None) -> QHBoxLayout:
    lay = QHBoxLayout()
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    for i, w in enumerate(parts):
        lay.addWidget(w)
        if stretch_after == i:
            lay.addStretch(1)
    if stretch_after is None:
        lay.addStretch(1)
    return lay


# ---- the window ----
class SortReview(QWidget):
    """Review the sort (decision 1222): one window per DocRepo, kept and brought back."""

    def __init__(self, browse: BrowseWindow) -> None:
        super().__init__(None, Qt.WindowType.Window)
        self.browse = browse
        self.ctx = browse.ctx
        self.setObjectName("browse")
        self.setStyleSheet(style_sheet())
        dress(self, "copilot", "Review the sort")
        self.resize(WIDTH, HEIGHT)
        self.sort: sort_apply.Sort | None = None
        self.found: list[Item] = []
        self.tab = 0
        self.sel: dict[int, tuple[str, int] | None] = {0: None, 1: None}
        self.rows: list[_Row] = []
        #: The email rows drawn last, by everything they show, and those of the draw before it not drawn yet (release
        #: 5.281's fixes): a row that would be drawn the same is used again, so a redraw of a long sort builds only what
        #: changed. A row left over once the draw is done is deleted.
        self._kept_rows: dict[tuple[Any, ...], _Row] = {}
        self._spare: dict[tuple[Any, ...], _Row] = {}
        #: The widgets of the draw going on, in order (``_put``), which ``_sync`` brings the list to.
        self._want: list[QWidget] = []
        #: What's done here, newest last, for Ctrl+Z (decision 1219): ("email", pos), ("make", Made) or ("left", part, pos).
        self.done_here: list[tuple[Any, ...]] = []
        #: Whether an email was left unfiled here, or a leave undone, since the unfiled list was last written (release
        #: 5.281): the list and its batches are written again when the window closes.
        self.left_here = False
        #: A proposed new task's title, retyped with F2, by the email's place.
        self.retitled: dict[int, str] = {}
        #: The proposals' state before Make, by (part, pos): ticked, their words, task, Who, Due and kind.
        self.ticks: set[tuple[str, int]] = set()
        self.words: dict[tuple[str, int], str] = {}
        self.task_of: dict[tuple[str, int], str] = {}
        self.who: dict[tuple[str, int], str | None] = {}
        self.due: dict[tuple[str, int], str] = {}
        self.kind: dict[tuple[str, int], str] = {}
        self.editing: QLineEdit | None = None
        self._toast_undo: Callable[[], None] | None = None
        self.picker: TaskPicker | None = None
        self._names: tuple[Model, items.Names] | None = None
        self._build()

    # ---- building ----
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 12)
        root.setSpacing(8)
        self.title = _label("", "sortTitle")
        root.addWidget(self.title)
        self.header = QWidget()
        hl = QHBoxLayout(self.header)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(12)
        self.line = _label("", "sortLine", wrap=True)
        hl.addWidget(self.line, 1)
        self.undo_button = QPushButton(objectName="subtle")
        self.undo_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.undo_button.clicked.connect(lambda _=False: self.undo_batch())
        hl.addWidget(self.undo_button, 0, Qt.AlignmentFlag.AlignTop)
        root.addWidget(self.header)
        self.tabs = QTabBar()
        self.tabs.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.tabs.addTab("Emails")
        self.tabs.addTab("Decisions and tasks")
        self.tabs.currentChanged.connect(self._tab_changed)
        root.addWidget(self.tabs)
        self.scroll = QScrollArea(objectName="sortScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.body = _Body(self.handle_key)
        self.body_lay = QVBoxLayout(self.body)
        self.body_lay.setContentsMargins(4, 8, 4, 8)
        self.body_lay.setSpacing(4)
        self.scroll.setWidget(self.body)
        root.addWidget(self.scroll, 1)
        self.help_note = QLabel()
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.footer = _label("", "sortFooter", wrap=True)
        foot.addWidget(self.footer, 1)
        self.info = InfoButton("sortReview", self.help_note)
        foot.addWidget(self.info)
        self.close_button = QPushButton("Close")
        self.close_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.close_button.clicked.connect(lambda _=False: self.close())
        foot.addWidget(self.close_button)
        self.make_button = QPushButton(objectName="primary")
        self.make_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.make_button.clicked.connect(lambda _=False: self.make_ticked())
        foot.addWidget(self.make_button)
        root.addLayout(foot)
        root.addWidget(self.help_note)
        self.toast = Toast(self)
        self.toast.undo.clicked.connect(self._toast_undo_clicked)
        self.toast.closed.connect(lambda: setattr(self, "_toast_undo", None))

    # ---- opening ----
    def open_it(self) -> None:
        """Show it, on the browse window's screen, and read the latest sort again."""
        if not self.isVisible():
            where = self.browse if self.browse.isVisible() else None
            screen = (where.screen() if where is not None else None) or QGuiApplication.primaryScreen()
            area = screen.availableGeometry()
            self.move(area.x() + (area.width() - self.width()) // 2, area.y() + max(0, (area.height() - self.height()) // 4))
        self.redraw()
        bring_to_front(self)
        self.body.setFocus()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt's name
        if self.left_here:
            self._write_list()
        self.done_here.clear()  # Ctrl+Z reaches back only while the window is open (decision 1219)
        self.retitled.clear()
        if self.picker is not None:
            self.picker.close()
        super().closeEvent(event)

    # ---- what it says ----
    def say(self, text: str, error: bool = False) -> None:
        self._toast_undo = None
        self.toast.say(text, error=error)

    def _toast_undo_clicked(self) -> None:
        undo, self._toast_undo = self._toast_undo, None
        if undo is not None:
            undo()

    # ---- drawing ----
    def model(self) -> Model:
        return self.ctx.model()

    def redraw(self) -> None:
        """Read the latest sort again and draw the tab that's showing, or Done, or No sort yet."""
        try:
            drew = self._draw()
        finally:
            self._sync()
        if drew:
            self._show_sel()

    def _draw(self) -> bool:
        """Put the widgets of the tab that's showing, or Done, or No sort yet (``_put``); whether it was a tab."""
        conn = self.ctx.conn
        sort = sort_apply.latest(conn)
        if self.sort is not None and (sort is None or sort.id != self.sort.id):
            self._forget()  # a new sort: what was ticked and typed was for the last one
        self.sort = sort
        self.found = sort_apply.items_of(conn, sort.id) if sort is not None else []
        self._clear()
        if sort is None:
            self._empty()
            return False
        if sort_apply.is_done(self.found):
            self._done()
            return False
        c = sort_apply.counts(self.found)
        files = sort_apply.files_of(conn, sort.id)
        self.title.setText(sort_apply.title_words(sort, files))
        self.line.setText(sort_apply.header_words(sort, c, files))
        n = sort_apply.can_undo_batch(conn, sort)
        self.undo_button.setText(f"Undo those {n:,}")
        self.undo_button.setVisible(bool(n))
        for w in (self.header, self.tabs):
            w.show()
        self.tabs.blockSignals(True)
        self.tabs.setTabText(0, f"Emails {c.waiting_emails:,}")
        self.tabs.setTabText(1, f"Decisions and tasks {c.waiting_decisions + c.waiting_tasks:,}")
        self.tabs.setCurrentIndex(self.tab)
        self.tabs.blockSignals(False)
        if self.tab == 0:
            self._emails(c)
        else:
            self._proposals()
        return True

    def _sync(self) -> None:
        """Bring the list to what this draw put (``_want``), then a stretch (release 5.281's fixes): a widget it holds that
        isn't wanted is taken out and deleted (a row of the last draw not drawn again too), each wanted one put in its
        place, and a row drawn again left where it is, so a redraw of a long sort moves only what changed."""
        lay, want = self.body_lay, self._want
        wanted = {id(w) for w in want}
        i = 0
        while i < lay.count():
            w = lay.itemAt(i).widget()
            if w is not None and id(w) in wanted:
                i += 1
                continue
            lay.takeAt(i)
            if w is not None:
                w.hide()
                w.deleteLater()
        for i, w in enumerate(want):
            it = lay.itemAt(i)
            if it is not None and it.widget() is w:
                continue
            at = lay.indexOf(w)
            if at >= 0:
                lay.takeAt(at)
            lay.insertWidget(i, w)
        lay.addStretch(1)
        self._spare = {}

    def _put(self, w: QWidget) -> None:
        """A widget of this draw, in order (``_sync`` puts it in the list)."""
        self._want.append(w)

    def _forget(self) -> None:
        for d in (self.retitled, self.words, self.task_of, self.who, self.due, self.kind):
            d.clear()
        self.ticks.clear()
        self.done_here.clear()
        self.sel = {0: None, 1: None}

    def _clear(self) -> None:
        self.editing = None
        self.rows = []
        self._want = []
        self._spare, self._kept_rows = self._kept_rows, {}  # for this draw to use again
        self.make_button.hide()
        self.title.setText("")

    def _empty(self) -> None:
        for w in (self.header, self.tabs):
            w.hide()
        self.title.setText("Review the sort")
        self._put(_label(sort_apply.NO_SORT, "sortLine", wrap=True))
        self.footer.setText("")

    def _done(self) -> None:
        """Board 6: what the sort did, once nothing of it waits (decision 1225)."""
        for w in (self.header, self.tabs):
            w.hide()
        assert self.sort is not None
        lines = sort_apply.done_lines(self.sort, sort_apply.counts(self.found))
        self.title.setText(lines[0])
        for words in lines[1:]:
            self._put(_label(words, "sortLine", wrap=True))
        self.footer.setText("")

    def _group_head(self, words: str) -> None:
        self._put(_label(words, "sortGroup"))

    def _emails(self, c: sort_apply.Counts) -> None:
        m = self.model()
        emails = [x for x in self.found if x.part == EMAIL]
        done = [x for x in emails if x.state in (sort_apply.ACCEPTED, sort_apply.CHANGED, sort_apply.LEFT)]
        if len(done) > FOLD_AFTER:
            frame = QFrame(objectName="sortDone")
            fl = QHBoxLayout(frame)
            fl.setContentsMargins(10, 6, 10, 6)
            fl.addWidget(_label(done_here_words(done), "sortLine"))
            fl.addStretch(1)
            fl.addWidget(_label("Ctrl+Z undoes the last", "sortKeys"))
            self._put(frame)
        else:
            for x in sorted(done, key=lambda x: x.at or ""):
                self._put(self._done_row(m, x))
        waiting = [x for x in emails if x.state == WAITING]
        line = dropped_line(m, self.found)
        for group, head in GROUPS:
            members = [x for x in waiting if group_of(x) == group]
            if not members and not (group == "dropped" and line):
                continue
            self._group_head(f"{head} · {len(members):,}")
            for x in members:
                self._add(self._email_row(m, x))
            if group == "dropped" and line:
                self._put(_label(line, "sortReason", wrap=True))
        if not waiting:
            self._put(_label("No email waits here: the decisions and tasks are on the other tab.", "sortLine", wrap=True))
        here = len(done)
        self.footer.setText(f"{c.waiting_emails:,} email{'s' if c.waiting_emails != 1 else ''} to review"
                            + (f", {here:,} done here." if here else ".") + (" Ctrl+Z undoes the last." if self.done_here else ""))

    def _add(self, row: _Row) -> None:
        self.rows.append(row)
        self._put(row)

    def _done_row(self, m: Model, x: Item) -> QFrame:
        frame = _Row(x.key, lambda _key: None, done=True)
        c = m.captures.get(x.capture or "")
        undo = QPushButton("Undo", objectName="link")
        undo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        undo.clicked.connect(lambda _=False, pos=x.pos: self.undo_email(pos))
        frame.lay.addLayout(_line(_label(sort_apply.sender_of(c) if c else "", "sortFrom"), _label(subject_of(c), "sortLine"),
                                  _label(done_words(m, x), "sortReason"), undo, stretch_after=2))
        return frame

    def _email_row(self, m: Model, x: Item) -> _Row:
        """An email waiting: the row drawn last time when everything it shows is the same, else a new one."""
        c = m.captures.get(x.capture or "")
        sent = unfiled_page.sent_of(c) if c is not None and c.emails else ""
        sender, subject = sort_apply.sender_of(c) if c else "", subject_of(c)
        when = when_words(sent, self.ctx.now().date()) if sent else ""
        lead, words, where = proposal_words(m, x, self.retitled.get(x.pos, ""))
        sig = (x.key, x.state, x.proposed, x.confidence, sender, subject, when, lead, words, where,
               x.proposal.get("reason", ""), x.proposal.get("quote", ""), keys_words(x))
        row = self._spare.pop(sig, None)
        if row is None:
            row = self._new_email_row(x, sender, subject, when, lead, words, where)
            row.sig = sig  # type: ignore[attr-defined]
        self._kept_rows[sig] = row
        return row

    def _new_email_row(self, x: Item, sender: str, subject: str, when: str, lead: str, words: str, where: str) -> _Row:
        row = _Row(x.key, self.select)
        row.lay.addLayout(_line(_label(sender, "sortFrom"), _label(subject, "sortLine"), _label(when, "sortWhen"), stretch_after=1))
        if not x.proposed:
            row.lay.addWidget(_label(lead, "sortFrom"))
            row.lay.addWidget(_label(words, "sortReason", wrap=True))
        else:
            parts: list[QWidget] = [_label(lead, "sortLine")]
            if words:
                parts.append(_label(words, "sortFrom"))
            if where:
                parts.append(_label(where, "sortLine"))
            chip = _label(x.confidence.capitalize(), "sortChip")
            chip.setProperty("sure", x.confidence == "sure")
            parts.append(chip)
            row.lay.addLayout(_line(*parts))
            reason = x.proposal.get("reason", "")
            if reason:
                row.lay.addWidget(_label(reason, "sortReason", wrap=True))
        quote = x.proposal.get("quote", "")
        if quote and x.proposed:
            row.lay.addWidget(_label(f"“{quote}”", "sortQuote", wrap=True))
        keys = _label(keys_words(x), "sortKeys", wrap=True)
        keys.hide()
        row.keys = keys  # type: ignore[attr-defined]
        row.lay.addWidget(keys)
        return row

    def _proposals(self) -> None:
        m = self.model()
        self._put(_label(INTRO, "sortLine", wrap=True))
        waiting_emails = {x.capture for x in self.found if x.part == EMAIL and x.state == WAITING}
        for part, head in ((DECISION, "DECISIONS"), (TASK, "TASKS")):
            members = [x for x in self.found if x.part == part and x.state == WAITING]
            if not members:
                continue
            self._group_head(f"{head} · {len(members):,}")
            for x in members:
                self._add(self._proposal_row(m, x, x.capture in waiting_emails))
        if not any(x.part != EMAIL and x.state == WAITING for x in self.found):
            self._put(_label("No decision or task waits here.", "sortLine", wrap=True))
        n = len(self._ticked())
        self.footer.setText(PROPOSAL_KEYS + (". Ctrl+Z undoes the last." if self.done_here else ""))
        self.make_button.setText(f"Make the {n:,} ticked")
        self.make_button.setEnabled(bool(n))
        self.make_button.show()

    def _proposal_row(self, m: Model, x: Item, email_waits: bool) -> _Row:
        key = x.key
        row = _Row(key, self.select)
        tick = QCheckBox()
        tick.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        tick.setChecked(key in self.ticks)
        tick.setAccessibleName("Make it")
        tick.clicked.connect(lambda on, key=key: self.set_tick(key, on))
        words = _label(self.words_of(x), "sortFrom", wrap=True)
        words.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        top = [tick, words]
        task_id = self.task_of.get(key, x.task or "")
        if x.part == TASK:
            kind = self.kind_of(x)
            who = WhoEdit(self.names())
            who.setPlaceholderText("Who")
            who.setFixedWidth(150)
            pid = self.who_of(x)
            who.setText(m.person_name(pid) if pid else "")
            who.editingFinished.connect(lambda key=key, box=who: self._who_typed(key, box))
            row.who_box, row.due_box = who, None  # type: ignore[attr-defined]
            due = DueEdit(lambda: self.ctx.now().date())
            due.setFixedWidth(196)  # room for "Mon 12 Oct" typed and the day it read beside it
            due.setText(shown_iso(self.due_of(x), self.ctx.now().date()))
            due.editingFinished.connect(lambda key=key, box=due: self._due_typed(key, box))
            row.due_box = due  # type: ignore[attr-defined]
            switch = QWidget()
            sl = QHBoxLayout(switch)
            sl.setContentsMargins(0, 0, 0, 0)
            sl.setSpacing(0)
            for k, label in (("task", "Task"), ("wait", "Wait")):
                b = QPushButton(label, objectName="subtle")
                b.setCheckable(True)
                b.setChecked(kind == k)
                b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                b.clicked.connect(lambda _=False, key=key, k=k: self.set_kind(key, k))
                sl.addWidget(b)
            top += [who, due, switch]
            line = task_line(m, x, task_id, kind, email_waits)
        else:
            line = decision_line(m, x, task_id, email_waits)
        lay = QHBoxLayout()
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        for i, w in enumerate(top):
            lay.addWidget(w, 1 if i == 1 else 0)
        row.lay.addLayout(lay)
        row.words = words  # type: ignore[attr-defined]
        row.lay.addWidget(_label(line, "sortReason", wrap=True))
        quote = x.proposal.get("quote", "")
        if quote:
            row.lay.addWidget(_label(f"“{quote}”", "sortQuote", wrap=True))
        if x.part == TASK and self.kind_of(x) == "wait" and not self.who_of(x):
            tick.setToolTip(NO_WHO)
        return row

    # ---- a proposal's state before Make ----
    def words_of(self, x: Item) -> str:
        return self.words.get(x.key, x.proposal.get("decision" if x.part == DECISION else "title", ""))

    def who_of(self, x: Item) -> str | None:
        return self.who[x.key] if x.key in self.who else x.proposal.get("who_person")

    def due_of(self, x: Item) -> str:
        return self.due.get(x.key, x.proposal.get("due") or "")

    def kind_of(self, x: Item) -> str:
        return self.kind.get(x.key, x.proposal.get("kind", "task"))

    def _item(self, key: tuple[str, int] | None) -> Item | None:
        return next((x for x in self.found if x.key == key), None) if key else None

    def _ticked(self) -> list[Item]:
        return [x for x in self.found if x.part != EMAIL and x.state == WAITING and x.key in self.ticks]

    def set_tick(self, key: tuple[str, int], on: bool) -> bool:
        """Tick a decision or task for Make; a wait with no Who can't be ticked (its tip says so)."""
        x = self._item(key)
        if x is None:
            return False
        if on and x.part == TASK and self.kind_of(x) == "wait" and not self.who_of(x):
            self.say(NO_WHO, error=True)
            on = False
        if on:
            self.ticks.add(key)
        else:
            self.ticks.discard(key)
        self.redraw()
        return on

    def set_kind(self, key: tuple[str, int], kind: str) -> None:
        x = self._item(key)
        if x is None:
            return
        self.kind[key] = kind
        if kind == "wait" and not self.who_of(x):
            self.ticks.discard(key)
        self.redraw()

    def names(self) -> items.Names:
        """The people's names and aliases for Who, made once per Model."""
        from docrepo.save import item_names

        m = self.model()
        if self._names is None or self._names[0] is not m:
            self._names = (m, item_names(m, self.ctx.settings))
        return self._names[1]

    def _who_typed(self, key: tuple[str, int], box: WhoEdit) -> None:
        """Who, as a name on the people list (the first, if several are typed); blank for no one."""
        if not box.text().strip():
            self.who[key] = None
            return
        ok, said = box.said()
        found = box.people() if ok else []
        if not found:
            self.say(said or f"{box.text().strip()} isn't on the people list: add them there first.", error=True)
            return
        self.who[key] = found[0][0]

    def _commit_boxes(self) -> None:
        """What's typed in a Who or Due box that still has the keyboard, kept before Make."""
        for r in self.rows:
            who, due = getattr(r, "who_box", None), getattr(r, "due_box", None)
            if who is not None and who.hasFocus():
                self._who_typed(r.key, who)
            if due is not None and due.hasFocus():
                self._due_typed(r.key, due)

    def _due_typed(self, key: tuple[str, int], box: DueEdit) -> None:
        ok, _said = box.said()
        if ok:
            self.due[key] = box.value()

    # ---- selection and keys ----
    def _selectable(self) -> list[tuple[str, int]]:
        return [r.key for r in self.rows]

    def current(self) -> Item | None:
        keys = self._selectable()
        key = self.sel.get(self.tab)
        if key not in keys:
            key = keys[0] if keys else None
            self.sel[self.tab] = key
        return self._item(key)

    def select(self, key: tuple[str, int]) -> None:
        self.sel[self.tab] = key
        self._show_sel()
        self.body.setFocus()

    def _show_sel(self) -> None:
        x = self.current()
        for r in self.rows:
            on = x is not None and r.key == x.key
            r.select(on)
            keys = getattr(r, "keys", None)
            if keys is not None:
                keys.setVisible(on)
            if on:
                self.scroll.ensureWidgetVisible(r, 0, 40)

    def step(self, by: int) -> None:
        """Up or Down: the row above or below selected."""
        keys = self._selectable()
        if not keys:
            return
        x = self.current()
        i = keys.index(x.key) if x is not None and x.key in keys else 0
        self.sel[self.tab] = keys[max(0, min(len(keys) - 1, i + by))]
        self._show_sel()

    def _tab_changed(self, i: int) -> None:
        self.tab = i
        self.redraw()
        self.body.setFocus()

    def handle_key(self, event: QKeyEvent) -> bool:
        """The review's keys (decision 1224), on the list."""
        key, mods = event.key(), event.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        if key == Qt.Key.Key_Escape:
            self.close()
            return True
        if ctrl and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.make_ticked()
            return True
        if ctrl and key == Qt.Key.Key_Z:
            self.undo_last()
            return True
        if ctrl and key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            if self.tabs.isVisible():
                self.tabs.setCurrentIndex(1 - self.tab)
            return True
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.step(-1 if key == Qt.Key.Key_Up else 1)
            return True
        x = self.current()
        if x is None:
            return False
        text = event.text()
        typed = bool(text) and text.isprintable() and not text.isspace() and not ctrl and not mods & Qt.KeyboardModifier.AltModifier
        if self.tab == 0:
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.accept_email(x)
            elif key == Qt.Key.Key_Delete:
                self.leave(x)
            elif key == Qt.Key.Key_Space:
                self.read(x)
            elif key == Qt.Key.Key_F2:
                self.retitle(x)
            elif typed:
                self.pick(x, text)
            else:
                return False
            return True
        if key == Qt.Key.Key_Space:
            self.set_tick(x.key, x.key not in self.ticks)
        elif key == Qt.Key.Key_F2:
            self.edit_words(x)
        elif key == Qt.Key.Key_Delete:
            self.decline(x)
        elif typed:
            self.pick(x, text)
        else:
            return False
        return True

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt's name
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.make_ticked()
            return
        super().keyPressEvent(event)

    # ---- doing ----
    def _do(self, run: Callable[[], edits.Outcome], undo: tuple[Any, ...] | None = None, counts: str = "sort.undo") -> edits.Outcome | None:
        """Run one of ``sort_apply``'s changes: what it did said, the windows drawn again, and it on Ctrl+Z's list. ``counts``:
        what it's counted as (release 5.322), an undo when nothing's said."""
        try:
            out = run()
        except edits.EditError as e:
            self.say(str(e), error=True)
            self.redraw()
            return None
        except OSError as e:
            log.warning("the sort's review couldn't make a change: %s", type(e).__name__)
            self.say("That couldn't be done: a file DocRepo needed couldn't be written. Nothing changed.", error=True)
            self.redraw()
            return None
        self.ctx.keep(out.model)
        usage_count.step(counts)
        if undo is not None:
            self.done_here.append(undo)
        changed(self.browse)
        self.redraw()
        said = " ".join(x for x in (out.message, *out.problems) if x)
        if said:
            self.say(said)
        return out

    def _args(self) -> tuple[Any, ...]:
        return self.ctx.conn, self.ctx.data_root, self.ctx.fs

    def accept_email(self, x: Item) -> None:
        """Enter: the proposal done; a retyped new task's title made instead of the proposed one."""
        assert self.sort is not None
        sid, now, settings = self.sort.id, self.ctx.now(), self.ctx.settings
        title = self.retitled.get(x.pos, "")
        if title and x.project:
            self._do(lambda: sort_apply.new_task_for(*self._args(), settings, sid, x.pos, title, x.project or "", now), (EMAIL, x.pos), "sort.made")
        else:
            self._do(lambda: sort_apply.accept(*self._args(), settings, sid, x.pos, now), (EMAIL, x.pos), "sort.filed")

    def leave(self, x: Item) -> None:
        assert self.sort is not None
        sid, now = self.sort.id, self.ctx.now()
        if self._do(lambda: sort_apply.leave(self.ctx.conn, sid, x.pos, now), (EMAIL, x.pos), "sort.left") is not None:
            self.left_here = True

    def _write_list(self) -> None:
        """The unfiled list and its batches written again (release 5.281): an email left unfiled here leaves the batches, so
        the sorter doesn't sort it again. Once, as the window closes, rather than at each Delete."""
        self.left_here = False
        try:
            unfiled_page.write_now(self.ctx.conn, self.ctx.data_root, self.ctx.fs, self.ctx.now())
        except Exception as e:  # noqa: BLE001 - the window closes all the same; the next write of the pages catches up
            log.warning("the unfiled list couldn't be written after the review: %s", type(e).__name__)

    def read(self, x: Item) -> None:
        """Space: the email's capture, shown in the browse tool as its row there shows it."""
        if not x.capture:
            return
        if not self.browse.isVisible():
            self.browse.show_browse()
        self.browse.go_capture(x.capture)
        bring_to_front(self.browse)

    def retitle(self, x: Item) -> None:
        """F2 on a proposed new task: its title retyped in the row, kept for Enter."""
        if not x.project or not x.proposed:
            return
        self._inline(x, self.retitled.get(x.pos) or x.new_task or "", lambda words: self.retitled.__setitem__(x.pos, words))

    def edit_words(self, x: Item) -> None:
        """F2 on a decision or task: its words edited in the row."""
        self._inline(x, self.words_of(x), lambda words: self.words.__setitem__(x.key, words))

    def _inline(self, x: Item, text: str, keep: Callable[[str], None]) -> None:
        row = next((r for r in self.rows if r.key == x.key), None)
        if row is None:
            return
        if self._kept_rows.get(getattr(row, "sig", None)) is row:
            del self._kept_rows[row.sig]  # type: ignore[attr-defined] - it holds the editor now: drawn afresh next time
        edit = QLineEdit(text)
        edit.setAccessibleName("Its words")
        row.lay.insertWidget(0 if x.part != EMAIL else 1, edit)
        self.editing = edit
        filt = _InlineKeys(edit, keep, self._inline_done)
        edit.installEventFilter(filt)
        edit._filter = filt  # type: ignore[attr-defined]
        edit.setFocus()
        edit.selectAll()

    def _inline_done(self) -> None:
        self.editing = None
        self.redraw()
        self.body.setFocus()

    def pick(self, x: Item, text: str) -> None:
        """Typing on a row: the ``#`` list's picker, seeded with what's typed. On an email, its pick files the email there, and
        its last line makes a new task; on a decision or task, its pick is the task it goes on."""
        row = next((r for r in self.rows if r.key == x.key), None)
        at = row.mapToGlobal(QPoint(24, 24)) if row is not None else self.mapToGlobal(QPoint(40, 120))
        if x.part == EMAIL:
            picker: TaskPicker = EmailPicker(self, self.model)
            picker.new_task.connect(lambda words, x=x, at=at: self._new_task(x, words, at))
            picker.picked.connect(lambda task, x=x: task and self._file_to(x, task))
        else:
            picker = ReviewPicker(self, self.model)
            picker.picked.connect(lambda task, x=x: task and self._move_proposal(x, task))
        picker.setMinimumWidth(420)
        self.picker = picker
        picker.popup(at)
        picker.type_into_search(text)

    def _file_to(self, x: Item, task_id: str) -> None:
        assert self.sort is not None
        sid, now = self.sort.id, self.ctx.now()
        self._do(lambda: sort_apply.file_to(*self._args(), sid, x.pos, task_id, now), (EMAIL, x.pos), "sort.filed")

    def _new_task(self, x: Item, words: str, at: QPoint) -> None:
        """The list's last line: the task or project it goes under, picked from a second ``#`` list."""
        picker = ReviewPicker(self, self.model)
        picker.hint = f"Under which task or project does “{words}” go?"
        picker.setMinimumWidth(420)
        picker.picked.connect(lambda parent, x=x, words=words: parent and self._made_under(x, words, parent))
        self.picker = picker
        picker.popup(at)

    def _made_under(self, x: Item, words: str, parent: str) -> None:
        assert self.sort is not None
        sid, now, settings = self.sort.id, self.ctx.now(), self.ctx.settings
        self._do(lambda: sort_apply.new_task_for(*self._args(), settings, sid, x.pos, words, parent, now), (EMAIL, x.pos), "sort.made")

    def _move_proposal(self, x: Item, task_id: str) -> None:
        self.task_of[x.key] = task_id
        self.redraw()
        self.body.setFocus()

    def decline(self, x: Item) -> None:
        assert self.sort is not None
        sid, now = self.sort.id, self.ctx.now()
        self.ticks.discard(x.key)
        self._do(lambda: sort_apply.decline(self.ctx.conn, sid, x.part, x.pos, now), ("left", x.part, x.pos), "sort.left")

    def choice(self, x: Item) -> sort_apply.Choice:
        return sort_apply.Choice(x.part, x.pos, self.words_of(x), self.task_of.get(x.key, x.task or ""),
                                 self.who_of(x) if x.part == TASK else None, self.due_of(x) if x.part == TASK else "",
                                 self.kind_of(x) if x.part == TASK else "task")

    def make_ticked(self) -> None:
        """Ctrl+Enter, or Make the N ticked (decision 1222), with the toast's ten-second Undo."""
        if self.sort is None or self.tab != 1:
            return
        self._commit_boxes()
        ticked = self._ticked()
        if not ticked:
            self.say(TICK_FIRST)
            return
        sid, now = self.sort.id, self.ctx.now()
        choices = [self.choice(x) for x in ticked]
        try:
            out = sort_apply.make(*self._args(), self.ctx.settings, sid, choices, now)
        except edits.EditError as e:
            self.say(str(e), error=True)
            return
        self.ctx.keep(out.model)
        usage_count.step("sort.made")  # release 5.322
        done = out.undo
        self.ticks -= {x.key for x in ticked}
        self.done_here.append(("make", done))
        changed(self.browse)
        self.redraw()
        self.toast.say(" ".join(x for x in (out.message, *out.problems) if x), undo=True, ms=UNDO_MS)
        self._toast_undo = lambda: self._undo_make(done)

    # ---- undoing ----
    def undo_email(self, pos: int) -> None:
        """A done email's Undo, or Ctrl+Z on it: it waits again (decision 1219)."""
        assert self.sort is not None
        sid, now, settings = self.sort.id, self.ctx.now(), self.ctx.settings
        self.retitled.pop(pos, None)
        if self._do(lambda: sort_apply.undo_review(*self._args(), settings, sid, pos, now)) is not None:
            self.left_here = True  # a leave undone: the list's Stands says it waits again
            self.done_here = [d for d in self.done_here if d != (EMAIL, pos)]

    def _undo_make(self, done: sort_apply.Made) -> None:
        assert self.sort is not None
        sid, now, settings = self.sort.id, self.ctx.now(), self.ctx.settings
        if self._do(lambda: sort_apply.undo_make(*self._args(), settings, sid, done, now)) is not None:
            self.done_here = [d for d in self.done_here if not (d[0] == "make" and d[1] is done)]

    def undo_last(self) -> None:
        """Ctrl+Z: the last thing done here, back to the first, while the window is open (decision 1219)."""
        if not self.done_here or self.sort is None:
            self.say("Nothing done here to undo.")
            return
        last = self.done_here.pop()
        if last[0] == EMAIL:
            self.undo_email(last[1])
        elif last[0] == "make":
            self._undo_make(last[1])
        else:
            sid, now = self.sort.id, self.ctx.now()
            self._do(lambda: sort_apply.undecline(self.ctx.conn, sid, last[1], last[2], now))

    def undo_batch(self) -> None:
        if self.sort is not None:
            undo_batch(self.browse, self.sort.id, lambda text, error: self.say(text, error=error))
            self.redraw()


class _InlineKeys(QObject):
    """An inline edit's keys: Enter keeps its words, Esc puts them back; either way the row is drawn again."""

    def __init__(self, edit: QLineEdit, keep: Callable[[str], None], done: Callable[[], None]) -> None:
        super().__init__(edit)
        self.edit, self.keep, self.done = edit, keep, done

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt's name
        if event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                words = " ".join(self.edit.text().split())
                if words:
                    self.keep(words)
                self.done()
                return True
            if key == Qt.Key.Key_Escape:
                self.done()
                return True
        return super().eventFilter(watched, event)
