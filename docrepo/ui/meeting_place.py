"""Filing a meeting that has no place, and the question Save asks about its follow-ups (release 5.343, the design workspace's
docs/mods/work-and-places-plan.md, decisions 1731, 1732 and 1735). The work is ``docrepo/meeting_place.py``'s.

- ``rows``: Unfiled's group of meetings, above its captures, each with **File under…** on it.
- ``file_under``: File under…, from the row, a tile's menu or the page's bar: the task picker, then the filing, said with
  Undo for ten seconds.
- ``WhereDialog``: Save's question, the follow-ups by name, a box that finds an item as the capture window's item box does
  (the # list), and File the meeting there too. ``check`` asks it from ``CaptureWindow.save``, as ``file_versions.check``
  asks its own: with Esc nothing is saved and the capture stays as it was.
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from datetime import date
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from docrepo import edits, kinds, meeting_place, usage_count
from docrepo.dates import short, to_date
from docrepo.detail import esc
from docrepo.meeting_place import FILE_TIP, FILE_UNDER, HEAD, Asked
from docrepo.model import Model
from docrepo.save import CaptureDraft, follow_up_place
from docrepo.ui import look
from docrepo.ui.confirm import GAP_BETWEEN, GAP_BOX, GAP_BUTTONS, GAP_TEXT, MARGINS
from docrepo.ui.task_list import Row, TaskList, Words, subtask_options, task_mark
from docrepo.ui.task_picker import task_rows

if TYPE_CHECKING:
    from docrepo.ui.browse_window import BrowseWindow
    from docrepo.ui.capture_window import CaptureWindow

log = logging.getLogger(__name__)

#: Save's question: its width, how many follow-ups it names before "and 3 more", and how many rows its list shows.
WIDTH = 480
NAMED = 5
BULLET, INDENT = 4, 16  # a name's bullet from the edge, and how far its words and each level under it stand in
LIST_ROWS = 7
TITLE = "Where do these follow-ups go?"
BACK = "Back to the notes"
QUICK = "Put them in Quick tasks"
QUICK_ONE = "Put it in Quick tasks"
FIND = "Type to find a project, task or collection"
WAITS = "The meeting will wait in Unfiled."
TICK = "File the meeting there too"


# ---- Unfiled's group (decision 1731) ----
def rows(browse: BrowseWindow) -> int:
    """The meetings with no place under a head of their own, newest day first; returns how many. None, and no head, when
    every meeting has one."""
    from docrepo.ui.tree_view import Line, group_ground

    m, today = browse.model(), browse.today()
    found = m.unfiled_meetings()
    if not found:
        return 0
    browse.tree.add_row(None, None, [f'<b>{esc(HEAD)}</b> &nbsp;<span class="sub">{len(found)}</span>'], group_ground(), selectable=False, span=True)
    for t in found:
        day = kinds.meeting_day(t)
        line = Line(t.title, icon="people", icon_colour="text2", icon_tip="Meeting")
        item = browse.tree.add_row(None, ("task", t.id), [line, f'<p align="right">{esc(short(to_date(day), today)) if day else ""}</p>'],
                                   tip=f"{t.id} · Meeting" + ("" if day else ", with no date"))
        browse.tree.set_actions(item, [(FILE_UNDER, lambda x=t.id: file_under(browse, x), FILE_TIP)])
    if m.unfiled_captures():
        browse.tree.add_row(None, None, [f'<b>Captures</b> &nbsp;<span class="sub">{len(m.unfiled_captures())}</span>'], group_ground(),
                            selectable=False, span=True)
    return len(found)


# ---- File under… (decision 1732) ----
def file_under(browse: BrowseWindow, meeting_id: str, anchor: QWidget | None = None) -> None:
    """The task picker for a meeting with no place, then the filing. It offers every item but one-off meetings and what's
    under the meeting."""
    m = browse.model()
    browse._pick_task(anchor or browse.actions, lambda target: do_file(browse, meeting_id, target) if target else None, None,
                      keep=lambda x: meeting_place.can_file_under(m, meeting_id, x))


def do_file(browse: BrowseWindow, meeting_id: str, target: str) -> bool:
    """File a meeting under ``target``, its line said with Undo for ten seconds. True when it was filed."""
    conn, ctx = browse.conn, browse.ctx
    browse.save_open_notes()
    after = _next_row(browse, meeting_id)
    out = browse._do(lambda: meeting_place.file_under(conn, ctx.data_root, ctx.fs, meeting_id, target, browse._now(), browse.model()), after)
    if not isinstance(out, edits.Outcome):
        return False
    usage_count.step("meeting.file")
    undone: list[bool] = []

    def undo() -> None:
        if not undone:
            undone.append(True)
            browse._do(lambda: meeting_place.undo_file(conn, ctx.data_root, ctx.fs, out.undo, browse._now(), browse.model()),
                       ("task", meeting_id) if after else None)

    browse.say_undo(out.message + (" Problems: " + " ".join(out.problems) if out.problems else ""), undo)
    return True


def _next_row(browse: BrowseWindow, meeting_id: str) -> tuple[str, str] | None:
    """The row to go to when the meeting shown is filed out of Unfiled (or the weekly review's step of it): the next one, or
    the one before it at the end, so several can be filed one after the other. None anywhere else: the page stays."""
    if browse.view not in ("unfiled", "review") or browse.sel != ("task", meeting_id):
        return None
    keys = [k for k in browse.tree.keys() if isinstance(k, tuple)]
    if browse.sel not in keys:
        return None
    i = keys.index(browse.sel)
    return keys[i + 1] if i + 1 < len(keys) else keys[i - 1] if i else None


# ---- Save's question (decision 1735) ----
class WhereDialog(QDialog):
    """Where the follow-ups of a meeting with no place go. The cursor starts in the box: typing, Down or a click opens the list
    under it, Enter picks the row that's lit, and Enter again (or at once, for Quick tasks) presses the main button. A click
    lights no row until an arrow or typing does, so Enter after one is still the main button's."""

    def __init__(self, parent: QWidget | None, model: Model, meeting: str, asked: Sequence[Asked], keep: Callable[[str], bool]) -> None:
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.model, self.keep = model, keep
        #: The item picked, or None for Quick tasks.
        self.under: str | None = None
        self.one = len(asked) == 1
        self.setObjectName("confirm")  # the confirmations' floating surface (decision 862)
        self.setWindowTitle(TITLE)
        self.setModal(True)
        self.ensurePolished()
        words = self.fontMetrics()  # as wide as its two buttons need, should Windows give it larger text
        self.wide = max(WIDTH, MARGINS[0] + MARGINS[2] + GAP_BETWEEN + round(1.1 * words.horizontalAdvance(BACK + QUICK)) + 72)
        self.inner = self.wide - MARGINS[0] - MARGINS[2]
        self.setFixedWidth(self.wide)
        look.floating(self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(*MARGINS)
        lay.setSpacing(0)
        self.title_label = QLabel("Where does this follow-up go?" if self.one else TITLE, objectName="confirmTitle")
        lay.addWidget(self.title_label)
        lay.addSpacing(GAP_TEXT)
        self.text_label = QLabel(f"{meeting} isn’t under a project or task.", objectName="confirmText")
        lay.addWidget(self.text_label)
        lay.addSpacing(GAP_BOX)
        self.names: list[QLabel] = []
        step = max(INDENT, words.horizontalAdvance("•  ") + 2)
        for a in asked[:NAMED]:
            name = QLabel(a.title)
            name.setContentsMargins(BULLET + step * (a.depth + 1) - 4, 0, 0, 3)
            QLabel("•", name).move(BULLET + step * a.depth, 0)  # by itself, so a title's second line stands under its first
            self.names.append(name)
        if len(asked) > NAMED:
            more = QLabel(f"and {len(asked) - NAMED} more", objectName="confirmText")
            more.setContentsMargins(4, 0, 0, 0)
            more.setToolTip("\n".join(a.title for a in asked[NAMED:]))
            self.names.append(more)
        for label in (self.title_label, self.text_label, *self.names):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
        for name in self.names:
            lay.addWidget(name)
        lay.addSpacing(GAP_BOX)
        self.box = QLineEdit()
        self.box.setPlaceholderText(FIND)
        self.box.setAccessibleName("Where the follow-ups go")
        self.box.textEdited.connect(self._typed)
        self.box.installEventFilter(self)
        lay.addWidget(self.box)
        self.list = TaskList(self)
        self.list.setObjectName("taskPickerList")
        self.list.max_rows = LIST_ROWS
        self.list.min_width = self.list.max_width = self.inner
        self.list.subtasks = lambda x: subtask_options(model, x, lambda k: k.state not in ("Closed", "Parked") and keep(k.id))
        self.list.task_info = lambda x: task_mark(model, x)
        self.list.picked.connect(self._chosen)
        self.list.refitted.connect(self._fit)
        self.list.hide()
        lay.addWidget(self.list)
        lay.addSpacing(GAP_BOX)
        self.waits = QLabel(WAITS, objectName="confirmText")
        self.tick = QCheckBox(TICK)
        self.tick.setChecked(True)
        self.tick.hide()
        lay.addWidget(self.waits)
        lay.addWidget(self.tick)
        lay.addSpacing(GAP_BUTTONS)
        line = QHBoxLayout()
        line.setSpacing(GAP_BETWEEN)
        line.addStretch(1)
        self.back = QPushButton(BACK)
        self.back.setAutoDefault(False)
        self.back.setToolTip("Nothing is saved yet (Esc)")
        self.go = QPushButton("", objectName="primary")
        self.go.setDefault(True)
        line.addWidget(self.back)
        line.addWidget(self.go)
        lay.addLayout(line)
        self.back.clicked.connect(self.reject)
        self.go.clicked.connect(self.accept)
        for a, b in ((self.box, self.tick), (self.tick, self.back), (self.back, self.go)):
            self.setTabOrder(a, b)
        self._words()
        self.box.setFocus()

    # -- what it answers --
    def file_too(self) -> bool:
        return self.under is not None and self.tick.isChecked()

    def pick(self, task_id: str | None) -> None:
        """The item the follow-ups go under; None goes back to Quick tasks."""
        self.under = task_id
        self.box.setText(self.model.task(task_id).title if task_id else "")
        self.box.setCursorPosition(0)
        self.list.hide()
        self._words()

    # -- the list --
    def list_rows(self) -> list[Row]:
        """The item box's rows: the matches, or with nothing typed Recent and the projects."""
        return task_rows(self.model, "" if self.under else self.box.text().strip(), keep=self.keep)

    def open_list(self, lit: bool = True) -> None:
        # As many rows as the screen has room for under the rest of the window: half as many at Windows' 200% scaling.
        rest = self.height() - (0 if self.list.isHidden() else self.list.height())
        self.list.max_rows = max(3, min(LIST_ROWS, (self.screen().availableGeometry().height() - rest - 24) // self.list.delegate.row_height()))
        self.list.show_rows(self.list_rows())
        if not lit:
            self.list.setCurrentRow(-1)
        self.list.show()
        self._fit()

    def _typed(self, _text: str) -> None:
        self.under = None  # typing over a pick starts afresh
        self._words()
        if self.box.text().strip():
            self.open_list()
        else:
            self.list.hide()
            self._fit()

    def _chosen(self, o: Row) -> None:
        if not isinstance(o, Words) and o.ref:
            self.pick(o.ref)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt's name
        if watched is self.box and event.type() == QEvent.Type.MouseButtonPress and self.under is None and self.list.isHidden():
            self.open_list(lit=False)
        if watched is not self.box or event.type() != QEvent.Type.KeyPress:
            return super().eventFilter(watched, event)
        key, shown = event.key(), not self.list.isHidden()
        if key == Qt.Key.Key_Down and not shown:
            self.open_list()
            return True
        if not shown:
            return super().eventFilter(watched, event)
        if key == Qt.Key.Key_Escape:  # the list first; a second Esc goes back to the notes
            self.list.hide()
            self._fit()
            return True
        lit = self.list.currentRow() >= 0
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab) and (lit or self.box.text().strip()):
            if lit:
                self._chosen(self.list.current())
            return True  # words that find nothing save nothing: the box waits for others
        if key == Qt.Key.Key_Up and not lit:  # up from none is the last row, as down is the first
            self.list.setCurrentRow(0)
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Left, Qt.Key.Key_Right) and self.list.handle_key(key):
            return True
        return super().eventFilter(watched, event)

    # -- how it looks --
    def _words(self) -> None:
        if self.under is None:
            words = QUICK_ONE if self.one else QUICK
        else:
            words = f"Put {'it' if self.one else 'them'} under {self.model.task(self.under).title}"
        room = self.inner - self.back.sizeHint().width() - GAP_BETWEEN - 36
        self.go.setText(self.go.fontMetrics().elidedText(words, Qt.TextElideMode.ElideRight, room).replace("&", "&&"))
        self.go.setToolTip(words)
        self.go.setAccessibleName(words)
        self.go.setEnabled(self.under is not None or not self.box.text().strip())  # words typed and not picked say nowhere yet
        self.waits.setVisible(self.under is None)
        self.tick.setVisible(self.under is not None)
        self._fit()

    def _fit(self) -> None:
        """Each label as tall as its words wrap to, and the dialog as tall as what it shows, its top staying where it is."""
        self.ensurePolished()
        for label in (self.title_label, self.text_label, *self.names):
            label.ensurePolished()
            label.setFixedHeight(label.heightForWidth(self.inner))
        line = max(self.waits.sizeHint().height(), self.tick.sizeHint().height())  # the same height, so a pick moves nothing
        self.waits.setFixedHeight(line)
        self.tick.setFixedHeight(line)
        self.layout().activate()
        self.setFixedHeight(self.layout().totalMinimumSize().height())
        if self.isVisible():  # but never past the screen's bottom, where its buttons couldn't be reached
            area = self.screen().availableGeometry()
            self.move(self.x(), max(area.top(), min(self.y(), area.bottom() - self.height() - 8)))

    def showEvent(self, event) -> None:  # noqa: N802 - Qt's name
        self._fit()
        parent = self.parentWidget()
        if parent is not None:  # over the middle of the window that asked, as a confirmation is
            area = parent.window().frameGeometry()
            self.move(area.center().x() - self.width() // 2, area.center().y() - self.height() // 2)
        super().showEvent(event)


def _shown(dialog: WhereDialog) -> bool:
    return dialog.exec() == QDialog.DialogCode.Accepted


#: Shows Save's question and waits: True when the main button was pressed. Tests replace it.
run: Callable[[WhereDialog], bool] = _shown


def check(window: CaptureWindow, draft: CaptureDraft) -> bool:
    """Ask where the follow-ups go when these are the notes of a meeting with no place that make a task naming no ``#`` task,
    and keep the answer on the draft, and on the window for the next Save, should this one fail (``answer``). False when the
    question was closed with Esc: nothing is saved."""
    ctx = window.ctx
    m, today = ctx.model(), ctx.now().date()
    asked = meeting_place.asked(m, ctx.settings, draft, today)
    if not asked:
        return True
    given = answer(window)
    if given is not None:
        draft.follow_ups_under, draft.file_meeting = given
        return True
    top = meeting_place.to_file(m, draft)
    parent = window.pin_window if window.pinned and window.pin_window is not None else window
    dialog = WhereDialog(parent, m, m.task(top).title if top else _name(m, draft, today), asked,
                         lambda x: meeting_place.can_file_under(m, top or "", x))
    try:
        if not run(dialog):
            log.info("save stopped at where the follow-ups go")
            return False
        draft.follow_ups_under, draft.file_meeting = dialog.under, dialog.file_too()
        window.where_answer = (_meeting_of(window), dialog.under, dialog.file_too())
        return True
    finally:
        dialog.deleteLater()


def _meeting_of(window: CaptureWindow) -> tuple:
    """What an answer is about: the meeting's name and what the item box holds. Another of either, and Save asks again."""
    return window.task, tuple(window.task_box.makes), window.meet_name.text().strip()


def answer(window: CaptureWindow) -> tuple[str | None, bool] | None:
    """What Save's question was answered when that save then failed: the item (None for Quick tasks) and whether the meeting
    is filed there too, while the window holds the same meeting and the item is there. Else None: Save asks."""
    if window.where_answer is None or window.where_answer[0] != _meeting_of(window):
        return None
    _of, under, file_too = window.where_answer
    t = window.ctx.model().tasks.get(under) if under else None
    return None if under and (t is None or t.discarded) else (under, file_too)


def where_line(window: CaptureWindow) -> str:
    """Said once over the capture window's follow-ups, before Save (decision 1736): that Save asks where they go, or where the
    answer already given puts them. "" when their place is known."""
    m = window.ctx.model()
    if not window.meeting_on or window.reading is None or window.task_box.makes or follow_up_place(m, window.task) is not None \
            or meeting_place.place_named(m, window.reading, window.task):
        return ""
    waiting = len(meeting_place.without_a_place(window.reading))
    if not waiting:
        return ""
    every = waiting == sum(it.kind == "task" and it.on and not it.problem for it in window.reading.items)
    given = answer(window)
    if given is not None:
        them = ("it" if waiting == 1 else "them") if every else f"{waiting} of them"
        return f"Save puts {them} " + (f"under {m.task(given[0]).title}" if given[0] else "in Quick tasks") + ", as you answered"
    if every:
        return "Save asks where this follow-up goes" if waiting == 1 else "Save asks where these follow-ups go"
    return f"Save asks where {waiting} of them go{'es' if waiting == 1 else ''}"


def _name(m: Model, draft: CaptureDraft, today: date) -> str:
    from docrepo.save import meeting_name

    return draft.meeting_name.strip() or meeting_name(m, draft.task, today)
