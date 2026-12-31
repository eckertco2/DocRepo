"""Move follow-ups out of meetings (Tidy; release 5.142, the design workspace's notes consolidation plan, decision 612): the
tasks still directly under a one-off meeting or an occurrence, moved to the work, with a preview first and one Undo after. On
a meeting's page it's that meeting; on another task's page, the meetings under it; from the command palette, every meeting.

Since release 5.343 (the design workspace's docs/mods/work-and-places-plan.md, decisions 1738 and 1739) those put under a
meeting by hand are listed too, after the ones its notes made and unticked, and **Under…** on a row picks another item for it.

A module of its own (release 5.95, the review's F11): a function of the browse window, its dialog, and the model.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from docrepo import edits
from docrepo.kinds import is_line
from docrepo.model import Model
from docrepo.ui.task_picker import TaskPicker
from docrepo.ui.tokens import SPACE, C

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow

#: What the command is called, on the page's More menu and in the command palette.
NAME = "Move follow-ups out of meetings…"
MADE_HEAD, HAND_HEAD = "Made by the meeting’s notes", "Put there by hand"
TASK, OUT_OF, UNDER, PICK = range(4)
UNDER_BUTTON = "Under…"
ROW, HEAD_ROW = 32, 34  # px


def goes_under(m: Model, mv: edits.Tidy) -> str:
    """Where a move puts its task, in words."""
    names = [m.task(p).title for p in mv.parents if p in m.tasks] + (["Quick tasks"] if mv.quick else [])
    return " and ".join(names) or "the top level"


def row_words(m: Model, mv: edits.Tidy) -> str:
    """A move in words: "Fill media order: out of Cooling tower kickoff, under Cooling tower 2 rebuild"."""
    return f"{m.task(mv.task).title}: out of {m.task(mv.meeting).title}, under {goes_under(m, mv)}"


class TidyDialog(QDialog):
    """The preview: each task with where it goes, its notes' own ticked when the meeting has a place; Move moves the ticked."""

    def __init__(self, parent: QWidget | None, m: Model, moves: list[edits.Tidy]) -> None:
        super().__init__(parent)
        self.setObjectName("tidyDialog")
        self.setWindowTitle("Move follow-ups out of meetings")
        self.setStyleSheet(f"QDialog#tidyDialog {{ background: {C.content}; }} "
                           f"QTreeWidget::item {{ border: 0; padding: {SPACE['xs']}px; }}")
        self.m, self.moves = m, list(moves)
        self.picker: TaskPicker | None = None
        lay = QVBoxLayout(self)
        lay.setSpacing(SPACE["s"])
        n = len(moves)
        about = QLabel(f"{n} task{'s are' if n != 1 else ' is'} directly under a meeting. Move puts each ticked one where it says. "
                       "The meeting still lists the ones its notes made.", objectName="confirmText")
        about.setWordWrap(True)
        lay.addWidget(about)
        self.rows = QTreeWidget()
        self.rows.setAccessibleName("Follow-ups to move")
        self.rows.setRootIsDecorated(False)
        self.rows.setHeaderLabels(["Task", "Out of", "Under", ""])
        head = self.rows.header()
        head.setStretchLastSection(False)
        head.setSectionResizeMode(TASK, QHeaderView.ResizeMode.Stretch)
        self.ensurePolished()
        for column, width in ((OUT_OF, 210), (UNDER, 210), (PICK, max(84, self.fontMetrics().horizontalAdvance(UNDER_BUTTON) + 30))):
            head.resizeSection(column, width)
        self.items: list[QTreeWidgetItem] = []
        self.buttons: list[QPushButton] = []
        heads = {mv.by_hand for mv in moves}
        shown: set[bool] = set()
        for i, mv in enumerate(self.moves):
            if mv.by_hand not in shown and (len(heads) > 1 or mv.by_hand):
                self._head(HAND_HEAD if mv.by_hand else MADE_HEAD)
            shown.add(mv.by_hand)
            item = QTreeWidgetItem([m.task(mv.task).title, m.task(mv.meeting).title, "", ""])
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(TASK, Qt.CheckState.Checked if mv.ticked else Qt.CheckState.Unchecked)
            item.setSizeHint(TASK, QSize(0, ROW))
            self.rows.addTopLevelItem(item)
            button = QPushButton(UNDER_BUTTON, objectName="link")
            button.setAutoDefault(False)
            button.setToolTip("Pick another project, task or collection for it")
            button.setAccessibleName(f"{UNDER_BUTTON} {m.task(mv.task).title}")
            button.clicked.connect(lambda _=False, i=i: self.open_under(i))
            self.rows.setItemWidget(item, PICK, button)
            self.items.append(item)
            self.buttons.append(button)
            self._row(i)
        self.rows.itemChanged.connect(lambda *_: self._move_words())
        lay.addWidget(self.rows, 1)
        line = QHBoxLayout()  # Move at the right end, as a form's primary (release 5.193); Windows' button box put it first
        line.addStretch()
        self.move_button = QPushButton("Move", objectName="primary")
        self.move_button.setDefault(True)
        self.move_button.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        line.addWidget(cancel)
        line.addWidget(self.move_button)
        lay.addLayout(line)
        QWidget.setTabOrder(self.move_button, cancel)
        if self.items:
            self.rows.setCurrentItem(self.items[0])
        self._move_words()
        room = self.screen().availableGeometry()  # half of it at Windows' 200% scaling: the list scrolls, Move stays in reach
        self.resize(min(860, room.width() - 40), min(600, room.height() - 60, 130 + ROW * n + HEAD_ROW * len(heads)))

    def _head(self, words: str) -> None:
        item = QTreeWidgetItem([words])
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        font = item.font(TASK)
        font.setBold(True)
        item.setFont(TASK, font)
        item.setSizeHint(TASK, QSize(0, HEAD_ROW))
        item.setTextAlignment(TASK, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft)
        self.rows.addTopLevelItem(item)
        item.setFirstColumnSpanned(True)

    def _row(self, i: int) -> None:
        """A row's Under, and its words in its tooltips."""
        self.items[i].setText(UNDER, goes_under(self.m, self.moves[i]))
        for column in (TASK, OUT_OF, UNDER):
            self.items[i].setToolTip(column, row_words(self.m, self.moves[i]))

    def _move_words(self) -> None:
        n = len(self.chosen())
        self.move_button.setText(f"Move {n}" if n else "Move")
        self.move_button.setEnabled(bool(n))

    # -- Under… (decision 1739) --
    def can_go_under(self, i: int, task_id: str) -> bool:
        """Whether a row's Under… offers a task: any item but the task itself and what's under it."""
        t, x = self.m.tasks.get(task_id), self.moves[i].task
        return t is not None and is_line(self.m, t) and task_id != x and task_id not in self.m.descendants_of(x)

    def open_under(self, i: int) -> None:
        button = self.buttons[i]
        self.picker = TaskPicker(self, lambda: self.m, None, keep=lambda x: self.can_go_under(i, x))
        self.picker.picked.connect(lambda task_id: self.pick(i, task_id))
        self.picker.popup(button.mapToGlobal(QPoint(0, button.height() + 2)))

    def pick(self, i: int, task_id: str | None) -> None:
        """A row's item picked: it goes there, and its row is ticked."""
        if task_id is None:
            return
        self.moves[i] = self.moves[i].under(task_id)
        self._row(i)
        self.items[i].setCheckState(TASK, Qt.CheckState.Checked)

    def chosen(self) -> list[edits.Tidy]:
        return [mv for mv, item in zip(self.moves, self.items, strict=True) if item.checkState(TASK) == Qt.CheckState.Checked]


def candidates(browse: BrowseWindow, task_id: str | None) -> list[edits.Tidy]:
    m = browse.model()
    return edits.follow_ups_to_tidy(m, edits.meetings_in(m, task_id))


def run(browse: BrowseWindow, task_id: str | None) -> bool:
    """Tidy on a task (or, with None, every meeting): the preview, then the move, said with Undo for ten seconds. True
    when something moved."""
    moves = candidates(browse, task_id)
    if not moves:
        browse.say("No tasks are directly under a meeting here.")
        return False
    dialog = TidyDialog(browse, browse.model(), moves)
    if not browse.run_dialog(dialog):
        return False
    chosen = dialog.chosen()
    if not chosen:
        browse.say("Nothing ticked, so nothing moved.")
        return False
    conn, ctx = browse.conn, browse.ctx
    done = browse._do(lambda: edits.tidy_follow_ups(conn, ctx.data_root, ctx.fs, chosen, browse._now(), ctx.settings))
    if not isinstance(done, tuple):
        return False
    out, undo = done
    undone: list[bool] = []

    def back() -> None:
        if not undone:
            undone.append(True)
            browse._do(lambda: edits.undo_tidy(conn, ctx.data_root, ctx.fs, undo, browse._now()))

    browse.say_undo(out.message + (" Problems: " + " ".join(out.problems) if out.problems else ""), back)
    browse.render_detail(keep_scroll=True)
    return True
